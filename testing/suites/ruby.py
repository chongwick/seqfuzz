import argparse
import base64
import collections
import concurrent.futures
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HELPER = Path(__file__).with_name("ruby_extract.rb")
REPORT = Path(__file__).with_name("ruby.md")
RAW = ROOT / "testing" / "data" / "raw"
SEEDS = ROOT / "testing" / "data" / "seeds" / "ruby"
INDEX = SEEDS / "index.jsonl"

MAX_BYTES = 20 * 1024
BATCH_FILES = 100
BATCH_TIMEOUT = 120
FILE_TIMEOUT = 10
CLONE_TIMEOUT = 1800
COMMAND = "testing/docker/run.sh python3 -m testing.suites.ruby"
MAGIC_COMMENT = re.compile(r"#.*\b(frozen_string_literal|encoding|coding|shareable_constant_value)\s*[:=]")

Repository = collections.namedtuple("Repository", "directory name url paths license")
Source = collections.namedtuple("Source", "repository patterns")

RUBY = Repository("ruby", "ruby/ruby", "https://github.com/ruby/ruby",
                  ("bootstraptest", "benchmark", "sample", "test/ruby"), "Ruby OR BSD-2-Clause")
SPEC = Repository("ruby-spec", "ruby/spec", "https://github.com/ruby/spec", ("language", "core"), "MIT")

SOURCES = {
    "bootstraptest": Source(RUBY, (("bootstraptest/test_*.rb", "bootstraptest"),)),
    "benchmark": Source(RUBY, (("benchmark/**/*.rb", "benchmark_file"), ("benchmark/**/*.yml", "benchmark_yaml"))),
    "sample": Source(RUBY, (("sample/**/*.rb", "whole_file"),)),
    "test_ruby": Source(RUBY, (("test/ruby/**/test_*.rb", "test_ruby"),)),
    "spec": Source(SPEC, (("language/**/*_spec.rb", "spec"), ("core/**/*_spec.rb", "spec"))),
}

RULES = (
    "non_literal", "not_standalone", "too_large", "too_short", "not_utf8", "syntax", "check_failed",
    "command", "process", "exit_bang", "file_write", "popen", "network", "signal", "stdin",
    "file_relative", "load", "require", "sleep", "duplicate",
)


def git(*arguments):
    return subprocess.run(["git", *arguments], check=True, capture_output=True, text=True,
                          timeout=CLONE_TIMEOUT, env=dict(os.environ, GIT_TERMINAL_PROMPT="0")).stdout.strip()


def fetch(repository):
    checkout = RAW / repository.directory
    if not (checkout / ".git").is_dir():
        RAW.mkdir(parents=True, exist_ok=True)
        git("clone", "--quiet", "--depth", "1", "--filter=blob:none", "--sparse", repository.url, str(checkout))
    if not all((checkout / path).is_dir() for path in repository.paths):
        git("-C", str(checkout), "sparse-checkout", "set", *repository.paths)
    return git("-C", str(checkout), "rev-parse", "HEAD")


def list_files(source, limit):
    root = RAW / source.repository.directory
    found = []
    for pattern, kind in source.patterns:
        for path in sorted(glob.glob(pattern, root_dir=root, recursive=True)):
            full = root / path
            if full.is_file() and not full.is_symlink():
                found.append((path, kind))
    return found if limit is None else found[:limit]


def run_helper(mode, request, timeout):
    return subprocess.run(["ruby", "--disable-gems", str(HELPER), mode], input=json.dumps(request).encode(),
                          capture_output=True, timeout=timeout)


def extract(source, files, pool):
    root = str(RAW / source.repository.directory)

    def one(item):
        completed = run_helper("extract", {"root": root, "files": [item]}, BATCH_TIMEOUT)
        if completed.returncode != 0:
            print(f"extraction failed for {item[0]}: {completed.stderr.decode(errors='replace')[-500:]}",
                  file=sys.stderr)
        records = []
        for line in completed.stdout.decode().splitlines():
            records.append(json.loads(line))
        return records

    return [record for records in pool.map(one, files) for record in records]


def strip_header(text):
    lines = text.split("\n")
    kept = []
    position = 0
    while position < len(lines):
        line = lines[position].strip()
        if line.startswith("=begin"):
            while position < len(lines) and not lines[position].startswith("=end"):
                position += 1
        elif line.startswith("#"):
            if MAGIC_COMMENT.match(line):
                kept.append(lines[position])
        elif line:
            break
        position += 1
    return "\n".join(kept + lines[position:])


def prepare(raw):
    if len(raw) > MAX_BYTES:
        return "too_large", None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return "not_utf8", None
    text = strip_header(text.replace("\r\n", "\n")).rstrip() + "\n"
    if sum(1 for line in text.split("\n") if line.strip()) < 2:
        return "too_short", None
    return None, text.encode("utf-8")


def read_verdicts(output):
    verdicts = {}
    for line in output.decode("utf-8", "replace").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        verdicts[record["path"]] = record["rule"]
    return verdicts


def check_batch(paths, timeout):
    try:
        output = run_helper("check", {"paths": paths}, timeout).stdout
    except subprocess.TimeoutExpired as error:
        output = error.stdout or b""
    verdicts = read_verdicts(output)
    for path in paths:
        if path not in verdicts:
            try:
                single = read_verdicts(run_helper("check", {"paths": [path]}, FILE_TIMEOUT).stdout)
            except subprocess.TimeoutExpired:
                single = {}
            verdicts[path] = single.get(path, "check_failed")
    return verdicts


def check(contents, pool):
    with tempfile.TemporaryDirectory() as directory:
        paths = {}
        for seed_id, content in contents.items():
            path = os.path.join(directory, seed_id + ".rb")
            Path(path).write_bytes(content)
            paths[path] = seed_id
        ordered = sorted(paths)
        batches = [ordered[i:i + BATCH_FILES] for i in range(0, len(ordered), BATCH_FILES)]
        results = {}
        for verdicts in pool.map(lambda batch: check_batch(batch, BATCH_TIMEOUT), batches):
            for path, rule in verdicts.items():
                results[paths[path]] = rule
        return results


def read_index():
    if not INDEX.exists():
        return {}
    entries = (json.loads(line) for line in INDEX.read_text().splitlines() if line)
    return {entry["id"]: entry for entry in entries}


def write_atomically(path, content):
    partial = path.with_name(path.name + ".partial")
    partial.write_bytes(content)
    partial.replace(path)


def collect(names, limit, jobs):
    SEEDS.mkdir(parents=True, exist_ok=True)
    index = read_index()
    commits = {}
    seen = set()
    stats = collections.defaultdict(collections.Counter)
    added = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        for name in SOURCES:
            if name not in names:
                continue
            source = SOURCES[name]
            repository = source.repository
            if repository not in commits:
                commits[repository] = fetch(repository)
            records = extract(source, list_files(source, limit), pool)
            candidates = []
            contents = {}
            for record in records:
                row = stats[name, record["extraction"]]
                row["candidates"] += 1
                if "rejection" in record:
                    row[record["rejection"]] += 1
                    continue
                rule, content = prepare(base64.b64decode(record["code"]))
                if rule:
                    row[rule] += 1
                    continue
                seed_id = hashlib.sha1(content).hexdigest()[:16]
                contents[seed_id] = content
                candidates.append((seed_id, record))
            verdicts = check(contents, pool)
            for seed_id, record in candidates:
                row = stats[name, record["extraction"]]
                if verdicts[seed_id]:
                    row[verdicts[seed_id]] += 1
                    continue
                if seed_id in seen:
                    row["duplicate"] += 1
                    continue
                seen.add(seed_id)
                row["kept"] += 1
                target = SEEDS / (seed_id + ".rb")
                if not target.exists():
                    write_atomically(target, contents[seed_id])
                if seed_id not in index:
                    added += 1
                    row["added"] += 1
                    index[seed_id] = {
                        "id": seed_id,
                        "lang": "ruby",
                        "source_repo": repository.name,
                        "source_commit": commits[repository],
                        "source_path": record["path"],
                        "license": repository.license,
                        "bytes": len(contents[seed_id]),
                        "extraction": record["extraction"],
                    }
    write_atomically(INDEX, "".join(json.dumps(entry) + "\n" for entry in index.values()).encode())
    return stats, commits, added, len(index)


def table(stats):
    rules = [rule for rule in RULES if any(row[rule] for row in stats.values())]
    header = ["source", "extraction", "candidates", "kept", *rules]
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    total = collections.Counter()
    for (name, extraction), row in stats.items():
        total.update(row)
        cells = [name, extraction, *(str(row[key]) for key in header[2:])]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("| " + " | ".join(["total", "", *(str(total[key]) for key in header[2:])]) + " |")
    return "\n".join(lines)


def report(summary, commits, total):
    sources = "\n".join(f"- {r.name} ({r.url}) at `{commit}`, licence {r.license}: {', '.join(r.paths)}"
                        for r, commit in commits.items())
    return (f"# Ruby seed corpus\n\n## Command\n\n    {COMMAND} [--limit N] "
            f"[--sources {','.join(SOURCES)}] [--jobs N]\n\n"
            f"Seeds are written to `testing/data/seeds/ruby/`.\n\n## Sources\n\n{sources}\n\n"
            f"## Last full run\n\nSeeds in index: {total}\n\n{summary}\n")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="testing.suites.ruby")
    parser.add_argument("--limit", type=int, help="maximum upstream files per source")
    parser.add_argument("--sources", default=",".join(SOURCES))
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    options = parser.parse_args(argv)
    names = [name for name in options.sources.split(",") if name]
    unknown = sorted(set(names) - set(SOURCES))
    if unknown:
        parser.error("unknown sources: " + ", ".join(unknown))
    stats, commits, added, total = collect(names, options.limit, options.jobs)
    summary = table(stats)
    print(summary)
    print(f"added {added} new seeds, {total} seeds in {INDEX.relative_to(ROOT)}")
    if options.limit is None and set(names) == set(SOURCES):
        REPORT.write_text(report(summary, commits, total))


if __name__ == "__main__":
    main()

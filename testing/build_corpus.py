import argparse
import json
import multiprocessing
import os
import re
import signal
import statistics
import sys
import time
from collections import Counter, deque
from multiprocessing.connection import wait
from pathlib import Path

from nodes.base import KINDS
from nodes.validate import validate
from translation import js, php, ruby
from translation.errors import TranslationError

ROOT = Path(__file__).resolve().parent
SEEDS_ROOT = ROOT / "data" / "seeds"
OUT_ROOT = ROOT / "data" / "ir"
REPORT = ROOT / "corpus.md"

LANGUAGES = ("php", "js", "ruby")
MODULES = {"php": php, "js": js, "ruby": ruby}
SUFFIXES = {"php": ".php", "js": ".js", "ruby": ".rb"}

TIMEOUT = 20.0
MIN_NODES = 3
MAX_NODES = 1500
MAX_OPAQUE_RATIO = 0.5

INDEX = "index.jsonl"
SKIPPED = "skipped.jsonl"
TIMING = "timing.jsonl"

REASONS = ("translation_error", "exception", "crash", "timeout", "invalid",
           "too_small", "too_opaque", "too_large")


def skip(reason, kind="", message=""):
    return {"reason": reason, "type": kind, "message": message[:300]}


def quality(program, max_nodes):
    total = len(program.nodes)
    if total < MIN_NODES:
        return skip("too_small", message=f"{total} nodes")
    opaque = sum(1 for node in program.nodes.values() if node.KIND == "Opaque")
    if opaque > MAX_OPAQUE_RATIO * total:
        return skip("too_opaque", message=f"{opaque} of {total} nodes are Opaque")
    if total > max_nodes:
        return skip("too_large", message=f"{total} nodes")
    return None


def build_one(lang, source, target, max_nodes):
    try:
        program = MODULES[lang].translate(source)
        problems = validate(program)
        if problems:
            return skip("invalid", message="; ".join(problems[:5]))
        rejected = quality(program, max_nodes)
        if rejected:
            return rejected
        partial = f"{target}.tmp"
        program.save(partial)
        os.replace(partial, target)
    except TranslationError as error:
        return skip("translation_error", type(error).__name__, str(error))
    except BaseException as error:
        return skip("exception", type(error).__name__, str(error))
    return None


def serve(connection, inherited, max_nodes):
    os.setpgrp()
    for other in inherited:
        other.close()
    while True:
        try:
            task = connection.recv()
        except (EOFError, OSError):
            return
        if task is None:
            return
        connection.send(build_one(*task, max_nodes))


class Worker:
    def __init__(self, context, others, max_nodes):
        self.connection, child = context.Pipe()
        inherited = [w.connection for w in others] + [self.connection]
        self.process = context.Process(target=serve, args=(child, inherited, max_nodes),
                                       daemon=True)
        self.process.start()
        child.close()
        self.task = None
        self.deadline = None

    def assign(self, task, timeout):
        self.task = task
        self.deadline = time.monotonic() + timeout
        self.connection.send(task[1:])

    def kill(self):
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            self.process.kill()
        self.process.join()
        self.connection.close()

    def close(self):
        if self.task is None and self.process.is_alive():
            try:
                self.connection.send(None)
                self.process.join(2)
            except OSError:
                pass
        self.kill()


def run_pool(tasks, jobs, timeout, max_nodes):
    context = multiprocessing.get_context("fork")
    pending = deque(tasks)
    workers = []

    def spawn():
        workers.append(Worker(context, workers, max_nodes))

    def discard(worker):
        worker.kill()
        workers.remove(worker)

    try:
        while pending or any(w.task for w in workers):
            while pending and len(workers) < jobs:
                spawn()
            for worker in workers:
                if pending and worker.task is None:
                    worker.assign(pending.popleft(), timeout)
            busy = [w for w in workers if w.task]
            remaining = max(0.0, min(w.deadline for w in busy) - time.monotonic())
            ready = wait([w.connection for w in busy] + [w.process.sentinel for w in busy],
                         remaining)
            now = time.monotonic()
            for worker in busy:
                key = worker.task[0]
                if worker.connection in ready or worker.process.sentinel in ready:
                    try:
                        if not worker.connection.poll():
                            raise EOFError
                        outcome = worker.connection.recv()
                        worker.task = None
                    except (EOFError, OSError):
                        worker.process.join(5)
                        code = worker.process.exitcode
                        outcome = skip("crash", "WorkerDied", f"exit code {code}")
                        discard(worker)
                    yield key, outcome
                elif now >= worker.deadline:
                    discard(worker)
                    yield key, skip("timeout", message=f"exceeded {timeout:g} s")
    finally:
        for worker in list(workers):
            worker.close()


def read_lines(path):
    entries = []
    if path.exists():
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    entries.append(json.loads(line))
                except ValueError:
                    continue
    return entries


def write_lines(path, entries):
    partial = path.with_name(path.name + ".tmp")
    with open(partial, "w", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
    os.replace(partial, path)


def seed_files(seeds_root, lang):
    directory = seeds_root / lang
    if not directory.is_dir():
        return {}
    return {p.stem: p for p in sorted(directory.iterdir()) if p.suffix == SUFFIXES[lang]}


def build_language(lang, seeds, out, options):
    out.mkdir(parents=True, exist_ok=True)
    for leftover in out.glob("*.tmp"):
        leftover.unlink()
    skips = {e["id"]: e for e in read_lines(out / SKIPPED)}
    if options.force:
        for key in seeds:
            skips.pop(key, None)
            (out / f"{key}.json").unlink(missing_ok=True)
    write_lines(out / SKIPPED, [skips[k] for k in sorted(skips)])
    tasks = [(key, lang, str(path), str(out / f"{key}.json")) for key, path in seeds.items()
             if key not in skips and not (out / f"{key}.json").exists()]
    started = time.monotonic()
    done = 0
    with open(out / SKIPPED, "a", encoding="utf-8") as log:
        for key, outcome in run_pool(tasks, options.jobs, options.timeout, options.max_nodes):
            done += 1
            if outcome:
                skips[key] = {"id": key, **outcome}
                log.write(json.dumps(skips[key], sort_keys=True) + "\n")
                log.flush()
            if done % 1000 == 0:
                rate = done / (time.monotonic() - started)
                print(f"{lang}: {done}/{len(tasks)} ({rate:.0f}/s)", file=sys.stderr, flush=True)
    seconds = time.monotonic() - started
    write_lines(out / SKIPPED, [skips[k] for k in sorted(skips)])
    if tasks:
        entry = {"translated": len(tasks), "seconds": round(seconds, 2), "jobs": options.jobs}
        write_lines(out / TIMING, read_lines(out / TIMING) + [entry])
    return len(tasks), seconds


def describe(path, lang, origin):
    with open(path, encoding="ascii") as handle:
        nodes = json.load(handle)["nodes"]
    kinds = Counter(node["kind"] for node in nodes)
    categories = Counter()
    dialect = 0
    for kind, count in kinds.items():
        categories[KINDS[kind].CATEGORY] += count
        if KINDS[kind].DIALECT is not None and kind != "Opaque":
            dialect += count
    return {"id": path.stem, "lang": lang, "nodes": len(nodes), "opaque": kinds["Opaque"],
            "kinds": dict(sorted(kinds.items())), "control": categories["control"],
            "data": categories["data"], "dialect": dialect,
            "seed_source_repo": origin.get("source_repo"),
            "seed_source_path": origin.get("source_path")}


def build_index(lang, seeds_root, out):
    origins = {e["id"]: e for e in read_lines(seeds_root / lang / INDEX)}
    entries = [describe(path, lang, origins.get(path.stem, {}))
               for path in sorted(out.glob("*.json"))]
    write_lines(out / INDEX, entries)
    return entries


def normalized(message):
    return re.sub(r"\d+", "N", message).replace("\n", " ").replace("|", "\\|")[:150]


def grouped(records, key):
    counts = Counter()
    examples = {}
    for record in records:
        group = key(record)
        counts[group] += 1
        examples.setdefault(group, record)
    return [(group, count, examples[group]) for group, count in counts.most_common(15)]


def throughput(translated, seconds):
    rate = translated / seconds if seconds else 0.0
    return f"{translated} seeds in {seconds:.1f} s ({rate:.1f} programs/s)"


def section(lang, seeds, out, entries, run):
    kept = [e for e in entries if e["id"] in seeds]
    skips = [e for e in read_lines(out / SKIPPED) if e["id"] in seeds]
    reasons = Counter(e["reason"] for e in skips)
    sizes = [e["nodes"] for e in kept]
    total = sum(sizes)
    opaque = sum(e["opaque"] for e in kept)
    kinds = Counter()
    for entry in kept:
        kinds.update(entry["kinds"])
    dialects = Counter({k: v for k, v in kinds.items()
                        if KINDS[k].DIALECT is not None and k != "Opaque"})
    share = 100.0 * len(kept) / len(seeds) if seeds else 0.0
    lines = [f"## {lang}", "",
             f"- seeds: {len(seeds)}",
             f"- kept: {len(kept)} ({share:.2f}%)",
             f"- skipped: {len(skips)}"]
    lines += [f"  - {reason}: {reasons[reason]}" for reason in REASONS]
    missing = len(seeds) - len(kept) - len(skips)
    if missing:
        lines.append(f"- not attempted: {missing}")
    if kept:
        lines.append(f"- nodes per program: mean {statistics.mean(sizes):.1f}, "
                     f"median {statistics.median(sizes):g}, max {max(sizes)}")
        lines.append(f"- total nodes: {total}; Opaque: {opaque} ({100.0 * opaque / total:.2f}%)")
    if run is not None:
        lines.append(f"- this run: translated {throughput(*run)}")
    for past in read_lines(out / TIMING)[-3:]:
        lines.append(f"- recorded build: translated "
                     f"{throughput(past['translated'], past['seconds'])}, jobs {past['jobs']}")
    errors = [e for e in skips if e["reason"] == "translation_error"]
    if errors:
        lines += ["", "### Top TranslationError messages", "",
                  "| count | example seed | message |", "| --- | --- | --- |"]
        lines += [f"| {count} | {example['id']} | {group} |" for group, count, example
                  in grouped(errors, lambda e: normalized(e["message"]))]
    failures = [e for e in skips if e["reason"] in ("exception", "crash")]
    if failures:
        lines += ["", "### Top other exception types", "",
                  "| count | type | example seed | example message |", "| --- | --- | --- | --- |"]
        lines += [f"| {count} | {group} | {example['id']} | {normalized(example['message'])} |"
                  for group, count, example in grouped(failures, lambda e: e["type"])]
    for reason, title in (("invalid", "Top validation problems"),
                          ("timeout", "Timed out seeds")):
        chosen = [e for e in skips if e["reason"] == reason]
        if chosen:
            lines += ["", f"### {title}", "", "| count | example seed | message |",
                      "| --- | --- | --- |"]
            lines += [f"| {count} | {example['id']} | {group} |" for group, count, example
                      in grouped(chosen, lambda e: normalized(e["message"]))]
    if kept:
        lines += ["", "### KIND histogram (top 30)", "", "| KIND | count |", "| --- | --- |"]
        lines += [f"| {kind} | {count} |" for kind, count in kinds.most_common(30)]
        lines += ["", f"### Dialect KINDs (total {sum(dialects.values())}, Opaque excluded)", "",
                  "| KIND | count |", "| --- | --- |"]
        lines += [f"| {kind} | {count} |" for kind, count in dialects.most_common()]
    return "\n".join(lines) + "\n"


def parse_arguments(argv):
    parser = argparse.ArgumentParser(prog="python3 -m testing.build_corpus")
    parser.add_argument("--langs", default=",".join(LANGUAGES))
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--timeout", type=float, default=TIMEOUT)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--max-nodes", type=int, default=MAX_NODES)
    parser.add_argument("--seeds-root", type=Path, default=SEEDS_ROOT)
    parser.add_argument("--out-root", type=Path, default=OUT_ROOT)
    parser.add_argument("--report", type=Path)
    options = parser.parse_args(argv)
    options.langs = [lang for lang in options.langs.split(",") if lang]
    unknown = [lang for lang in options.langs if lang not in LANGUAGES]
    if unknown or not options.langs:
        parser.error(f"--langs must name some of {','.join(LANGUAGES)}")
    if options.jobs < 1 or options.timeout <= 0:
        parser.error("--jobs and --timeout must be positive")
    if options.report is None:
        default = options.out_root.resolve() == OUT_ROOT.resolve()
        options.report = REPORT if default else options.out_root / REPORT.name
    return options


def main(argv=None):
    options = parse_arguments(argv)
    sections = []
    for lang in LANGUAGES:
        out = options.out_root / lang
        requested = lang in options.langs
        if not requested and not (out / INDEX).exists():
            continue
        seeds = seed_files(options.seeds_root, lang)
        run = None
        if requested:
            seeds = dict(list(seeds.items())[:options.limit])
            run = build_language(lang, seeds, out, options)
            entries = build_index(lang, options.seeds_root, out)
        else:
            entries = read_lines(out / INDEX)
        sections.append(section(lang, seeds, out, entries, run))
    report = "# SeqIR corpus\n\n" + "\n".join(sections)
    options.report.parent.mkdir(parents=True, exist_ok=True)
    options.report.write_text(report, encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())

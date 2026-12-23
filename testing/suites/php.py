import argparse
import collections
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "testing" / "data" / "raw" / "php-src"
SEEDS = ROOT / "testing" / "data" / "seeds" / "php"
INDEX = SEEDS / "index.jsonl"
REPORT = Path(__file__).with_suffix(".md")
REPOSITORY = "https://github.com/php/php-src"
COMMAND = "testing/docker/run.sh python3 -m testing.suites.php"

DIRECTORIES = (
    "Zend/tests",
    "tests",
    "ext/standard/tests",
    "ext/opcache/tests",
    "ext/spl/tests",
    "ext/json/tests",
    "ext/reflection/tests",
    "ext/date/tests",
    "ext/pcre/tests",
    "ext/mbstring/tests",
    "ext/ctype/tests",
    "ext/random/tests",
)

ALLOWED_EXTENSIONS = frozenset(
    ("standard", "spl", "json", "reflection", "date", "pcre", "mbstring", "ctype", "random", "opcache",
     "zend opcache", "core")
)
ALLOWED_INI_PREFIXES = frozenset(
    ("opcache", "date", "pcre", "mbstring", "assert", "zend", "url_rewriter", "fiber", "random")
)
REQUEST_SECTIONS = (
    "STDIN", "POST", "POST_RAW", "GZIP_POST", "DEFLATE_POST", "PUT", "GET", "COOKIE", "ARGS", "CGI", "PHPDBG",
)

MAX_BYTES = 20 * 1024
LINT_TIMEOUT = 20
SCAN_TIMEOUT = 600
GIT_TIMEOUT = 1800
FLUSH_EVERY = 500

SECTION = re.compile(rb"^--([A-Z_]+)--[ \t\r]*$", re.MULTILINE)
MISSING_EXTENSION = re.compile(r"!\s*\\?extension_loaded\s*\(\s*['\"]([^'\"]+)['\"]", re.IGNORECASE)
WINDOWS_ONLY = re.compile(r"\b(windows[ -]only|only (for|on|valid for) windows|for windows only)\b", re.IGNORECASE)

NAME_BEFORE = r"(?<![A-Za-z0-9_$\x80-\U0010ffff])"
NAME_AFTER = r"(?![A-Za-z0-9_\x80-\U0010ffff])"


def word(name):
    return NAME_BEFORE + re.escape(name) + NAME_AFTER


def prefix(name):
    return NAME_BEFORE + re.escape(name)


def call(name):
    return NAME_BEFORE + re.escape(name) + r"\s*\("


WORDS = (
    "posix_kill", "chmod", "posix_setrlimit", "exec", "passthru", "system", "shell_exec", "popen", "proc_open",
    "unlink", "rmdir", "rename", "chown", "chgrp", "symlink", "eval", "create_function", "fopen",
    "file_put_contents", "fwrite", "mkdir", "tempnam", "tmpfile", "move_uploaded_file", "fsockopen", "pfsockopen",
    "setcookie", "set_time_limit",
)
PREFIXES = ("pcntl_", "stream_socket", "curl_", "socket_", "session_")
CALLS = ("link", "dl", "mail", "touch", "copy", "header", "exit", "die", "sleep", "usleep")

BANNED = [(name, re.compile(word(name), re.IGNORECASE)) for name in WORDS]
BANNED += [(name, re.compile(prefix(name), re.IGNORECASE)) for name in PREFIXES]
BANNED += [(name + "(", re.compile(call(name), re.IGNORECASE)) for name in CALLS]
BANNED += [
    ("ini_set memory_limit", re.compile(prefix("ini_set") + r"\s*\(\s*['\"]memory_limit['\"]", re.IGNORECASE)),
    ("__DIR__", re.compile(word("__DIR__"), re.IGNORECASE)),
    ("__FILE__", re.compile(word("__FILE__"), re.IGNORECASE)),
    ("$argv", re.compile(r"\$argv(?![A-Za-z0-9_])")),
    ("STDIN", re.compile(word("STDIN"))),
    ("php://stdin", re.compile(r"php://stdin", re.IGNORECASE)),
]

TOKEN_SCANNER = r"""
foreach (file('php://stdin', FILE_IGNORE_NEW_LINES) as $path) {
    foreach (PhpToken::tokenize(file_get_contents($path)) as $token) {
        if ($token->is([T_INCLUDE, T_INCLUDE_ONCE, T_REQUIRE, T_REQUIRE_ONCE])) {
            echo "includes_file\t$path\n";
            break;
        }
        if ($token->text === '`') {
            echo "backtick\t$path\n";
            break;
        }
    }
}
"""

Candidate = collections.namedtuple("Candidate", "seed_id content directory source_path")


def git(*arguments, cwd=None):
    completed = subprocess.run(
        ["git", *arguments], cwd=cwd, check=True, capture_output=True, text=True, timeout=GIT_TIMEOUT
    )
    return completed.stdout.strip()


def has_commit(path):
    if not (path / ".git").is_dir():
        return False
    try:
        git("rev-parse", "--verify", "HEAD", cwd=path)
    except subprocess.CalledProcessError:
        return False
    return True


def checkout():
    if not has_commit(RAW):
        shutil.rmtree(RAW, ignore_errors=True)
        RAW.parent.mkdir(parents=True, exist_ok=True)
        print(f"cloning {REPOSITORY}", flush=True)
        git("clone", "--depth", "1", "--filter=blob:none", "--sparse", REPOSITORY, str(RAW))
    git("sparse-checkout", "set", *DIRECTORIES, cwd=RAW)
    return git("rev-parse", "HEAD", cwd=RAW)


def license_of(source_path):
    license_file = RAW / "LICENSE"
    if source_path.startswith("Zend/") and (RAW / "Zend" / "LICENSE").is_file():
        license_file = RAW / "Zend" / "LICENSE"
    text = license_file.read_text(encoding="utf-8", errors="replace")
    if "Zend Engine License" in text:
        return "Zend-2.0"
    if "PHP License, version 3.01" in text:
        return "PHP-3.01"
    if "Redistribution and use in source and binary forms" in text:
        return "BSD-3-Clause"
    raise SystemExit(f"unrecognised licence in {license_file}")


def source_files():
    for directory in DIRECTORIES:
        base = RAW / directory
        for path in sorted(base.rglob("*")):
            if path.suffix in (".phpt", ".php") and path.is_file() and not path.is_symlink():
                yield directory, path


def sections(data):
    matches = list(SECTION.finditer(data))
    found = {}
    for position, match in enumerate(matches):
        end = matches[position + 1].start() if position + 1 < len(matches) else len(data)
        found[match.group(1).decode()] = data[match.end() + 1:end]
    return found


def needs_extension_through_ini(ini):
    for line in ini.splitlines():
        key = line.split("=", 1)[0].strip().lower()
        if key in ("extension", "zend_extension"):
            return True
        if "." in key and key.split(".", 1)[0] not in ALLOWED_INI_PREFIXES:
            return True
    return False


def section_rule(found):
    for name in REQUEST_SECTIONS:
        if name in found:
            return "request_input"
    text = {name: body.decode("utf-8", "replace") for name, body in found.items()}
    if needs_extension_through_ini(text.get("INI", "")):
        return "ini_extension"
    declared = [line.strip().lower() for line in text.get("EXTENSIONS", "").splitlines() if line.strip()]
    if any(name not in ALLOWED_EXTENSIONS for name in declared):
        return "extension"
    skip_check = text.get("SKIPIF", "")
    if any(name.lower() not in ALLOWED_EXTENSIONS for name in MISSING_EXTENSION.findall(skip_check)):
        return "skipif_unavailable"
    if WINDOWS_ONLY.search(skip_check):
        return "skipif_unavailable"
    if "FILE" not in found:
        return "no_file_section"
    return None


def extract(path):
    data = path.read_bytes()
    if path.suffix == ".php":
        if not data.startswith(b"<?php"):
            return None, "not_php_script"
        return data, None
    found = sections(data)
    rule = section_rule(found)
    if rule:
        return None, rule
    return found["FILE"], None


def content_rule(content):
    if len(content) > MAX_BYTES:
        return "too_large"
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return "not_utf8"
    if "<?" not in text:
        return "no_php_code"
    for name, pattern in BANNED:
        if pattern.search(text):
            return f"banned:{name}"
    return None


class Tally:
    def __init__(self):
        self.seen = collections.Counter()
        self.kept = collections.Counter()
        self.removed = collections.defaultdict(collections.Counter)

    def drop(self, rule, directory):
        self.removed[rule][directory] += 1


def gather(limit, tally):
    candidates = {}
    for count, (directory, path) in enumerate(source_files()):
        if limit is not None and count >= limit:
            break
        tally.seen[directory] += 1
        content, rule = extract(path)
        if not rule:
            content = content.rstrip(b"\r\n") + b"\n"
            rule = content_rule(content)
        if rule:
            tally.drop(rule, directory)
            continue
        seed_id = hashlib.sha1(content).hexdigest()[:16]
        if seed_id in candidates:
            tally.drop("duplicate", directory)
            continue
        candidates[seed_id] = Candidate(seed_id, content, directory, path.relative_to(RAW).as_posix())
    return list(candidates.values())


def scan_tokens(paths):
    completed = subprocess.run(
        ["php", "-d", "memory_limit=512M", "-r", TOKEN_SCANNER],
        input="".join(f"{path}\n" for path in paths),
        check=True, capture_output=True, text=True, timeout=SCAN_TIMEOUT,
    )
    return dict(reversed(line.split("\t", 1)) for line in completed.stdout.splitlines())


def lint(path):
    try:
        completed = subprocess.run(
            ["php", "-l", str(path)], stdin=subprocess.DEVNULL, capture_output=True, timeout=LINT_TIMEOUT
        )
    except subprocess.TimeoutExpired:
        return "lint_timeout"
    return None if completed.returncode == 0 else "lint_failed"


def load_index():
    records = {}
    if INDEX.exists():
        for line in INDEX.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if (SEEDS / f"{record['id']}.php").is_file():
                records[record["id"]] = record
    return records


def write_atomically(path, content):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(content)
    os.replace(temporary, path)


def write_index(records):
    lines = "".join(json.dumps(records[key]) + "\n" for key in sorted(records))
    write_atomically(INDEX, lines.encode("utf-8"))


def remove_orphans(records):
    for path in SEEDS.iterdir():
        orphan_seed = path.suffix == ".php" and path.stem not in records
        if orphan_seed or path.suffix == ".tmp":
            path.unlink()


def collect(limit, jobs):
    commit = checkout()
    SEEDS.mkdir(parents=True, exist_ok=True)
    records = load_index()
    tally = Tally()
    fresh = []
    for candidate in gather(limit, tally):
        if candidate.seed_id in records:
            tally.kept[candidate.directory] += 1
        else:
            fresh.append(candidate)
    added = 0
    with tempfile.TemporaryDirectory() as workspace:
        staged = {}
        for candidate in fresh:
            path = Path(workspace) / f"{candidate.seed_id}.php"
            path.write_bytes(candidate.content)
            staged[str(path)] = candidate
        flagged = scan_tokens(staged)
        for path, rule in flagged.items():
            candidate = staged.pop(path)
            tally.drop(rule if rule == "includes_file" else f"banned:{rule}", candidate.directory)
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            for candidate, rule in zip(staged.values(), pool.map(lint, staged)):
                if rule:
                    tally.drop(rule, candidate.directory)
                    continue
                write_atomically(SEEDS / f"{candidate.seed_id}.php", candidate.content)
                records[candidate.seed_id] = {
                    "id": candidate.seed_id,
                    "lang": "php",
                    "source_repo": REPOSITORY,
                    "source_commit": commit,
                    "source_path": candidate.source_path,
                    "license": license_of(candidate.source_path),
                    "bytes": len(candidate.content),
                }
                tally.kept[candidate.directory] += 1
                added += 1
                if added % FLUSH_EVERY == 0:
                    write_index(records)
    write_index(records)
    remove_orphans(records)
    return commit, tally, added, len(records)


def table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def summary(tally):
    directories = [name for name in DIRECTORIES if tally.seen[name]]
    overview = [
        (name, tally.seen[name], tally.kept[name], tally.seen[name] - tally.kept[name]) for name in directories
    ]
    seen, kept = sum(tally.seen.values()), sum(tally.kept.values())
    overview.append(("total", seen, kept, seen - kept))
    rules = sorted(tally.removed, key=lambda rule: (-sum(tally.removed[rule].values()), rule))
    breakdown = [
        (rule, *(tally.removed[rule][name] for name in directories), sum(tally.removed[rule].values()))
        for rule in rules
    ]
    return "\n\n".join((
        table(("directory", "seen", "kept", "removed"), overview),
        table(("rule", *directories, "total"), breakdown),
    ))


def report(commit, tally):
    licences = sorted({license_of(name + "/") for name in DIRECTORIES})
    return "\n".join((
        "# PHP seed corpus",
        "",
        f"- Source: {REPOSITORY}",
        f"- Commit: {commit}",
        f"- Licence: {', '.join(licences)}",
        f"- Command: `{COMMAND}`",
        "- Output: `testing/data/seeds/php/<id>.php` and `testing/data/seeds/php/index.jsonl`",
        "",
        "Each removed source file is counted once, under the first rule that matched it.",
        "",
        summary(tally),
        "",
    ))


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="python3 -m testing.suites.php")
    parser.add_argument("--limit", type=positive)
    parser.add_argument("--jobs", type=positive, default=os.cpu_count() or 1)
    options = parser.parse_args(arguments)
    commit, tally, added, total = collect(options.limit, options.jobs)
    print(f"commit {commit}")
    print(summary(tally))
    print(f"added {added} seeds, index holds {total}")
    if options.limit is None:
        write_atomically(REPORT, report(commit, tally).encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

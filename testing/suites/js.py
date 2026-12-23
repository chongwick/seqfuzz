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
RAW_DIR = ROOT / "testing" / "data" / "raw"
SEEDS_DIR = ROOT / "testing" / "data" / "seeds" / "js"
INDEX_PATH = SEEDS_DIR / "index.jsonl"
SUMMARY_PATH = Path(__file__).with_suffix(".md")
COMMAND = "testing/docker/run.sh python3 -m testing.suites.js [--limit N] [--sources v8,webkit,test262,quickjs] [--jobs N]"

Source = collections.namedtuple("Source", "name repo url subdir license")

SOURCES = [
    Source("webkit", "WebKit/WebKit", "https://github.com/WebKit/WebKit", "JSTests/stress", "BSD-2-Clause"),
    Source("v8", "v8/v8", "https://github.com/v8/v8", "test/mjsunit", "BSD-3-Clause"),
    Source("test262", "tc39/test262", "https://github.com/tc39/test262", "test/language", "BSD-3-Clause"),
    Source("quickjs", "bellard/quickjs", "https://github.com/bellard/quickjs", "tests", "MIT"),
]

MAX_BYTES = 20 * 1024
CHECK_TIMEOUT_SECONDS = 20
CLONE_TIMEOUT_SECONDS = 3600
NODE_FLAGS = ["--no-experimental-detect-module"]

GLOBAL_NAME = r"(?<![\w$.])"
UNSAFE_PATTERNS = [
    ("require", GLOBAL_NAME + r"require\s*\("),
    ("dynamic_import", GLOBAL_NAME + r"import\s*\("),
    ("process", GLOBAL_NAME + r"process\s*(?:\?\.|\.|\[)"),
    ("child_process", r"\bchild_process\b"),
    ("fs", GLOBAL_NAME + r"fs\s*(?:\?\.|\.|\[)"),
    ("worker", r"\bWorker\b"),
    ("quit", GLOBAL_NAME + r"quit\s*\("),
    ("load", GLOBAL_NAME + r"load\s*\("),
    ("load_relative", r"\bloadRelativeToScript\s*\("),
    ("read", GLOBAL_NAME + r"read\s*\("),
    ("read_file", GLOBAL_NAME + r"readFile\s*\("),
    ("os_std", GLOBAL_NAME + r"(?:os|std)\s*(?:\?\.|\.|\[)"),
    ("atomics_wait", r"\bAtomics\s*\.\s*wait(?:Async)?\b"),
    ("agent", r"\$262\s*\.\s*agent\b"),
    (
        "shell_io",
        GLOBAL_NAME
        + r"(?:d8\s*\.|(?:writeFile|readline|readbuffer|loadString|runString|runFile|loadModule|importScripts|system)\s*\()",
    ),
]
UNSAFE = [(name, re.compile(pattern)) for name, pattern in UNSAFE_PATTERNS]

TEST262_FLAG_RULES = [("module", "t262_module"), ("async", "t262_async"), ("raw", "t262_raw")]

RULES = (
    ["fixture", "too_large", "not_utf8", "t262_module", "t262_async", "t262_raw", "t262_negative"]
    + [name for name, _ in UNSAFE_PATTERNS]
    + ["empty", "module_or_await", "syntax_error", "check_timeout", "not_script_goal", "duplicate"]
)

NATIVE_PATTERN = re.compile(r"%(_?[A-Z]\w*)\s*\(")
FLAGS_LINE_PATTERN = re.compile(r"^[ \t]*//[ \t]*Flags:.*(?:\r?\n|$)", re.MULTILINE)
FRONT_MATTER_PATTERN = re.compile(r"/\*---(.*?)---\*/", re.DOTALL)
LEADING_TRIVIA_PATTERN = re.compile(r"\A(?:\s+|//[^\n]*(?:\n|\Z)|/\*.*?\*/|#![^\n]*(?:\n|\Z))+", re.DOTALL)
KEYWORDS_BEFORE_EXPRESSION = {
    "return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw",
    "case", "do", "else", "yield", "await",
}

SCRIPT_GOAL_CHECKER = """
const fs = require('fs');
const vm = require('vm');
const rejected = [];
for (const path of fs.readFileSync(0, 'utf8').split('\\n').filter(Boolean)) {
  try {
    new vm.Script(fs.readFileSync(path, 'utf8'), {filename: path});
  } catch (error) {
    rejected.push(path);
  }
}
process.stdout.write(JSON.stringify(rejected));
"""


def log(message):
    print(message, file=sys.stderr, flush=True)


def run_git(arguments):
    return subprocess.run(
        ["git", *arguments],
        check=True,
        capture_output=True,
        timeout=CLONE_TIMEOUT_SECONDS,
        env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
    ).stdout.decode("utf-8", "replace").strip()


def fetch_source(source):
    checkout = RAW_DIR / source.name
    try:
        if not (checkout / ".git").is_dir():
            partial = RAW_DIR / (source.name + ".partial")
            shutil.rmtree(partial, ignore_errors=True)
            shutil.rmtree(checkout, ignore_errors=True)
            log(f"cloning {source.url}")
            run_git(["clone", "--depth", "1", "--filter=blob:none", "--sparse", source.url, str(partial)])
            run_git(["-C", str(partial), "sparse-checkout", "set", source.subdir])
            partial.rename(checkout)
        if not (checkout / source.subdir).is_dir():
            run_git(["-C", str(checkout), "sparse-checkout", "set", source.subdir])
        if not (checkout / source.subdir).is_dir():
            log(f"skipping {source.name}: {source.subdir} is missing")
            return None
        return run_git(["-C", str(checkout), "rev-parse", "HEAD"])
    except (OSError, subprocess.SubprocessError) as error:
        log(f"skipping {source.name}: {error}")
        detail = getattr(error, "stderr", None)
        if detail:
            log(detail.decode("utf-8", "replace"))
        return None


def list_test_files(source, limit):
    found = []
    for directory, subdirectories, names in os.walk(RAW_DIR / source.name / source.subdir):
        subdirectories.sort()
        for name in names:
            path = Path(directory) / name
            if name.endswith(".js") and not path.is_symlink():
                found.append(path)
    found.sort()
    return found if limit is None else found[:limit]


def previous_significant(mask, position):
    index = position - 1
    while index >= 0 and mask[index].isspace():
        index -= 1
    return index


def word_ending_at(mask, index):
    start = index
    while start >= 0 and (mask[start].isalnum() or mask[start] in "_$"):
        start -= 1
    return "".join(mask[start + 1:index + 1])


def expression_may_start_at(mask, position):
    index = previous_significant(mask, position)
    if index < 0:
        return True
    character = mask[index]
    if character == "]":
        return False
    if character.isalnum() or character in "_$":
        return word_ending_at(mask, index) in KEYWORDS_BEFORE_EXPRESSION
    return True


def skip_quoted(text, position, quote):
    index = position + 1
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == quote or text[index] == "\n":
            return index + 1
        index += 1
    return index


def skip_regex(text, position):
    index = position + 1
    in_class = False
    while index < len(text) and text[index] != "\n":
        character = text[index]
        if character == "\\":
            index += 2
            continue
        if character == "[":
            in_class = True
        elif character == "]":
            in_class = False
        elif character == "/" and not in_class:
            return index + 1
        index += 1
    return index


def scan_template(text, position):
    index = position
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == "`":
            return index + 1, False
        if text.startswith("${", index):
            return index + 2, True
        index += 1
    return index, False


def mask_source(text):
    code = list(text)
    uncommented = list(text)
    brace_stack = []
    index = 0

    def blank(target, start, end, filler):
        for offset in range(start, min(end, len(target))):
            if target[offset] != "\n":
                target[offset] = filler

    while index < len(text):
        character = text[index]
        end = index + 1
        if text.startswith("//", index):
            end = text.find("\n", index)
            end = len(text) if end < 0 else end
            blank(code, index, end, " ")
            blank(uncommented, index, end, " ")
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            end = len(text) if end < 0 else end + 2
            blank(code, index, end, " ")
            blank(uncommented, index, end, " ")
        elif character in "\"'":
            end = skip_quoted(text, index, character)
            blank(code, index, end, "0")
        elif character == "/" and expression_may_start_at(code, index):
            end = skip_regex(text, index)
            blank(code, index, end, "0")
        elif character == "`" or (character == "}" and brace_stack and brace_stack[-1] == "template"):
            if character == "}":
                brace_stack.pop()
            end, opens_substitution = scan_template(text, index + 1)
            blank(code, index, end, "0")
            if opens_substitution:
                brace_stack.append("template")
                code[end - 1] = "("
        elif character == "{":
            brace_stack.append("block")
        elif character == "}" and brace_stack:
            brace_stack.pop()
        index = end
    return "".join(code), "".join(uncommented)


def rewrite_native_calls(text):
    if not NATIVE_PATTERN.search(text):
        return text
    code, uncommented = mask_source(text)
    pieces = []
    copied_up_to = 0
    for match in NATIVE_PATTERN.finditer(uncommented):
        start = match.start()
        inside_literal = code[start] == "0"
        if not inside_literal and not expression_may_start_at(code, start):
            continue
        pieces.append(text[copied_up_to:start])
        pieces.append("__native_" + match.group(1) + "(")
        copied_up_to = match.end()
    pieces.append(text[copied_up_to:])
    return "".join(pieces)


def test262_rule(text):
    front_matter = FRONT_MATTER_PATTERN.search(text)
    if not front_matter:
        return None
    body = front_matter.group(1).replace("\r", "")
    if re.search(r"^\s*negative\s*:", body, re.MULTILINE):
        return "t262_negative"
    flags = re.search(r"^\s*flags\s*:[ \t]*(\[[^\]]*\]|(?:\n[ \t]*-[ \t]*\S+)+)", body, re.MULTILINE)
    if flags:
        words = set(re.findall(r"\w+", flags.group(1)))
        for flag, rule in TEST262_FLAG_RULES:
            if flag in words:
                return rule
    return None


def unsafe_rule(text):
    _, uncommented = mask_source(text)
    for name, pattern in UNSAFE:
        if pattern.search(uncommented):
            return name
    return None


def strip_headers(text):
    text = FLAGS_LINE_PATTERN.sub("", text)
    return LEADING_TRIVIA_PATTERN.sub("", text)


def prepare_file(source, path):
    if source.name == "test262" and path.name.endswith("_FIXTURE.js"):
        return "fixture", None, False
    if path.stat().st_size > MAX_BYTES:
        return "too_large", None, False
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        return "not_utf8", None, False
    if source.name == "test262":
        rule = test262_rule(text)
        if rule:
            return rule, None, False
    text = strip_headers(text)
    rewritten = False
    if source.name == "v8":
        replaced = rewrite_native_calls(text)
        rewritten = replaced != text
        text = replaced
    rule = unsafe_rule(text)
    if rule:
        return rule, None, rewritten
    text = text.rstrip()
    if not text:
        return "empty", None, rewritten
    return None, (text + "\n").encode("utf-8"), rewritten


def node_check(node, path):
    try:
        completed = subprocess.run(
            [node, *NODE_FLAGS, "--check", path],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=CHECK_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return None
    return completed.returncode == 0


def classify_syntax(node, path):
    passed = node_check(node, path)
    if passed is None:
        return "check_timeout"
    if passed:
        return None
    module_path = path[:-3] + ".mjs"
    shutil.copyfile(path, module_path)
    return "module_or_await" if node_check(node, module_path) else "syntax_error"


def reject_non_scripts(node, paths):
    completed = subprocess.run(
        [node, "-e", SCRIPT_GOAL_CHECKER],
        input="\n".join(paths).encode("utf-8"),
        capture_output=True,
        check=True,
        timeout=600,
    )
    return set(json.loads(completed.stdout))


def process_source(node, source, commit, limit, jobs):
    files = list_test_files(source, limit)
    counts = collections.Counter(seen=len(files))
    candidates = []
    accepted = []
    with tempfile.TemporaryDirectory() as workspace:
        for number, path in enumerate(files):
            rule, content, rewritten = prepare_file(source, path)
            if rule:
                counts[rule] += 1
                continue
            staged = os.path.join(workspace, f"{number}.js")
            Path(staged).write_bytes(content)
            candidates.append((path, staged, content, rewritten))
        log(f"{source.name}: syntax checking {len(candidates)} of {len(files)} files")
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            verdicts = list(pool.map(lambda item: classify_syntax(node, item[1]), candidates))
        passing = []
        for candidate, verdict in zip(candidates, verdicts):
            if verdict:
                counts[verdict] += 1
            else:
                passing.append(candidate)
        rejected = reject_non_scripts(node, [candidate[1] for candidate in passing])
    checkout = RAW_DIR / source.name
    for path, staged, content, rewritten in passing:
        if staged in rejected:
            counts["not_script_goal"] += 1
            continue
        record = {
            "id": hashlib.sha1(content).hexdigest()[:16],
            "lang": "js",
            "source_repo": source.repo,
            "source_commit": commit,
            "source_path": path.relative_to(checkout).as_posix(),
            "license": source.license,
            "bytes": len(content),
        }
        accepted.append((record, content, rewritten))
    return counts, accepted


def seed_path(seed_id):
    return SEEDS_DIR / f"{seed_id}.js"


def write_atomically(path, content):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(content)
    os.replace(temporary, path)


def load_index():
    if not INDEX_PATH.exists():
        return {}
    records = (json.loads(line) for line in INDEX_PATH.read_text("utf-8").splitlines() if line.strip())
    return {record["id"]: record for record in records if seed_path(record["id"]).exists()}


def save_index(records):
    lines = "".join(json.dumps(records[seed_id]) + "\n" for seed_id in sorted(records))
    write_atomically(INDEX_PATH, lines.encode("utf-8"))
    for path in SEEDS_DIR.iterdir():
        if path != INDEX_PATH and (path.suffix != ".js" or path.stem not in records):
            path.unlink()


def format_table(names, totals):
    rows = [["rule", *names, "total"]]
    for column in ["seen", "kept", "native_rewritten", *RULES]:
        values = [totals[name][column] for name in names]
        rows.append([column, *map(str, values), str(sum(values))])
    lines = ["| " + " | ".join(row) + " |" for row in rows]
    lines.insert(1, "|" + "---|" * len(rows[0]))
    return "\n".join(lines)


def write_summary(table, results, total):
    sources = "\n".join(
        f"| {source.name} | {source.url} | `{source.subdir}` | {source.license} | `{commit}` |"
        for source, commit, _, _ in results
    )
    text = "\n".join(
        [
            "# JavaScript seed corpus",
            "",
            "```",
            COMMAND,
            "```",
            "",
            "Output: `testing/data/seeds/js/<id>.js` and `testing/data/seeds/js/index.jsonl`.",
            "",
            "## Sources",
            "",
            "| name | repository | path | license | commit |",
            "|---|---|---|---|---|",
            sources,
            "",
            "## Last full run",
            "",
            table,
            "",
            f"Total seeds: {total}",
            "",
        ]
    )
    write_atomically(SUMMARY_PATH, text.encode("utf-8"))


def parse_arguments():
    names = [source.name for source in SOURCES]
    parser = argparse.ArgumentParser(prog="testing.suites.js")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--sources", default=",".join(names))
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    arguments = parser.parse_args()
    requested = [name.strip() for name in arguments.sources.split(",") if name.strip()]
    unknown = set(requested) - set(names)
    if unknown:
        parser.error("unknown sources: " + ", ".join(sorted(unknown)))
    if arguments.jobs < 1 or (arguments.limit is not None and arguments.limit < 0):
        parser.error("--jobs must be positive and --limit must not be negative")
    arguments.selected = [source for source in SOURCES if source.name in requested]
    return arguments


def main():
    arguments = parse_arguments()
    node = shutil.which("node")
    if node is None:
        sys.exit("node was not found; run inside testing/docker/run.sh")
    SEEDS_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    results = []
    skipped = []
    for source in arguments.selected:
        commit = fetch_source(source)
        if commit is None:
            skipped.append(source.name)
            continue
        counts, accepted = process_source(node, source, commit, arguments.limit, arguments.jobs)
        results.append((source, commit, counts, accepted))

    previous = load_index()
    records = dict(previous)
    claimed = set()
    for source, _, counts, accepted in results:
        for record, content, rewritten in accepted:
            if record["id"] in claimed:
                counts["duplicate"] += 1
                continue
            claimed.add(record["id"])
            if not seed_path(record["id"]).exists():
                write_atomically(seed_path(record["id"]), content)
            records[record["id"]] = record
            counts["kept"] += 1
            counts["native_rewritten"] += int(rewritten)
    save_index(records)

    table = format_table([source.name for source, _, _, _ in results], {s.name: c for s, _, c, _ in results})
    print(table)
    for source, commit, _, _ in results:
        print(f"{source.name} commit: {commit}")
    print(f"seeds added: {len(set(records) - set(previous))}")
    print(f"seeds total: {len(records)}")
    if skipped:
        print("sources skipped: " + ", ".join(skipped))
    if arguments.limit is None and len(results) == len(SOURCES):
        write_summary(table, results, len(records))


if __name__ == "__main__":
    main()

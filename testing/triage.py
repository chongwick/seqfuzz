import fcntl
import hashlib
import json
import os
import re
import shutil
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from testing.runners.registry import BIG_STACK, DEFAULT_STACK, EXTENSIONS

SIGNATURE_FRAMES = 3
SIGNATURE_LINES = 5
ATTEMPTS = 3
MAX_REPRODUCERS = 5
EXHAUSTED_SHARE = 0.9
SHALLOW_SHARE = 0.5
BIG_STACK_TIMEOUT = 30.0
RSS_LIMIT = "AddressSanitizer: hard rss limit exhausted"
STACK_FAULTS = ("SIGSEGV", "SIGBUS", "Segmentation fault", "Bus Error")
SKIPPED_NATIVE = ("[anon]", "libc.so", "ld-linux", "kill", "uv_kill", "posix.so")
KEYWORDS = frozenset((
    "abstract as async await begin break case catch class const continue def default delete do "
    "echo else elseif elsif end ensure enum extends false final finally fn for foreach function "
    "if implements import in instanceof interface let lambda loop match module new next nil "
    "null of private protected public redo rescue retry return self static super switch then "
    "this throw trait true try typeof unless until use var when while with yield").split())
SHAPE_TOKEN = re.compile(
    r"'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"|`(?:\\.|[^`\\])*`"
    r"|\$?[A-Za-z_]\w*(?:\s*\()?|\d[\w.]*|\S")
SANITIZER_HEADER = re.compile(
    r"(?:ERROR: (?P<asan>(?:Address|HWAddress|Leak)Sanitizer): (?P<asan_error>[^\n]*))"
    r"|(?:WARNING: (?P<msan>(?:Memory|Thread)Sanitizer): (?P<msan_error>[^\n]*))"
    r"|(?:^(?P<file>[^\n]*?):\d+:\d+: runtime error: (?P<ub_error>[^\n]*))", re.MULTILINE)
BENIGN_SANITIZER = re.compile(
    r"^(?:stack-overflow|out-of-memory|allocation-size-too-big|requested allocation size"
    r"|calloc-overflow|rss limit)")
BENIGN_FATAL = re.compile(
    r"heap out of memory|Reached heap limit|process out of memory|Fatal JavaScript out of memory"
    r"|Fatal JavaScript invalid size|near heap limit|failed to allocate memory"
    r"|stack level too deep|Maximum call stack size exceeded|Allowed memory size")
SANITIZER_FRAME = re.compile(r"^\s*#\d+\s+0x[0-9a-fA-F]+\s+(?P<body>.+?)\s*$")
NODE_FRAME = re.compile(r"^\s*\d+: 0x[0-9a-fA-F]+ (?P<body>\S.*?) \[[^\]]*\]\s*$")
RUBY_FRAME = re.compile(r"^\S*?\((?P<name>[A-Za-z_][\w.]*)(?:\+0x[0-9a-fA-F]+)?\)(?: \[0x|\s+\S+:\d+)")
LOCATION = re.compile(
    r"\s+(?:\([^()]*\+0x[0-9a-fA-F]+\)|\S*/\S*|\S+\.(?:c|cc|cpp|h|hpp|rs):\d+(?::\d+)?|<null>)$")
BUILD_ID = re.compile(r"\s+\(BuildId: \w+\)$")
RUNTIME_PREFIXES = ("__asan", "__interceptor", "___interceptor", "__interception", "__sanitizer",
                    "__ubsan", "__msan", "__tsan", "__lsan", "__hwasan", "__libc_", "__GI_",
                    "__pthread", "__kernel", "__restore", "__assert", "operator new",
                    "operator delete", "v8::base::", "zend_mm_")
RUNTIME_FRAMES = frozenset((
    "malloc", "free", "calloc", "realloc", "memcpy", "memmove", "memset", "memcmp", "strlen",
    "strcmp", "strncmp", "abort", "raise", "gsignal", "pthread_kill", "fprintf", "_emalloc",
    "_efree", "_erealloc", "_safe_emalloc", "_ecalloc", "__zend_malloc", "__zend_calloc",
    "__zend_realloc", "ruby_xmalloc", "ruby_xfree", "xmalloc", "xfree", "die", "rb_bug",
    "rb_vm_bugreport", "rb_print_backtrace", "rb_bug_for_fatal_signal", "sigsegv", "sigbus",
    "V8_Fatal", "V8_Dcheck", "node::Abort", "node::Assert", "node::OnFatalError",
    "node::DumpNativeBacktrace"))
SCRIPT_PATH = re.compile(r"[^\s'\"`():]+\.(?:php|js|mjs|cjs|rb)\b(?::\d+)*")
DIRECTORIES = re.compile(r"(?:\.{0,2}/)?(?:[\w.+@-]+/)+")
ADDRESS = re.compile(r"0x[0-9a-fA-F]+|\b(?=[0-9a-f]*\d)[0-9a-f]{8,}\b")
NUMBER = re.compile(r"\d+")
RUBY_BUG = re.compile(r"^(?:[^\n]*?: )?\[BUG\] (?P<message>[^\n]*)", re.MULTILINE)
RUST_PANIC = re.compile(r"^thread '[^\n]*?'(?: \(\d+\))? panicked at (?P<where>[^\n]*)"
                        r"(?:\n(?P<message>[^\n]*))?", re.MULTILINE)
V8_HEADER = re.compile(r"^# Fatal error in (?P<where>[^\n]*)(?P<rest>(?:\n#[^\n]*)*)",
                       re.MULTILINE)
V8_CHECK = re.compile(r"(?:Debug check failed:|Check failed:|unreachable code)[^\n]*")
HEAP_CORRUPTED = re.compile(r"^zend_mm_heap corrupted", re.MULTILINE)
ASSERTION = re.compile(
    r"^[^\n]*(?:Assertion [`'\"][^\n]*failed|Assertion failed\b|Assertion Failed:"
    r"|\.(?:c|cc|cpp|h):\d+[^\n]*\bassert\()[^\n]*", re.MULTILINE)
NODE_FATAL = re.compile(r"^FATAL ERROR: (?P<message>[^\n]*)", re.MULTILINE)


@dataclass
class Finding:
    kind: str
    signature: str
    summary: str
    bare: bool = False
    backtrace: tuple = ()
    reproduced: str | None = None
    survived_big_stack: bool | None = None


def normalise(text):
    text = SCRIPT_PATH.sub("SCRIPT", text)
    text = DIRECTORIES.sub("", text)
    text = ADDRESS.sub("ADDR", text)
    return NUMBER.sub("N", text).strip()


def digest(text):
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:12]


def strip_arguments(name):
    name = name.removesuffix(" const")
    if not name.endswith(")"):
        return name
    depth = 0
    for index in range(len(name) - 1, -1, -1):
        depth += {")": 1, "(": -1}.get(name[index], 0)
        if depth == 0:
            return name[:index] or name
    return name


def function_name(body):
    body = BUILD_ID.sub("", body)
    if body.startswith("("):
        return os.path.basename(body.strip("()").split("+")[0])
    body = body.removeprefix("in ")
    while (shorter := LOCATION.sub("", body)) != body:
        body = shorter
    return re.sub(r"\.(?:constprop|isra|part|cold)(?:\.\d+)?", "", strip_arguments(body))


def is_runtime(name):
    return name.startswith(RUNTIME_PREFIXES) or name in RUNTIME_FRAMES


def top_frames(text):
    names = []
    started = False
    for line in text.splitlines():
        found = SANITIZER_FRAME.match(line) or NODE_FRAME.match(line)
        if found:
            name = function_name(found["body"])
        elif found := RUBY_FRAME.match(line):
            name = found["name"]
        elif started and not line.strip():
            break
        else:
            continue
        started = True
        if not is_runtime(name):
            names.append(name)
        if len(names) == SIGNATURE_FRAMES:
            break
    return names


def finding(kind, language, parts, description, frames):
    signature = ":".join([language, *parts] + (["|".join(frames)] if frames else []))
    summary = f"{description} in {frames[0]}" if frames else description
    return Finding(kind, signature, " ".join(summary.split())[:300])


def error_type(line):
    line = line.removeprefix("attempting ")
    return re.split(r" on | in | at |:| \(| 0x", line)[0].strip()


def sanitizer_finding(text, language):
    headers = list(SANITIZER_HEADER.finditer(text))
    for header in headers:
        frames = top_frames(text[header.end():])
        if header["ub_error"] is not None:
            source = os.path.basename(header["file"])
            message = normalise(header["ub_error"])
            return finding("sanitizer", language, ["ubsan", source, message],
                           f"ubsan: {source}: {header['ub_error']}", frames)
        tool = header["asan"] or header["msan"]
        error = error_type(header["asan_error"] or header["msan_error"] or "")
        if tool == "LeakSanitizer" or BENIGN_SANITIZER.match(error):
            continue
        short = tool.removesuffix("Sanitizer").lower().replace("address", "a") + "san"
        return finding("sanitizer", language, [short, normalise(error)],
                       f"{tool}: {error}", frames)
    if headers:
        return None
    return finding("sanitizer", language, ["sanitizer", digest(last_lines(text))],
                   "sanitizer report without header", top_frames(text))


def yjit_finding(text, language):
    found = RUST_PANIC.search(text)
    if not found:
        return None
    message = f"{found['where']} {found['message'] or ''}"
    return finding("internal_error", language, ["panic", normalise(message)],
                   f"panic at {message}", top_frames(text[found.end():]))


def ruby_bug_finding(text, language):
    found = RUBY_BUG.search(text)
    if not found:
        return None
    message = found["message"]
    if "Assertion Failed" in message:
        kind = "assertion"
    elif message.startswith(("Segmentation fault", "Bus Error", "Illegal instruction")):
        kind = "crash"
    else:
        kind = "internal_error"
    return finding(kind, language, ["bug", normalise(message)], f"[BUG] {message}",
                   top_frames(text[found.end():].split("C level backtrace information")[-1]
                              .lstrip(" -\n")))


def v8_finding(text, language, crashed):
    header = V8_HEADER.search(text)
    check = V8_CHECK.search(text)
    if not header and not (crashed and check):
        return None
    if check:
        message = check.group(0)
        kind = "assertion" if "heck failed" in message else "internal_error"
    else:
        lines = [line.lstrip("# ") for line in header["rest"].splitlines()]
        message = next((line for line in lines
                        if line and not line.startswith("FailureMessage")), header["where"])
        kind = "internal_error"
    start = header.end() if header else check.end()
    return finding(kind, language, ["v8", normalise(message)], message.rstrip(" ."),
                   top_frames(text[start:].split("Native stack trace -----")[-1].lstrip(" -\n")))


def heap_finding(text, language):
    if not HEAP_CORRUPTED.search(text):
        return None
    return finding("internal_error", language, ["zend_mm_heap corrupted"],
                   "zend_mm_heap corrupted", top_frames(text))


def assertion_finding(text, language):
    found = ASSERTION.search(text)
    if not found:
        return None
    line = re.sub(r"^\S+\[\d+\]: |^\w+: (?=\S+:\d+)", "", found.group(0).strip(" #"))
    return finding("assertion", language, ["assert", normalise(line)], line,
                   top_frames(text[found.end():].split("Native stack trace -----")[-1]
                              .lstrip(" -\n")))


def node_finding(text, language):
    found = NODE_FATAL.search(text)
    if not found:
        return None
    message = found["message"]
    return finding("internal_error", language, ["fatal", normalise(message)],
                   f"FATAL ERROR: {message}",
                   top_frames(text[found.end():].split("Native stack trace -----")[-1]
                              .lstrip(" -\n")))


def last_lines(text):
    lines = [normalise(line) for line in text.splitlines() if line.strip()]
    return "\n".join(lines[-SIGNATURE_LINES:])


def fatal_finding(text, language, crashed):
    report = None
    if language == "ruby":
        report = yjit_finding(text, language) or ruby_bug_finding(text, language)
    elif language == "js":
        report = v8_finding(text, language, crashed)
    elif language == "php":
        report = heap_finding(text, language)
    if report or not crashed:
        return report
    report = assertion_finding(text, language)
    if not report and language == "js":
        report = node_finding(text, language)
    return report


def classify(result, language):
    text = result.stderr_tail
    if result.status == "ok" or RSS_LIMIT in text:
        return None
    if language == "php" and "zend_variable.c" in text:
        return None
    if result.status == "sanitizer":
        return sanitizer_finding(text, language)
    crashed = result.status == "crash"
    report = fatal_finding(text, language, crashed)
    if report:
        return None if BENIGN_FATAL.search(report.summary) else report
    if not crashed:
        return None
    return Finding("crash", f"{language}:{result.signal}:{digest(last_lines(text))}",
                   f"killed by {result.signal}", bare=True)


def source_shape(source):
    shape = []
    for token in SHAPE_TOKEN.findall(source):
        word = token.rstrip("( \t\r\n")
        if token[0] in "'\"`" and len(token) > 1:
            shape.append("S")
        elif token[0].isdigit():
            shape.append("N")
        elif token[0].isalpha() or token[0] in "_$":
            call = token.endswith("(") and not token.startswith("$")
            shape.append(token if call or word in KEYWORDS else "V")
        else:
            shape.append(token)
    return " ".join(shape)


def native_frames(report):
    names = []
    for name in report.frames if report else ():
        if not name.startswith(SKIPPED_NATIVE) and not is_runtime(name):
            names.append(name)
    return tuple(names[:SIGNATURE_FRAMES])


def stack_share(report, limit):
    if report is None or report.stack_used is None:
        return None
    return report.stack_used / limit


def survives_big_stack(runner, path, timeout, attempts):
    for _ in range(attempts):
        result, report = runner.probe(path, max(timeout * 4, BIG_STACK_TIMEOUT), stack=BIG_STACK,
                                      core_limit=64 * 1024 * 1024)
        if result.status not in ("crash", "sanitizer"):
            continue
        share = stack_share(report, BIG_STACK)
        if share is None or share < EXHAUSTED_SHARE:
            return True, report
    return False, None


def diagnosed_frames(runner, path, timeout):
    result, _ = runner.probe(path, timeout, core_limit=0, diagnostic=True)
    header = SANITIZER_HEADER.search(result.stderr_tail)
    return tuple(top_frames(result.stderr_tail[header.end():])) if header else ()


def confirm(finding, runner, path, timeout=10.0, attempts=ATTEMPTS):
    stack_suspect = finding.kind == "crash" and any(
        name in finding.signature for name in STACK_FAULTS)
    probes = [runner.probe(path, timeout, core_limit=None if finding.kind == "crash" else 0)
              for _ in range(attempts)]
    reports = [report for _, report in probes if report]
    matches = 0
    for result, _ in probes:
        again = classify(result, runner.language)
        if again and (again.signature == finding.signature
                      or finding.bare and again.bare and again.summary == finding.summary):
            matches += 1
    survived = None
    if stack_suspect:
        deterministic = all(result.status == "crash" for result, _ in probes)
        survived, big_report = survives_big_stack(runner, path, timeout,
                                                  1 if deterministic else attempts)
        if big_report:
            reports.append(big_report)
        if not survived:
            nondeterministic = any(result.status in ("ok", "error") for result, _ in probes)
            shallow = finding.bare and any(
                (share := stack_share(report, DEFAULT_STACK)) is not None
                and share < SHALLOW_SHARE for report in reports)
            if not (nondeterministic or shallow):
                return None
    changes = {"reproduced": f"{matches} of {attempts}", "survived_big_stack": survived}
    if finding.bare:
        signal_name = finding.signature.split(":")[1]
        frames = next(filter(None, map(native_frames, reports)), ())
        if frames:
            changes["signature"] = ":".join(
                (runner.language, signal_name, "native", "|".join(frames)))
            changes["summary"] = f"killed by {signal_name} in {frames[0]}"
            changes["backtrace"] = next(r.frames for r in reports if native_frames(r))
        else:
            source = Path(path).read_text(encoding="utf-8", errors="replace")
            changes["signature"] = ":".join(
                (finding.signature, "shape", digest(source_shape(source))))
    elif runner.diagnostic_asan_options and finding.kind == "crash" \
            and " in " not in finding.summary:
        frames = diagnosed_frames(runner, path, timeout)
        if frames:
            changes["signature"] = f"{finding.signature}:{'|'.join(frames)}"
            changes["summary"] = f"{finding.summary} in {frames[0]}"
            changes["backtrace"] = frames
    return replace(finding, **changes)


def slug(signature):
    readable = re.sub(r"[^A-Za-z0-9._-]+", "-", signature).strip("-.")[:80]
    return f"{readable}-{digest(signature)}"


def write_json(path, value):
    text = value if isinstance(value, str) else json.dumps(value, indent=2, default=str)
    replace_text(path, text)


def replace_text(path, text):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8", errors="replace")
    os.replace(temporary, path)


def save_finding(finding, result, language, mode, source_path, program_json, lineage,
                 root="testing/data/crashes"):
    parent = Path(root) / language
    parent.mkdir(parents=True, exist_ok=True)
    directory = parent / slug(finding.signature)
    extension = EXTENSIONS[language]
    record = directory / "finding.json"
    size = os.path.getsize(source_path)
    content = hashlib.sha1(Path(source_path).read_bytes()).hexdigest()[:16]
    details = {**asdict(finding), "language": language, "mode": mode, "status": result.status,
               "exit_code": result.exit_code, "signal": result.signal,
               "duration": result.duration, "size": size}

    def write_reproducer(target):
        target.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_path, target / f"test.{extension}")
        write_json(target / "program.json", program_json)
        write_json(target / "lineage.json", lineage)
        replace_text(target / "stderr.txt", result.stderr_tail)

    with open(parent / ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        directory.mkdir(exist_ok=True)
        previous = json.loads(record.read_text(encoding="utf-8")) if record.exists() else None
        kept = directory / "reproducers"
        distinct = len(list(kept.glob("*/finding.json")))
        slot = kept / content
        if distinct < MAX_REPRODUCERS and not (slot / "finding.json").exists():
            write_reproducer(slot)
            write_json(slot / "finding.json", details)
            distinct += 1
        count = previous["count"] + 1 if previous else 1
        if previous and size >= previous["size"]:
            write_json(record, {**previous, "count": count, "distinct": distinct})
            return str(directory)
        write_reproducer(directory)
        write_json(record, {**details, "count": count, "distinct": distinct})
    return str(directory)

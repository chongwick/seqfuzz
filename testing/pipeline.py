import bisect
import hashlib
import json
import multiprocessing
import os
import random
import re
import signal
import statistics
import tempfile
import threading
import time
import traceback
from collections import Counter, deque, namedtuple
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from itertools import accumulate
from multiprocessing.connection import wait
from pathlib import Path

from lifting import js, php, ruby
from lifting.base import CHAIN_MEMBERS
from lifting.degrade import Adapter, Pool, prepare
from mutation.engine import count_origins, mutate
from nodes.program import Program, Seq
from testing.runners.base import RunResult
from testing.runners.registry import EXTENSIONS, LANGUAGES, WORK_ROOT, get_runner, remove_tree
from testing.triage import Finding, classify, confirm, digest, save_finding

IR_ROOT = Path("testing/data/ir")
BUG_ROOT = Path("testing/data/pilot/bugs")
INDEX = "index.jsonl"
MIN_NODES = 5
MAX_NODES = 400
DONOR_COUNT = 3
STAGE_SECONDS = 60
BUG_CAP = 5
SYNTAX_CAP = 1000
SOURCE_WEIGHTS = {"ruby/spec": 0.2, "js/webkit": 0.4}
REPOSITORIES = {"tc39/test262": "test262", "v8/v8": "v8", "WebKit/WebKit": "webkit",
                "bellard/quickjs": "quickjs"}
LIFTERS = {"php": php.lift_program, "js": js.lift_program, "ruby": ruby.lift_program}
POOLED_KINDS = frozenset(("Opaque", "GenYield", "BlockYield", "VarVar"))
MARKER = "@@SEQFUZZ:{}@@"
MARKER_PATTERN = re.compile(r"@@SEQFUZZ:(\d+)@@")

Entry = namedtuple("Entry", "id nodes source")


class StageFailure(Exception):
    def __init__(self, stage, type_name, message, program=None, trace=""):
        super().__init__(f"{stage}: {type_name}: {message}")
        self.stage = stage
        self.type = type_name
        self.message = message
        self.program = program
        self.trace = trace

    def describe(self):
        return {"stage": self.stage, "type": self.type, "message": self.message[:500]}


class StageTimeout(Exception):
    pass


@dataclass
class Candidate:
    program: Program
    lineage: dict


@dataclass
class Realised:
    source: str
    prepared_program: Program
    stats: dict


@dataclass
class Outcome:
    mode: str
    syntax_valid: bool
    result: RunResult
    finding: Finding | None = None
    error_class: str | None = None
    error_detail: str | None = None
    source_path: str | None = None
    seconds: dict = field(default_factory=dict)


def _expire(number, frame):
    raise StageTimeout("stage exceeded its time limit")


@contextmanager
def stage(name, program=None, clock=None, limit=STAGE_SECONDS):
    limited = limit is not None and threading.current_thread() is threading.main_thread()
    started = time.monotonic()
    if limited:
        previous = signal.signal(signal.SIGALRM, _expire)
        signal.setitimer(signal.ITIMER_REAL, limit)
    try:
        yield
    except StageFailure:
        raise
    except Exception as error:
        raise StageFailure(name, type(error).__name__, str(error), program,
                           traceback.format_exc(limit=-12)) from error
    finally:
        if limited:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)
        if clock is not None:
            clock[name] = clock.get(name, 0.0) + time.monotonic() - started


def source_of(language, repository, path):
    repository = repository or ""
    parts = (path or "").split("/")
    if language == "js":
        return "js/" + REPOSITORIES.get(repository, "other")
    if language == "ruby":
        if repository.endswith("ruby/spec"):
            return "ruby/spec"
        return "ruby/" + ("test_ruby" if parts[0] == "test" else parts[0] or "other")
    return "php/" + ("/".join(parts[:2]) if parts[0] == "ext" else parts[0] or "other")


class Corpus:
    def __init__(self, root=IR_ROOT, min_nodes=MIN_NODES, max_nodes=MAX_NODES, weights=None,
                 seeds_root=None):
        self.root = Path(root)
        self.seeds_root = Path(seeds_root) if seeds_root else self.root.parent / "seeds"
        self.weights = SOURCE_WEIGHTS if weights is None else weights
        self.entries = {}
        self._bounds = {}
        for language in LANGUAGES:
            path = self.root / language / INDEX
            found = []
            if path.exists():
                with open(path, encoding="utf-8") as handle:
                    for line in handle:
                        row = json.loads(line)
                        if min_nodes <= row["nodes"] <= max_nodes:
                            origin = source_of(language, row.get("seed_source_repo"),
                                               row.get("seed_source_path"))
                            found.append(Entry(row["id"], row["nodes"], origin))
            self.entries[language] = found
            self._bounds[language] = list(accumulate(
                self.weights.get(entry.source, 1.0) for entry in found))

    def sizes(self):
        return {language: len(found) for language, found in self.entries.items()}

    def languages(self):
        return [language for language in LANGUAGES if self.entries[language]]

    def sample_entry(self, rng, language=None, donor=False):
        language = language or rng.choice(self.languages())
        found = self.entries[language]
        if not found:
            raise ValueError(f"no {language} programs in {self.root}")
        if donor:
            return language, rng.choice(found)
        bounds = self._bounds[language]
        if bounds[-1] <= 0:
            raise ValueError(f"every {language} program has weight 0")
        place = bisect.bisect_right(bounds, rng.random() * bounds[-1])
        return language, found[min(place, len(found) - 1)]

    def sample_id(self, rng, language=None, donor=False):
        language, entry = self.sample_entry(rng, language, donor)
        return language, entry.id

    def sample(self, rng, language=None, donor=False):
        return self.load(*self.sample_id(rng, language, donor))

    def load(self, language, key):
        return Program.load(self.root / language / f"{key}.json")

    def original(self, language, key):
        path = self.seeds_root / language / f"{key}.{EXTENSIONS[language]}"
        return path if path.exists() else None

    def pool(self, per_language=400):
        programs = []
        for language in self.languages():
            found = self.entries[language]
            step = max(1, len(found) // per_language)
            programs.extend(self.load(language, e.id) for e in found[::step][:per_language])
        pool = Pool.from_programs(programs)
        for language in self.languages():
            pool.sample(language, "data", random.Random(0))
        return pool


def derived_rng(*parts):
    return random.Random(":".join(str(part) for part in parts))


def parse_arm(arm):
    kind, _, language = arm.partition(":")
    if kind not in ("pooled", "native", "seed") or (kind == "pooled" and language) \
            or (kind == "native" and not language) or (language and language not in LANGUAGES):
        raise ValueError(f"unknown arm {arm!r}")
    return kind, language or None


def generate(corpus, rng, arm, mutation_config=None, rng_seed=None, clock=None):
    kind, language = parse_arm(arm)
    lineage = {"arm": arm, "rng_seed": rng_seed, "target": None, "donors": [],
               "mutation": None, "origins": None, "nodes": None}
    with stage("load", None, clock):
        language, entry = corpus.sample_entry(rng, language)
        lineage["target"] = {"id": entry.id, "language": language, "source": entry.source}
        program = corpus.load(language, entry.id)
        chosen = []
        if kind == "native":
            chosen = [corpus.sample_entry(rng, language, True) for _ in range(DONOR_COUNT)]
        elif kind == "pooled":
            chosen = [corpus.sample_entry(rng, name, True) for name in corpus.languages()]
        lineage["donors"] = [{"id": e.id, "language": name, "source": e.source}
                             for name, e in chosen]
        donors = [corpus.load(name, e.id) for name, e in chosen]
    if kind != "seed":
        try:
            with stage("mutate", program, clock):
                program, lineage["mutation"] = mutate(program, donors, rng, mutation_config)
        except StageFailure as failure:
            failure.lineage = lineage
            raise
    lineage["origins"] = count_origins(program)
    lineage["nodes"] = len(program.nodes)
    return Candidate(program, lineage)


class OriginAdapter(Adapter):
    def __init__(self, program, target):
        super().__init__(program, target)
        self.origin = None
        self.coverage = {}

    def tracked(self, method, node):
        before = self.rewritten
        self.origin = node.origin
        method(node)
        self.entry()["rewritten"] += self.rewritten - before

    def entry(self):
        return self.coverage.setdefault(self.origin, {"rewritten": 0, "unmapped": {}})

    def missed(self, name):
        super().missed(name)
        names = self.entry()["unmapped"]
        names[name] = names.get(name, 0) + 1

    def visit(self, node):
        self.tracked(super().visit, node)

    def reference(self, node):
        self.tracked(super().reference, node)

    def parent(self, node):
        self.tracked(super().parent, node)

    def handler(self, node):
        self.tracked(super().handler, node)


def builtin_coverage(program, target):
    adapter = OriginAdapter(program.clone(), target)
    totals = adapter.run()
    return {"rewritten": totals["rewritten"], "unmapped": totals["unmapped"],
            "by_origin": adapter.coverage}


def is_null(node):
    return node.KIND == "Literal" and node.attrs["value"] == "NULL" \
        and node.attrs["type"] == "special"


def dialect_fates(before, after, target):
    fates = {"degraded": Counter(), "null": Counter(), "pool": Counter(), "removed": Counter()}
    for nid, node in before.nodes.items():
        if node.is_native(target):
            continue
        final = after.nodes.get(nid)
        if final is None:
            fate = "removed"
        elif is_null(final):
            fate = "null"
        elif node.KIND in POOLED_KINDS and final.KIND == "Assign" \
                and after.slots[final.operands[0]] not in before.nodes:
            fate = "pool"
        else:
            fate = "degraded"
        fates[fate][node.KIND] += 1
    return {name: dict(sorted(counts.items())) for name, counts in fates.items()}


def lift_to(program, target):
    return LIFTERS[target](program)


def realise(candidate, target_language, pool=None, rng=None, measure=True, clock=None):
    program = candidate.program
    stats = {}
    with stage("prepare", program, clock):
        prepared = prepare(program, target_language, pool, rng)
    with stage("lift", prepared, clock):
        source = lift_to(prepared, target_language)
        source.encode("utf-8")
    if measure:
        with stage("measure", program, clock):
            stats["builtins"] = builtin_coverage(program, target_language)
            stats["dialect"] = dialect_fates(program, prepared, target_language)
    stats["source_bytes"] = len(source.encode("utf-8"))
    stats["prepared_nodes"] = len(prepared.nodes)
    return Realised(source, prepared, stats)


def with_markers(program):
    marked = program.clone()
    items = marked.root.items
    fresh = []
    count = 0
    for index, item in enumerate(items):
        fresh.append(item)
        follower = items[index + 1] if index + 1 < len(items) else None
        if isinstance(follower, Seq) and marked.nodes[follower.head].KIND in CHAIN_MEMBERS:
            continue
        text = marked.new_node("Literal", attrs={"type": "str", "value": MARKER.format(count)})
        fresh.append(marked.new_node("Print", operands=[marked.new_slot(text.nid)],
                                     attrs={"newline": True}).nid)
        count += 1
    marked.root.items = fresh
    return marked, count


QUOTED = re.compile(r"\"[^\"\n]*\"|'[^'\n]*'|`[^`\n]*`|#<[^\n]*>|\{[^\n]*\}|\[[^\n]*\]")
VARIABLE = re.compile(r"\$?\b(v|blk_|f)\d+\b")
SUFFIXED = re.compile(r"\b([A-Za-z]\w*?)_\d+\b")
DIGITS = re.compile(r"-?\d+(?:\.\d+)?")
PLACE = re.compile(r"(?:^| )(?:in|on) \S*/\S+(?::\d+| on line \d+)$")
TEMPORARY = re.compile(r"\S*seqfuzz-work/[^\s:'\")]+(?::\d+)?")
ADDRESS = re.compile(r"0x[0-9a-fA-F]{6,}")
RUBY_SYNTAX = re.compile(r"^ +\| +\^~* (?P<text>.+)$", re.MULTILINE)
PHP_UNCAUGHT = re.compile(r"PHP Fatal error:  Uncaught (?P<type>[\w\\@]+)(?:: |\b)(?P<text>.*)")
PHP_FATAL = re.compile(r"PHP (?P<type>Fatal|Parse|Compile|Core|Recoverable fatal) error:  (?P<text>.*)")
JS_ERROR = re.compile(
    r"^(?:Uncaught )?(?P<type>[A-Za-z_$][\w$.]*)(?: \[(?P<code>[\w ]+)\])?(?:: (?P<text>.*))?$")
JS_STACK = re.compile(r"^    at ")
RUBY_PLACE = r"^(?:\(eval at [^)]*\)|\S+?)(?::\d+)?(?::in [^\n]*?')?: "
RUBY_ERROR = re.compile(RUBY_PLACE + r"(?P<text>.*?) ?\((?P<type>[A-Z][\w:]*)\)$")
RUBY_BARE = re.compile(r"^(?:\(eval at [^)]*\)|\S+?)(?::\d+)?:in [^\n]*?': (?P<text>.*)$")
MESSAGES = {
    "php": (
        (r"^Call to undefined function (?P<d>.*?)\(\)", "Call to undefined function"),
        (r"^Call to undefined method (?P<d>.*?)\(\)", "Call to undefined method"),
        (r"^Call to a member function (?P<d>\S+)\(\) on (?P<k>.*)$", "Call to a member function on {k}"),
        (r"^Call to (?:private|protected) (?P<d>.*)$", "Call to a non-public method"),
        (r"^(?:Class|Interface|Trait) \"(?P<d>.*)\" not found", "Class not found"),
        (r"^Undefined constant \"?(?P<d>.*?)\"?$", "Undefined constant"),
        (r"^Undefined class constant (?P<d>.*)$", "Undefined class constant"),
        (r"^Access to undeclared static property (?P<d>.*)$", "Undeclared static property"),
        (r"^Unsupported operand types: (?P<d>.*)$", "Unsupported operand types"),
        (r"^Too few arguments to function (?P<d>.*?),", "Too few arguments to function"),
        (r"^(?P<d>\S+\(\)) expects (?P<k>at least|at most|exactly) .*$", "Wrong builtin argument count"),
        (r"^(?P<d>\S+\(\): Argument #\d+ (?:\(\S+\) )?must be of type .*)$", "Argument type mismatch"),
        (r"^(?P<d>\S+\(\): Argument #\d+ .*)$", "Argument value rejected"),
        (r"^Cannot use object of type (?P<d>.*) as array", "Cannot use object as array"),
        (r"^Attempt to assign property (?P<d>.*) on (?P<k>\S+)$", "Attempt to assign property on {k}"),
        (r"^Object of class (?P<d>.*) could not be converted to (?P<k>\S+)$",
         "Object could not be converted to {k}"),
        (r"^Allowed memory size", "Allowed memory size exhausted"),
        (r"^Cannot redeclare (?P<d>.*?)(?: \(.*)?$", "Cannot redeclare"),
        (r"^Cannot access offset of type (?P<d>.*) on (?P<k>\S+)", "Cannot access offset on {k}"),
        (r"^Cannot instantiate (?P<k>interface|abstract class|trait|enum) (?P<d>.*)$",
         "Cannot instantiate {k}"),
    ),
    "js": (
        (r"^(?P<d>.*) is not a function(?: or its return value is not iterable)?$",
         "x is not a function"),
        (r"^(?P<d>.*) is not defined$", "x is not defined"),
        (r"^(?P<d>.*) is not iterable.*$", "x is not iterable"),
        (r"^(?P<d>.*) is not a constructor$", "x is not a constructor"),
        (r"^Cannot read (?:private )?propert(?:y|ies) of (?P<k>undefined|null) \(reading (?P<d>.*)\)$",
         "Cannot read properties of {k}"),
        (r"^Cannot set propert(?:y|ies) of (?P<k>undefined|null) \(setting (?P<d>.*)\)$",
         "Cannot set properties of {k}"),
        (r"^Class constructor (?P<d>\S+) cannot be invoked without 'new'$",
         "Class constructor invoked without new"),
        (r"^Class extends value (?P<d>.*) is not a constructor or null$",
         "Class extends a non-constructor"),
        (r"^Cannot access (?P<d>.*) before initialization$", "Access before initialization"),
        (r"^Cannot convert (?P<d>.*) to a BigInt$", "Cannot convert to a BigInt"),
        (r"^Cannot use 'in' operator (?P<d>.*)$", "Cannot use 'in' operator"),
        (r"^Method (?P<d>.*) called on incompatible receiver.*$",
         "Method called on incompatible receiver"),
    ),
    "ruby": (
        (r"^undefined local variable or method '(?P<d>.*?)' for .*$",
         "undefined local variable or method"),
        (r"^undefined method '(?P<d>.*?)' for (?P<r>.*)$", "undefined method"),
        (r"^private method '(?P<d>.*?)' called for (?P<r>.*)$",
         "private method called"),
        (r"^uninitialized constant (?P<d>.*)$", "uninitialized constant"),
        (r"^wrong number of arguments (?P<d>.*)$", "wrong number of arguments"),
        (r"^no implicit conversion (?:of |from )?(?P<d>.*)$", "no implicit conversion"),
        (r"^(?P<d>.* can't be coerced into .*)$", "x can't be coerced into y"),
        (r"^(?P<d>comparison of .*) failed$", "comparison failed"),
        (r"^superclass (?P<d>.*)$", "superclass problem"),
        (r"^(?P<d>.*?) is not a (?P<k>class|module|symbol).*$", "x is not a {k}"),
        (r"^can't modify frozen (?P<k>\S+?)(?:: (?P<d>.*))?$", "can't modify frozen {k}"),
        (r"^(?:unsupported|bad|invalid) value (?P<d>.*)$", "invalid value"),
        (r"^can't convert (?P<d>.*)$", "can't convert"),
    ),
}
RULES = {language: tuple((re.compile(pattern), name) for pattern, name in rows)
         for language, rows in MESSAGES.items()}


def compact(text):
    text = ADDRESS.sub("ADDR", TEMPORARY.sub("SCRIPT", text))
    text = VARIABLE.sub(lambda m: m.group(1).rstrip("_") + "N", text)
    return " ".join(SUFFIXED.sub(r"\1", text).split())[:160]


def generic(text):
    return DIGITS.sub("N", QUOTED.sub("X", compact(text)))[:100].strip()


def class_and_detail(language, type_name, text):
    text = PLACE.sub("", text.strip())
    kind = compact(type_name)
    for pattern, name in RULES[language]:
        found = pattern.match(text)
        if found:
            groups = found.groupdict()
            label = name.format(k=generic(groups.get("k") or "value"))
            detail = compact(groups.get("d") or "")
            receiver = f" for {compact(groups['r'])}" if groups.get("r") else ""
            return f"{kind}: {label}", detail + receiver
    message = generic(text)
    return (f"{kind}: {message}" if message else kind), compact(text)


def php_error(text):
    found = PHP_UNCAUGHT.search(text)
    if found:
        return class_and_detail("php", found["type"], found["text"])
    found = PHP_FATAL.search(text)
    if found:
        return class_and_detail("php", f"{found['type']} error", found["text"])
    return None


def js_error(text):
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if JS_STACK.match(line):
            start = index - 1
            while start > 0 and lines[start - 1].strip() and not lines[start - 1].endswith("^"):
                start -= 1
            for candidate in lines[start:index]:
                found = JS_ERROR.match(candidate)
                if found:
                    return class_and_detail("js", found["type"], found["text"] or "")
            break
    for index, line in enumerate(lines[:-1]):
        if line.strip() and not line.strip("~^ \t"):
            rest = next((later for later in lines[index + 1:] if later.strip()), "")
            found = JS_ERROR.match(rest)
            if found and found["type"].endswith("Error"):
                return class_and_detail("js", found["type"], found["text"] or "")
            return "uncaught non-Error value", compact(rest)
    return None


def ruby_error(text):
    first = None
    for line in text.splitlines():
        if ": warning: " in line:
            continue
        found = RUBY_ERROR.match(line)
        if found:
            syntax = RUBY_SYNTAX.search(text) if found["type"] == "SyntaxError" else None
            return class_and_detail("ruby", found["type"], (syntax or found)["text"])
        if first is None:
            first = RUBY_BARE.match(line)
    if first:
        return class_and_detail("ruby", "error", first["text"])
    return None


EXTRACTORS = {"php": php_error, "js": js_error, "ruby": ruby_error}


def error_class(result, language):
    if result.status == "ok":
        return None, None
    if result.status == "timeout":
        return "timeout", None
    found = EXTRACTORS[language](result.stderr_tail)
    if result.signal is not None:
        fatal = re.search(r"FATAL ERROR: (.*)", result.stderr_tail)
        cause = generic(fatal.group(1)) if fatal else "no message"
        return f"{result.signal}: {cause}", None
    if found:
        return found
    if language == "php":
        found = php_error(result.stdout_tail.replace("Fatal error: ", "PHP Fatal error:  "))
        if found:
            return found
    return f"exit {result.exit_code} without a message", compact(result.stderr_tail[-160:])


@contextmanager
def workspace():
    root = Path(os.environ.get("SEQFUZZ_WORK_DIR") or WORK_ROOT).resolve()
    root.mkdir(parents=True, exist_ok=True)
    directory = tempfile.mkdtemp(prefix="source-", dir=root)
    try:
        yield Path(directory)
    finally:
        remove_tree(directory)


def runner_for(language, mode):
    return get_runner(language, None if mode == "default" else mode)


def write_source(directory, language, source):
    path = Path(directory) / f"program.{EXTENSIONS[language]}"
    path.write_text(source, encoding="utf-8")
    return path


def execute(realised, target_language, modes=("default",), timeout=5.0, directory=None,
            clock=None):
    if directory is None:
        with workspace() as fresh:
            return execute(realised, target_language, modes, timeout, fresh, clock)
    path = write_source(directory, target_language, realised.source)
    outcomes = []
    with stage("syntax", realised.prepared_program, clock, None):
        valid = runner_for(target_language, modes[0]).syntax_check(path)
    for mode in modes:
        runner = runner_for(target_language, mode)
        with stage("run", realised.prepared_program, clock, None):
            result = runner.run(path, timeout)
        name, detail = error_class(result, target_language)
        outcomes.append(Outcome(runner.mode, valid, result, classify(result, target_language),
                                name, detail, str(path)))
        if not valid:
            break
    return outcomes


def reproduces(outcome, language, timeout):
    result = runner_for(language, outcome.mode).run(outcome.source_path, timeout * 2)
    again = classify(result, language)
    return again is not None and again.signature == outcome.finding.signature


def execution_depth(realised, target_language, mode, timeout, clock=None):
    with stage("depth", realised.prepared_program, clock, None):
        marked, total = with_markers(realised.prepared_program)
        source = lift_to(marked, target_language)
        with workspace() as directory:
            path = write_source(directory, target_language, source)
            result = runner_for(target_language, mode).run(path, timeout)
    reached = [int(m) + 1 for m in MARKER_PATTERN.findall(result.stdout_tail)]
    return {"statements": total, "reached": max(reached, default=0), "status": result.status}


class BugStore:
    def __init__(self, root=BUG_ROOT, run="run", cap=BUG_CAP):
        self.root = Path(root)
        self.run = run
        self.cap = cap

    def slot(self, directory, key, suffix, cap):
        directory.mkdir(parents=True, exist_ok=True)
        for number in range(cap):
            path = directory / f"{self.run}-{key}-{number}{suffix}"
            try:
                return open(path, "x", encoding="utf-8", errors="replace"), path
            except FileExistsError:
                continue
        return None, None

    def failure(self, failure, lineage, language=None):
        shape = re.sub(r"\d+", "N", f"{failure.type}: {failure.message}")
        handle, path = self.slot(self.root / failure.stage, digest(shape), ".json", self.cap)
        if handle is None:
            return None
        with handle:
            json.dump({**failure.describe(), "language": language, "lineage": lineage,
                       "traceback": failure.trace,
                       "program": failure.program.to_json() if failure.program else None}, handle)
        return str(path)

    def syntax(self, realised, language, outcome, lineage):
        directory = self.root / "syntax" / language
        handle, path = self.slot(directory, digest(realised.source), ".json", 1)
        if handle is None:
            return None
        with handle:
            json.dump({"language": language, "lineage": lineage,
                       "error_class": outcome.error_class, "error_detail": outcome.error_detail,
                       "status": outcome.result.status,
                       "stderr": outcome.result.stderr_tail[:4000],
                       "program": realised.prepared_program.to_json()}, handle)
        path.with_suffix(f".{EXTENSIONS[language]}").write_text(realised.source, encoding="utf-8")
        return str(path)


@dataclass
class Settings:
    corpus: Corpus
    pool: Pool | None
    seed: int = 0
    modes: tuple = ("default",)
    timeout: float = 5.0
    targets: tuple = LANGUAGES
    depth: bool = True
    bugs: BugStore = field(default_factory=BugStore)
    crashes: str = "testing/data/pilot/crashes"
    mutation: object = None


def realise_seeded(settings, candidate, key, language, clock=None):
    return realise(candidate, language, settings.pool, derived_rng(key, language), clock=clock)


def run_target(settings, candidate, key, language):
    clock = {}
    record = {"failure": None, "stats": None, "source_sha1": None, "syntax_valid": None,
              "runs": [], "depth": None, "bug": None, "seconds": clock}
    lineage = {"id": key, **candidate.lineage}
    try:
        realised = realise_seeded(settings, candidate, key, language, clock)
        record["stats"] = realised.stats
        record["source_sha1"] = hashlib.sha1(realised.source.encode("utf-8")).hexdigest()
        with workspace() as directory:
            outcomes = execute(realised, language, settings.modes, settings.timeout, directory,
                               clock)
            record["syntax_valid"] = outcomes[0].syntax_valid
            if not outcomes[0].syntax_valid:
                record["bug"] = settings.bugs.syntax(realised, language, outcomes[0], lineage)
            for outcome in outcomes:
                record["runs"].append(run_record(settings, realised, outcome, lineage, language,
                                                 clock))
        first = outcomes[0]
        if settings.depth and first.syntax_valid and first.result.status == "error":
            record["depth"] = execution_depth(realised, language, first.mode, settings.timeout,
                                              clock)
    except StageFailure as failure:
        record["failure"] = failure.describe()
        record["bug"] = settings.bugs.failure(failure, lineage, language)
    return record


def crashing_parents(settings, language, mode, lineage):
    if lineage["mutation"] is None:
        return None
    found = []
    for parent in [lineage["target"], *lineage["donors"]]:
        name = f"{parent['language']}/{parent['id']}"
        rng = derived_rng("parent", parent["id"], language)
        try:
            program = settings.corpus.load(parent["language"], parent["id"])
            realised = realise(Candidate(program, {}), language, settings.pool, rng, False)
            with workspace() as directory:
                outcome = execute(realised, language, (mode,), settings.timeout, directory)[0]
                crashed = outcome.finding is not None and confirm(
                    outcome.finding, runner_for(language, mode), outcome.source_path,
                    settings.timeout) is not None
        except StageFailure:
            continue
        original = settings.corpus.original(parent["language"], parent["id"])
        if not crashed and original is not None and parent["language"] == language:
            runner = runner_for(language, mode)
            found_original = classify(runner.run(original, settings.timeout), language)
            crashed = found_original is not None and confirm(
                found_original, runner, original, settings.timeout) is not None
        if crashed and name not in found:
            found.append(name)
    return found


def run_record(settings, realised, outcome, lineage, language, clock=None):
    result = outcome.result
    entry = {"mode": outcome.mode, "status": result.status, "exit_code": result.exit_code,
             "signal": result.signal, "duration": round(result.duration, 4),
             "error_class": outcome.error_class, "error_detail": outcome.error_detail,
             "finding": None, "dropped": None}
    if outcome.finding is None:
        return entry
    with stage("confirm", realised.prepared_program, clock, None):
        finding = confirm(outcome.finding, runner_for(language, outcome.mode),
                          outcome.source_path, settings.timeout)
    if finding is None:
        entry["dropped"] = {**asdict(outcome.finding), "reason": "stack exhaustion"}
    else:
        entry["finding"] = {
            **asdict(finding),
            "reproduces": not finding.reproduced.startswith("0 "),
            "crashing_parents": crashing_parents(settings, language, outcome.mode, lineage),
            "directory": save_finding(finding, result, language, outcome.mode,
                                      outcome.source_path,
                                      realised.prepared_program.to_json(), lineage,
                                      settings.crashes)}
    return entry


def candidate_for(settings, arm, index, clock=None):
    key = f"{settings.seed}:{arm}:{index}"
    if arm == "seed":
        languages = settings.corpus.languages()
        arm = f"seed:{languages[index % len(languages)]}"
    return key, generate(settings.corpus, derived_rng(key), arm, settings.mutation, key, clock)


def original_run(settings, target, clock):
    path = settings.corpus.original(target["language"], target["id"])
    if path is None:
        return None
    with stage("original", None, clock, None):
        result = runner_for(target["language"], settings.modes[0]).run(path, settings.timeout)
    name, detail = error_class(result, target["language"])
    return {"status": result.status, "error_class": name, "error_detail": detail}


def evaluate(settings, arm, index):
    clock = {}
    started = time.monotonic()
    record = {"id": f"{arm}-{index}", "arm": arm, "index": index, "lineage": None,
              "original": None, "failure": None, "bug": None, "targets": {}, "seconds": clock}
    try:
        key, candidate = candidate_for(settings, arm, index, clock)
        record["lineage"] = candidate.lineage
        if arm == "seed":
            record["original"] = original_run(settings, candidate.lineage["target"], clock)
        for language in settings.targets:
            record["targets"][language] = run_target(settings, candidate, key, language)
    except StageFailure as failure:
        record["lineage"] = getattr(failure, "lineage", None)
        record["failure"] = failure.describe()
        record["bug"] = settings.bugs.failure(failure, record["lineage"])
    record["wall"] = time.monotonic() - started
    return record


def _serve(connection, function):
    while True:
        try:
            task = connection.recv()
        except (EOFError, OSError):
            return
        if task is None:
            return
        try:
            answer = (True, function(*task))
        except Exception as error:
            answer = (False, f"{type(error).__name__}: {error}\n{traceback.format_exc(limit=-8)}")
        connection.send(answer)


class Worker:
    def __init__(self, function):
        context = multiprocessing.get_context("fork")
        self.connection, child = context.Pipe()
        self.process = context.Process(target=_serve, args=(child, function), daemon=True)
        self.process.start()
        child.close()
        self.task = None
        self.deadline = None

    def assign(self, task, seconds):
        self.task = task
        self.deadline = time.monotonic() + seconds
        self.connection.send(task)

    def close(self):
        if self.task is None and self.process.is_alive():
            try:
                self.connection.send(None)
                self.process.join(2)
            except OSError:
                pass
        self.process.kill()
        self.process.join()
        self.connection.close()


def run_parallel(function, tasks, jobs, deadline):
    pending = deque(tasks)
    workers = []
    try:
        while pending or any(w.task for w in workers):
            while pending and len(workers) < min(jobs, len(pending) + len(workers)):
                workers.append(Worker(function))
            for worker in workers:
                if pending and worker.task is None:
                    worker.assign(pending.popleft(), deadline)
            busy = [w for w in workers if w.task is not None]
            limit = max(0.0, min(w.deadline for w in busy) - time.monotonic())
            ready = wait([w.connection for w in busy] + [w.process.sentinel for w in busy], limit)
            for worker in busy:
                task = worker.task
                if worker.connection in ready or worker.process.sentinel in ready:
                    try:
                        if not worker.connection.poll():
                            raise EOFError
                        good, value = worker.connection.recv()
                        worker.task = None
                    except (EOFError, OSError):
                        worker.process.join(5)
                        good, value = False, f"worker died with {worker.process.exitcode}"
                elif time.monotonic() >= worker.deadline:
                    good, value = False, f"task exceeded {deadline:g} s"
                else:
                    continue
                if worker.task is not None:
                    worker.close()
                    workers.remove(worker)
                yield task, good, value
    finally:
        for worker in workers:
            worker.close()


def median(values, default=None):
    values = list(values)
    return statistics.median(values) if values else default

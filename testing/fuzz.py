import argparse
import ctypes
import json
import os
import re
import resource
import signal
import sys
import time
from collections import Counter, namedtuple
from functools import partial
from itertools import zip_longest
from multiprocessing.connection import wait
from pathlib import Path

from mutation.engine import MutationConfig
from nodes.program import Program, Seq
from nodes.validate import validate
from testing import campaign, pipeline
from testing.campaign import (BUGS, CRASHES, DIVERGENCES, EVENTS, META, STATS, SUMMARY,
                              FuzzWorker, LostWrites, MemoryGuard, Output, State)
from testing.pipeline import BugStore, Candidate, Corpus, Entry, StageFailure, derived_rng
from testing.runners.registry import (EXTENSIONS, LANGUAGES, get_runner,
                                      runner_class)
from testing.triage import Finding, classify, confirm, replace_text, save_finding, write_json

REFERENCE_MODE = "interp"
RECHECKS = 4
HANG_RATIO = 20
ANCESTOR_CAP = 24
ANCESTOR_SECONDS = 60
ANCESTOR_CHECKS = 2
FILE_LIMIT = 256 * campaign.MEGABYTE
MINIMUM_FREE_DISK = 200 * campaign.MEGABYTE
OOM_SCORE = "100"
PR_SET_PDEATHSIG = 1
PR_SET_CHILD_SUBREAPER = 36
GUARD_SECONDS = 2.0
DRAIN_SECONDS = 30.0
BROKEN_STREAK = 200
LINE_CAP = 200
RESOURCE = re.compile(
    r"Maximum call stack|stack level too deep|Allowed memory size|heap out of memory"
    r"|failed to allocate memory|NoMemoryError|Maximum function nesting|Out of memory"
    r"|Array buffer allocation failed|Invalid array length|Invalid string length"
    r"|SystemStackError|Cannot allocate memory")
NATIVES_FLAG = "--allow-natives-syntax"
NATIVE_CALL = re.compile(r"\beval\(\"%|\b__native_")
INTROSPECTION = {
    "php": re.compile(r"\b(?:memory_get_(?:peak_)?usage|memory_reset_peak_usage|opcache[_.]\w+"
                      r"|gc_status|getrusage|debug_zval\w*)\b"),
    "js": re.compile(r"\bprocess\.memoryUsage|\bWebAssembly\b|%(?:Is|Has|Get|Have)\w+"
                     r"|\b__native_(?:Is|Has|Get|Have)\w+|%\w+Enabled"),
    "ruby": re.compile(r"\bRubyVM::(?:YJIT|RJIT|Shape)\b|\bObjectSpace\."
                       r"|\bGC\.(?:stat|count|total_time|config)")}
WORK_NAME = re.compile(r"\b(?:php|js|ruby|source)-[a-z0-9_]{8}\b")
ENGINE_NOTICE = re.compile(r"^(?:Maglev|Turbofan|Sparkplug) is not enabled\.\n", re.MULTILINE)
OBJECT_NUMBER = re.compile(r"(?<=\))#\d+(?= \()")
FAULTS = ("crash", "sanitizer")

View = namedtuple("View", "status exit_code name output stdout stderr duration")
Context = namedtuple("Context", "corpus pool output options mutation bugs")
CONTEXT = None
READY = False
ANCESTRY_COUNTS = Counter()
KNOWN_CLASSES = set()


class SeedView:
    def __init__(self, corpus, language=None, parent=None):
        self.corpus = corpus
        self.language = language
        self.parent = parent
        self.key = f"queue:{parent['id']}" if parent else None

    def languages(self):
        return self.corpus.languages()

    def sample_entry(self, rng, language=None, donor=False):
        if donor:
            return self.corpus.sample_entry(rng, language, True)
        if self.parent:
            return self.parent["origin"], Entry(self.key, self.parent["nodes"], "queue")
        return self.corpus.sample_entry(rng, language or self.language)

    def load(self, language, key):
        if key == self.key:
            return Program.loads(self.parent["text"])
        return self.corpus.load(language, key)


def control_process(option, value):
    ctypes.CDLL(None, use_errno=True).prctl(option, value, 0, 0, 0)


def lower_soft(kind, value):
    hard = resource.getrlimit(kind)[1]
    resource.setrlimit(kind, (value if hard == resource.RLIM_INFINITY else min(value, hard), hard))


def prepare_worker():
    global READY
    if READY:
        return
    READY = True
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    control_process(PR_SET_PDEATHSIG, signal.SIGKILL)
    control_process(PR_SET_CHILD_SUBREAPER, 1)
    lower_soft(resource.RLIMIT_FSIZE, FILE_LIMIT)
    if CONTEXT.options["memory_limit_mb"]:
        lower_soft(resource.RLIMIT_DATA,
                   int(CONTEXT.options["memory_limit_mb"] * campaign.MEGABYTE))
    try:
        Path("/proc/self/oom_score_adj").write_text(OOM_SCORE, encoding="ascii")
    except OSError:
        pass


def reap_strays(limit=5.0):
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        try:
            if os.waitpid(-1, os.WNOHANG)[0] == 0:
                campaign.kill_descendants(os.getpid())
                time.sleep(0.01)
        except ChildProcessError:
            return


def clean_output(text):
    text = ENGINE_NOTICE.sub("", text)
    text = pipeline.ADDRESS.sub("ADDR", pipeline.TEMPORARY.sub("SCRIPT", text))
    return WORK_NAME.sub("WORK", OBJECT_NUMBER.sub("#N", text))


def view(result, language):
    return View(result.status, result.exit_code, pipeline.error_class(result, language)[0],
                clean_output(result.stdout_tail), result.stdout_tail, result.stderr_tail,
                result.duration)


def same(left, right):
    if left.status == right.status == "timeout":
        return True
    if left.status in FAULTS and right.status in FAULTS:
        return True
    return left[:4] == right[:4]


def first_difference(left, right):
    for a, b in zip_longest(left.splitlines(), right.splitlines()):
        if a != b:
            return ("no line" if a is None else a), ("no line" if b is None else b)
    return "line endings", "line endings"


def outcome_name(seen):
    return seen.status if seen.name is None else seen.name


def describe_difference(language, left, right, root_seed, finding=None):
    if finding is not None or left.status in FAULTS or right.status in FAULTS:
        kind = "crash"
        a, b = (finding.signature if finding is not None and v.status in FAULTS
                else outcome_name(v) for v in (left, right))
    elif "timeout" in (left.status, right.status):
        kind = "timeout"
        a, b = outcome_name(left), outcome_name(right)
    elif (left.status, left.name, left.exit_code) != (right.status, right.name, right.exit_code):
        kind = "exit"
        a, b = (f"{outcome_name(v)} {v.exit_code}" for v in (left, right))
    else:
        kind = "stdout"
        lines = first_difference(left.output, right.output)
        a, b = (pipeline.generic(line) for line in lines)
        if a == b:
            b = f"{b} seed {root_seed}"
        shown = [line.strip()[:LINE_CAP] for line in lines]
        return kind, f"{language}:{kind}:{a} <> {b}", f"stdout: {shown[0]!r} against {shown[1]!r}"
    return kind, f"{language}:{kind}:{a} <> {b}", f"{kind}: {a} against {b}"


def suppressed(left, right, timeout):
    if "timeout" in (left.status, right.status):
        fast = min(left.duration, right.duration)
        return "slow_mode" if fast * HANG_RATIO > timeout else None
    if any(RESOURCE.search(text) for v in (left, right) for text in (v.stdout, v.stderr)):
        return "resource_limit"
    return None


def compare(language, reference, mode, path, timeout, first, second, root_seed, finding=None,
            rechecks=RECHECKS):
    if same(first, second):
        return None, None
    reason = None if finding is not None else suppressed(first, second, timeout)
    if reason:
        return None, reason
    base, other = get_runner(language, reference), get_runner(language, mode)
    repeats = 0
    for _ in range(rechecks):
        if not same(first, view(base.run(path, timeout), language)):
            return None, "nondeterministic"
        again = view(other.run(path, timeout), language)
        if same(first, again):
            return None, "unrepeatable"
        repeats += same(second, again)
    kind, signature, summary = describe_difference(language, first, second, root_seed, finding)
    return {"kind": kind, "signature": signature, "summary": summary,
            "reproduced": f"{repeats} of {rechecks}"}, None


def inspects_engine(language, source):
    if language == "js" and NATIVE_CALL.search(source) \
            and NATIVES_FLAG not in get_runner("js").extra_flags():
        return True
    return INTROSPECTION[language].search(source) is not None


def reference_of(modes):
    return REFERENCE_MODE if REFERENCE_MODE in modes else modes[0]


def ancestors_of(task, lineage):
    parent = task["parent"]
    fresh = [{"language": d["language"], "id": d["id"]} for d in lineage["donors"]]
    if parent:
        held = list(parent["ancestors"])
    else:
        held = [{"language": lineage["target"]["language"], "id": lineage["target"]["id"]}]
    fresh = [a for a in fresh if a not in held]
    room = max(1, ANCESTOR_CAP - len(fresh))
    return (held[:1] + held[1:][-(room - 1):] if room > 1 else held[:1]) + fresh


def ancestor_paths(language, ancestor, directory):
    corpus = CONTEXT.corpus
    try:
        program = corpus.load(ancestor["language"], ancestor["id"])
        rng = derived_rng("parent", ancestor["id"], language)
        realised = pipeline.realise(Candidate(program, {}), language, CONTEXT.pool, rng, False)
        yield pipeline.write_source(directory, language, realised.source)
    except (StageFailure, OSError):
        pass
    original = corpus.original(ancestor["language"], ancestor["id"])
    if original is not None and ancestor["language"] == language:
        yield original


def check_ancestors(language, key, ancestors, test):
    ANCESTRY_COUNTS[key] += 1
    if ANCESTRY_COUNTS[key] > ANCESTOR_CHECKS:
        return None
    deadline = time.monotonic() + ANCESTOR_SECONDS
    for ancestor in ancestors:
        if time.monotonic() > deadline:
            return None
        with pipeline.workspace() as directory:
            for path in ancestor_paths(language, ancestor, directory):
                if test(path):
                    return True
    return False


def seed_crashes(finding, language, mode, timeout, path):
    runner = get_runner(language, mode)
    found = classify(runner.run(path, timeout), language)
    if found is None or found.kind != finding.kind:
        return False
    found = confirm(found, runner, path, timeout)
    return found is not None and (found.signature == finding.signature
                                  or found.summary == finding.summary)


def seed_diverges(kind, language, reference, mode, timeout, path):
    views = [view(get_runner(language, m).run(path, timeout), language) for m in (reference, mode)]
    found, _ = compare(language, reference, mode, path, timeout, *views, "", rechecks=1)
    return found is not None and found["kind"] == kind


def event(record, language, mode, finding, directory, in_seed):
    return {"test": record["index"], "arm": record["arm"], "mix": record["mix"],
            "generation": record["generation"], "language": language, "mode": mode,
            "kind": finding.kind, "signature": finding.signature, "summary": finding.summary,
            "reproduced": finding.reproduced if finding.reproduced
            and not finding.reproduced.startswith("0 ") else None,
            "directory": directory, "in_seed": in_seed}


def store_finding(finding, result, language, mode, path, realised, lineage, group):
    output = CONTEXT.output
    with output.writing():
        directory = save_finding(finding, result, language, mode, path,
                                 realised.prepared_program.to_json(), lineage,
                                 str(output.path(group)))
        if not Path(directory, "finding.json").exists():
            raise OSError(f"{directory}/finding.json is missing after it was written")
    return directory


def crash_events(record, realised, language, outcomes, lineage, confirmed):
    events = []
    timeout = CONTEXT.options["timeout"]
    for outcome in outcomes:
        if outcome.finding is None:
            continue
        if outcome.finding.bare and RESOURCE.search(outcome.result.stderr_tail):
            record["filtered"]["resource_limit"] += 1
            continue
        finding = confirm(outcome.finding, get_runner(language, outcome.mode),
                          outcome.source_path, timeout)
        if finding is None:
            record["filtered"]["stack_exhaustion"] += 1
            continue
        confirmed[outcome.mode] = finding
        if any(e["signature"] == finding.signature for e in events):
            continue
        in_seed = check_ancestors(language, finding.signature, record["ancestors"],
                                  partial(seed_crashes, finding, language, outcome.mode, timeout))
        lineage["in_seed"] = in_seed
        directory = store_finding(finding, outcome.result, language, outcome.mode,
                                  outcome.source_path, realised, lineage, CRASHES)
        events.append(event(record, language, outcome.mode, finding, directory, in_seed))
    return events


def save_outputs(directory, path, details, runs):
    kept = next(Path(directory).glob("test.*"))
    if kept.read_bytes() != Path(path).read_bytes():
        return
    for mode, result in runs.items():
        replace_text(Path(directory) / f"stdout.{mode}.txt", result.stdout_tail)
        replace_text(Path(directory) / f"stderr.{mode}.txt", result.stderr_tail)
    write_json(Path(directory) / "divergence.json", details)


def divergence_events(record, realised, language, outcomes, lineage, confirmed):
    options = CONTEXT.options
    reference = reference_of([o.mode for o in outcomes])
    views = {o.mode: view(o.result, language) for o in outcomes}
    first = views[reference]
    others = [o for o in outcomes if o.mode != reference and not same(first, views[o.mode])]
    root = record["ancestors"][0]["id"]
    source = realised.source
    for outcome in others:
        if inspects_engine(language, source):
            record["filtered"]["engine_introspection"] += 1
            break
        faulty = [m for m in (reference, outcome.mode) if views[m].status in FAULTS]
        if faulty and not any(m in confirmed for m in faulty):
            continue
        finding = next((confirmed[m] for m in faulty if m in confirmed), None)
        found, reason = compare(language, reference, outcome.mode, outcome.source_path,
                                options["timeout"], first, views[outcome.mode], root, finding)
        if reason:
            record["filtered"][reason] += 1
        if not found:
            continue
        in_seed = check_ancestors(
            language, found["signature"], record["ancestors"],
            partial(seed_diverges, found["kind"], language, reference, outcome.mode,
                    options["timeout"]))
        finding = Finding("divergence", found["signature"], found["summary"],
                          reproduced=found["reproduced"])
        result = next(o.result for o in outcomes if o.mode == outcome.mode)
        details = {**found, "language": language, "reference": reference, "mode": outcome.mode,
                   "deviating_modes": [o.mode for o in others], "root_seed": root,
                   "in_seed": in_seed,
                   "status": {m: outcome_name(v) for m, v in views.items()}}
        lineage["in_seed"] = in_seed
        directory = store_finding(finding, result, language, outcome.mode, outcome.source_path,
                                  realised, lineage, DIVERGENCES)
        with CONTEXT.output.writing():
            save_outputs(directory, outcome.source_path, details,
                         {o.mode: o.result for o in outcomes})
        return [{**event(record, language, outcome.mode, finding, directory, in_seed),
                 "kind": found["kind"]}]
    return []


def failure_name(failure):
    return f"{failure.stage}:{failure.type}"


def save_bug(task, method, *arguments):
    if not task["artefacts"]:
        return
    with CONTEXT.output.writing():
        getattr(CONTEXT.bugs, method)(*arguments)


def test_target(task, record, candidate, key, language, lineage):
    options = CONTEXT.options
    started = time.monotonic()
    target = {"failure": None, "syntax_valid": False, "survived": False, "runs": [],
              "faulted": False, CRASHES: [], DIVERGENCES: [], "interesting": [], "seconds": 0.0}
    try:
        realised = pipeline.realise(candidate, language, CONTEXT.pool,
                                    derived_rng(key, language), False)
        with pipeline.workspace() as directory:
            outcomes = pipeline.execute(realised, language, options["modes"][language],
                                        options["timeout"], directory)
            target["runs"] = [(o.mode, o.result.status, round(o.result.duration, 3),
                               o.error_class) for o in outcomes]
            target["syntax_valid"] = outcomes[0].syntax_valid
            if not outcomes[0].syntax_valid:
                save_bug(task, "syntax", realised, language, outcomes[0], lineage)
            confirmed = {}
            try:
                target[CRASHES] = crash_events(record, realised, language, outcomes, lineage,
                                               confirmed)
                if outcomes[0].syntax_valid and len(outcomes) > 1:
                    target[DIVERGENCES] = divergence_events(record, realised, language, outcomes,
                                                            lineage, confirmed)
            except LostWrites:
                record["unsaved"] = {"language": language, "source": realised.source,
                                     "findings": [repr(f) for f in confirmed.values()]}
                raise
        if target["syntax_valid"]:
            statuses = {o.mode: o.result.status for o in outcomes}
            target["survived"] = statuses[reference_of(list(statuses))] == "ok"
            target["faulted"] = any(s in FAULTS for s in statuses.values())
            if not target["faulted"]:
                if target["survived"]:
                    target["interesting"].append("survived")
                if any(o.result.status != "timeout"
                       and o.result.duration * 1000 > options["slow_ms"]
                       and not RESOURCE.search(o.error_class or "") for o in outcomes):
                    target["interesting"].append("slow")
    except StageFailure as failure:
        target["failure"] = failure_name(failure)
        save_bug(task, "failure", failure, lineage, language)
    target["seconds"] = round(time.monotonic() - started, 3)
    return target


def worth_sending(targets):
    fresh = False
    for language, target in targets.items():
        for _, status, _, name in target["runs"]:
            if status == "error" and (language, name) not in KNOWN_CLASSES:
                KNOWN_CLASSES.add((language, name))
                fresh = True
        fresh = fresh or bool(target["interesting"] or target[DIVERGENCES])
    return fresh


def evaluate(task):
    prepare_worker()
    options = CONTEXT.options
    key = f"{options['seed']}:{task['index']}"
    parent = task["parent"]
    record = {"index": task["index"], "arm": task["arm"], "origin": None, "mix": None,
              "nodes": None, "generation": parent["generation"] + 1 if parent else 1,
              "ancestors": [], "failure": None, "targets": {}, "filtered": Counter(),
              "program": None, "fatal": None, "unsaved": None}
    try:
        source = SeedView(CONTEXT.corpus, task["seed_language"], parent)
        try:
            candidate = pipeline.generate(source, derived_rng(key), task["arm"],
                                          CONTEXT.mutation, key)
        except StageFailure as failure:
            record["failure"] = failure_name(failure)
            save_bug(task, "failure", failure, getattr(failure, "lineage", None))
            return record
        record["ancestors"] = ancestors_of(task, candidate.lineage)
        record["origin"] = candidate.program.origin
        record["nodes"] = candidate.lineage["nodes"]
        origins = candidate.lineage["origins"]
        record["mix"] = "+".join(sorted(k for k, v in origins.items() if v))
        for language in task["targets"]:
            lineage = {"test": task["index"], "campaign": CONTEXT.output.root.name,
                       "generation": record["generation"], "origin_mix": record["mix"],
                       "ancestors": record["ancestors"], **candidate.lineage}
            record["targets"][language] = test_target(task, record, candidate, key, language,
                                                      lineage)
        if record["nodes"] <= options["queue_nodes"] and worth_sending(record["targets"]):
            record["program"] = candidate.program.dumps()
    except LostWrites as lost:
        record["fatal"] = str(lost)
    finally:
        reap_strays()
    return record


class Broken(Exception):
    pass


def task_seconds(options):
    return 180 + len(options["targets"]) * (120 + ANCESTOR_SECONDS + options["timeout"] * 60)


class Campaign:
    def __init__(self, options, output, meta, state, log=None):
        self.options = options
        self.output = output
        self.meta = meta
        self.state = state
        self.log = log or sys.stderr
        self.workers = []
        self.signal = None
        self.artefacts = True
        self.disk = 0
        self.streak = 0
        self.guard = MemoryGuard(options["jobs"], options["min_free_mb"] * campaign.MEGABYTE)
        languages = options["targets"]
        arms = options["arms"]
        own = options["own_share"]
        cost = {"native": 1, "pooled": own + (1 - own) * len(languages)}
        self.arms = list(arms)
        self.weights = [arms[arm] / cost[arm] for arm in arms]
        self.deadline = task_seconds(options)

    def plan(self, index):
        options = self.options
        rng = derived_rng(options["seed"], "plan", index)
        arm = rng.choices(self.arms, self.weights)[0]
        targets = options["targets"]
        language = None
        if arm == "native" or rng.random() < options["own_share"]:
            language = rng.choice(targets)
            targets = [language]
        if arm == "native":
            arm = f"native:{language}"
        parent = None
        if rng.random() < options["queue_share"]:
            key = self.state.queue.pick(rng, arm, language)
            if key is not None:
                parent = {"id": key, "text": self.state.queue.texts[key],
                          **self.state.queue.entries[key]}
        return {"index": index, "arm": arm, "targets": targets, "seed_language": language,
                "parent": parent}

    def next_task(self):
        if self.state.pending:
            return self.state.pending.pop(0)
        task = self.plan(self.state.next_index)
        self.state.next_index += 1
        return task

    def busy(self):
        return [w for w in self.workers if w.task is not None]

    def dispatch(self):
        idle = next((w for w in self.workers if w.task is None), None)
        if idle is None:
            idle = FuzzWorker(evaluate)
            self.workers.append(idle)
        task = self.next_task()
        try:
            idle.assign(({**task, "artefacts": self.artefacts},), self.deadline)
        except OSError:
            self.state.pending.insert(0, task)
            self.retire(idle)
            print("replacing a worker that died while idle", file=self.log, flush=True)

    def retire(self, worker):
        worker.close()
        self.workers.remove(worker)
        self.sweep()

    def unfinished(self):
        return sum(len(w.task[0]["targets"]) for w in self.busy())

    def has_room(self):
        limit = self.options["max_tests"]
        return limit is None or self.state.tests() + self.unfinished() < limit

    def expired(self):
        return self.options["duration"] is not None \
            and self.state.elapsed >= self.options["duration"]

    def collect(self):
        busy = self.busy()
        handles = [w.connection for w in busy] + [w.process.sentinel for w in busy]
        ready = wait(handles, 0.5)
        now = time.monotonic()
        for worker in busy:
            if worker.connection in ready or worker.process.sentinel in ready:
                task = worker.task[0]
                try:
                    if not worker.connection.poll():
                        raise EOFError
                    good, value = worker.connection.recv()
                    worker.task = None
                except (EOFError, OSError):
                    worker.process.join(5)
                    self.lose(worker, f"worker died with {worker.process.exitcode}")
                    continue
                if good:
                    if value["fatal"]:
                        self.state.pending.append(
                            {k: v for k, v in task.items() if k != "artefacts"})
                    self.accept(value)
                else:
                    self.state.exceptions["harness:" + value.split(":")[0]] += 1
                    self.output.append(EVENTS, {"harness_exception": value})
                    print(f"harness exception: {value}", file=self.log, flush=True)
            elif now >= worker.deadline:
                self.lose(worker, f"task exceeded {self.deadline:g} s")

    def lose(self, worker, why):
        task = {k: v for k, v in worker.task[0].items() if k != "parent"}
        self.state.lost_tasks += 1
        self.retire(worker)
        self.output.append(EVENTS, {"lost_task": task, "why": why})
        print(f"restarting a worker: {why}", file=self.log, flush=True)

    def sweep(self):
        known = {w.process.pid for w in self.workers}
        for child in campaign.process_table().get(os.getpid(), []):
            if child not in known:
                campaign.kill_descendants(child)
                try:
                    os.kill(child, signal.SIGKILL)
                    os.waitpid(child, 0)
                except (ProcessLookupError, ChildProcessError):
                    continue

    def accept(self, record):
        if record["fatal"]:
            if record["unsaved"]:
                print("UNSAVED FINDING " + json.dumps(record["unsaved"]), file=self.log,
                      flush=True)
            raise LostWrites(record["fatal"])
        for group, found in self.state.absorb(record):
            known = "" if found["in_seed"] is None else \
                " (also in an unmutated seed)" if found["in_seed"] else " (not in its seeds)"
            print(f"new {group}: {found['language']}/{found['mode']} {found['summary']}{known} "
                  f"{found['directory']}", file=self.log, flush=True)
        for language, target in record["targets"].items():
            for group in (CRASHES, DIVERGENCES):
                for found in target[group]:
                    self.output.append(EVENTS, {"group": group, **found})
        failed = [record["failure"], *(t["failure"] for t in record["targets"].values())]
        self.streak = self.streak + 1 if any(failed) else 0
        if self.streak >= BROKEN_STREAK:
            raise Broken(f"{self.streak} candidates in a row failed, last: {failed}")

    def measure_disk(self):
        self.disk = self.output.usage()
        self.artefacts = self.disk < self.options["disk_limit_mb"] * campaign.MEGABYTE

    def report(self, tests_before, seconds):
        self.measure_disk()
        rate = campaign.share(self.state.tests() - tests_before, seconds, 1.0)
        row = campaign.snapshot(self.state, rate, {
            "jobs": self.guard.allowed, "free_mb": (self.guard.free or 0) // campaign.MEGABYTE,
            "memory_backoffs": self.guard.backoffs, "disk_mb": self.disk // campaign.MEGABYTE,
            "saving_artefacts": self.artefacts})
        self.state.save(self.output, self.in_flight())
        self.output.append(STATS, row)
        print(campaign.status_line(row), file=self.log, flush=True)
        free = os.statvfs(self.output.root)
        if free.f_bavail * free.f_frsize < MINIMUM_FREE_DISK:
            raise LostWrites(f"less than {MINIMUM_FREE_DISK // campaign.MEGABYTE} MB free")

    def in_flight(self):
        return [{k: v for k, v in w.task[0].items() if k != "artefacts"} for w in self.busy()]

    def note_signal(self, number, frame):
        self.signal = number

    def loop(self):
        started = time.monotonic()
        base = self.state.elapsed
        reported = started
        tests = self.state.tests()
        guarded = 0.0
        closing = None
        while True:
            now = time.monotonic()
            self.state.elapsed = base + now - started
            if self.signal is not None:
                return f"signal {signal.Signals(self.signal).name}"
            if now - guarded >= GUARD_SECONDS:
                guarded = now
                self.guard.update()
                self.output.check()
            if now - reported >= self.options["interval"]:
                self.report(tests, now - reported)
                reported, tests = now, self.state.tests()
            expired = self.expired()
            while not expired and len(self.busy()) < self.guard.allowed and self.has_room():
                self.dispatch()
            if not self.busy():
                return "duration reached" if expired else "test limit reached"
            if expired:
                closing = closing or now
                if now - closing > DRAIN_SECONDS:
                    return "duration reached"
            self.collect()

    def stop_workers(self):
        self.state.pending = self.in_flight() + self.state.pending
        for worker in self.workers:
            worker.close()
        self.workers = []
        self.sweep()

    def run(self):
        previous = {n: signal.signal(n, self.note_signal) for n in (signal.SIGINT, signal.SIGTERM)}
        control_process(PR_SET_CHILD_SUBREAPER, 1)
        tests, started = self.state.tests(), time.monotonic()
        code = 0
        self.measure_disk()
        try:
            try:
                reason = self.loop()
                if self.signal is not None:
                    code = 128 + self.signal
            except LostWrites as lost:
                reason, code = f"LOST WRITES: {lost}", 3
            except Broken as broken:
                reason, code = f"BROKEN: {broken}", 4
            self.stop_workers()
            summary = campaign.render_summary(self.state, self.meta, self.output, reason)
            try:
                self.report(tests, time.monotonic() - started)
                self.output.replace(SUMMARY, summary)
            except LostWrites as lost:
                code = 3
                print(f"seqfuzz: final report not written: {lost}\n{summary}", file=self.log)
            print(f"seqfuzz: stopped: {reason}", file=self.log, flush=True)
            return code
        finally:
            self.stop_workers()
            for number, handler in previous.items():
                signal.signal(number, handler)


def parse_arms(text):
    arms = {}
    for part in text.split(","):
        name, _, weight = part.partition("=")
        if name not in ("pooled", "native"):
            raise argparse.ArgumentTypeError(f"unknown arm {name!r}")
        arms[name] = float(weight or 1)
        if arms[name] <= 0:
            raise argparse.ArgumentTypeError(f"weight of {name} must be positive")
    return arms


def parse_targets(text):
    targets = list(dict.fromkeys(text.split(",")))
    if not set(targets) <= set(LANGUAGES):
        raise argparse.ArgumentTypeError(f"targets must be among {','.join(LANGUAGES)}")
    return targets


def parse_modes(text):
    modes = {}
    for part in text.split(","):
        language, _, names = part.partition("=")
        if language not in LANGUAGES:
            raise argparse.ArgumentTypeError(f"unknown language {language!r}")
        modes[language] = names.split("+")
        unknown = set(modes[language]) - set(runner_class(language).modes())
        if unknown:
            raise argparse.ArgumentTypeError(f"unknown {language} modes {sorted(unknown)}")
    return modes


def fraction(text):
    value = float(text)
    if not 0 <= value <= 1:
        raise argparse.ArgumentTypeError("must be between 0 and 1")
    return value


def defaults():
    return {"targets": list(LANGUAGES), "arms": {"pooled": 1.0, "native": 1.0}, "modes": {},
            "jobs": max(1, (os.cpu_count() or 2) - 1), "timeout": 5.0, "duration": None,
            "max_tests": None, "seed": 0, "queue_share": 0.5, "own_share": 0.0,
            "queue_size": 500, "queue_nodes": 800, "slow_ms": 1000.0, "interval": 30.0,
            "disk_limit_mb": 2048, "min_free_mb": 1024, "memory_limit_mb": 1536,
            "corpus": str(pipeline.IR_ROOT),
            "pool_size": 400}


def build_parser():
    parser = argparse.ArgumentParser(prog="testing.fuzz", argument_default=argparse.SUPPRESS)
    add = parser.add_argument
    add("--targets", type=parse_targets)
    add("--arms", type=parse_arms)
    add("--modes", type=parse_modes)
    add("--jobs", type=int)
    add("--timeout", type=float)
    add("--duration", type=float)
    add("--max-tests", type=int)
    add("--seed", type=int)
    add("--out")
    add("--resume", action="store_true")
    add("--queue-share", type=fraction)
    add("--own-share", type=fraction)
    add("--queue-size", type=int)
    add("--queue-nodes", type=int)
    add("--slow-ms", type=float)
    add("--interval", type=float)
    add("--disk-limit-mb", type=float)
    add("--min-free-mb", type=float)
    add("--memory-limit-mb", type=float)
    add("--corpus")
    add("--pool-size", type=int)
    add("--reproduce", metavar="FINDING_DIR")
    add("--minimise", metavar="FINDING_DIR")
    add("--mode")
    add("--repeat", type=int)
    add("--budget", type=float)
    return parser


def binaries(targets):
    found = {}
    for language in targets:
        runner = get_runner(language)
        found[language] = {"binary": runner.binary(), "flags": runner.extra_flags()}
    return found


HELLO = {"php": "<?php echo 7;\n", "js": "console.log(7);\n", "ruby": "puts 7\n"}


def self_test(language, mode):
    prepare_worker()
    with pipeline.workspace() as directory:
        path = pipeline.write_source(directory, language, HELLO[language])
        result = get_runner(language, mode).run(path, 60)
    good = result.status == "ok" and result.stdout_tail.strip() == "7"
    return None if good else f"{result.status} {result.signal or result.exit_code}: " \
        + (result.stderr_tail or result.stdout_tail)[-400:].strip()


def test_binaries(options):
    tasks = [(language, mode) for language in options["targets"]
             for mode in options["modes"][language]]
    for (language, mode), good, value in pipeline.run_parallel(self_test, tasks, 4, 120):
        if not good or value is not None:
            raise ValueError(f"{language} in mode {mode} cannot run a one-line program under the "
                             f"campaign limits: {value}; a sanitizer build needs "
                             "--memory-limit-mb 0")


def start(given):
    global CONTEXT
    resume = given.pop("resume", False)
    output = Output(given.pop("out"))
    if resume:
        meta = output.open()
        if given.get("seed", meta["options"]["seed"]) != meta["options"]["seed"]:
            raise ValueError("the seed of a campaign cannot change on --resume")
        options = {**meta["options"], **given}
    else:
        options = {**defaults(), **given}
    options["modes"] = {language: options["modes"].get(language)
                        or list(runner_class(language).modes()) for language in options["targets"]}
    options["jobs"] = max(1, options["jobs"])
    installed = binaries(options["targets"])
    if resume and installed != meta["binaries"]:
        print(f"seqfuzz: warning: binaries differ from the first session: {meta['binaries']}",
              file=sys.stderr)
    corpus = Corpus(options["corpus"])
    empty = [x for x in (options["targets"] if "native" in options["arms"] else [])
             if not corpus.entries[x]]
    if empty or not corpus.languages():
        raise ValueError(f"no seeds for {empty or 'any language'} in {options['corpus']}")
    CONTEXT = Context(corpus, corpus.pool(options["pool_size"]), output, options,
                      MutationConfig(), BugStore(output.path(BUGS), "bug"))
    test_binaries(options)
    if resume:
        meta.update(options=options, binaries=installed)
        output.replace(META, json.dumps(meta, indent=2))
        state = State.load(output, options["queue_size"])
    else:
        meta = {"options": options, "binaries": installed, "started": time.time()}
        output.create(meta)
        state = State(options["queue_size"])
    return Campaign(options, output, meta, state).run()


class Saved:
    def __init__(self, directory, mode=None, timeout=None):
        self.directory = Path(directory)
        self.record = json.loads((self.directory / "finding.json").read_text(encoding="utf-8"))
        self.language = self.record["language"]
        self.mode = mode or self.record["mode"]
        self.test = self.directory / f"test.{EXTENSIONS[self.language]}"
        self.signature = self.record["signature"]
        self.timeout = timeout or 5.0
        held = self.directory / "divergence.json"
        self.divergence = json.loads(held.read_text(encoding="utf-8")) if held.exists() else None
        if self.record["kind"] == "divergence" and self.divergence is None:
            held = self.directory.parents[1] / "divergence.json"
            self.divergence = json.loads(held.read_text(encoding="utf-8"))

    def runner(self, mode=None):
        return get_runner(self.language, mode or self.mode)

    def compare(self, path, rechecks):
        reference = self.divergence["reference"]
        results = [self.runner(m).run(path, self.timeout) for m in (reference, self.mode)]
        views = [view(result, self.language) for result in results]
        finding = None
        for mode, result in zip((reference, self.mode), results):
            raised = classify(result, self.language)
            finding = finding or raised and confirm(raised, self.runner(mode), path, self.timeout)
        found, reason = compare(self.language, reference, self.mode, path, self.timeout, *views,
                                self.divergence["root_seed"], finding, rechecks)
        return found, reason, views

    def matches(self, path, rechecks=1):
        if self.divergence:
            found = self.compare(path, rechecks)[0]
            return found is not None and found["signature"] == self.signature
        found = classify(self.runner().run(path, self.timeout), self.language)
        if found is None:
            return False
        if not found.bare:
            return found.signature == self.signature
        if not self.signature.startswith(":".join(found.signature.split(":")[:2]) + ":"):
            return False
        found = confirm(found, self.runner(), path, self.timeout)
        if found is None:
            return False
        head, shaped, _ = found.signature.partition(":shape:")
        return found.signature == self.signature \
            or bool(shaped) and head == self.signature.partition(":shape:")[0]


def reproduce(directory, mode=None, repeat=5, timeout=None):
    saved = Saved(directory, mode, timeout)
    print(f"{saved.language}/{saved.mode} {saved.signature}\n{saved.record['summary']}")
    hits = 0
    for number in range(1, repeat + 1):
        if saved.divergence:
            found, reason, views = saved.compare(saved.test, 1)
            hit = found is not None and found["signature"] == saved.signature
            text = found["summary"] if found else reason or "modes agree"
            text += f" [{outcome_name(views[0])} against {outcome_name(views[1])}]"
        else:
            result = saved.runner().run(saved.test, saved.timeout)
            found = classify(result, saved.language)
            hit = found is not None
            text = f"{result.status} {result.signal or result.exit_code} {result.duration:.2f} s"
            text += f" {found.summary}" if found else ""
        hits += hit
        print(f"run {number}: {'reproduced' if hit else 'not reproduced'}: {text}")
    if hits and not saved.divergence:
        verdict = "same signature" if saved.matches(saved.test) else "a different signature"
        print(f"confirmed with {verdict}")
    print(f"{hits} of {repeat} runs reproduced")
    return 0 if hits else 1


def item_key(item):
    return ("seq", item.head) if isinstance(item, Seq) else ("node", item)


def keys_at(program, depth):
    return [item_key(item) for place in program.sequences(library=True) if place.depth == depth
            for item in place.seq.items if not (isinstance(item, Seq) and item.is_header())]


def without(program, keys):
    smaller = program.clone()
    for place in list(smaller.sequences(library=True)):
        place.seq.items = [i for i in place.seq.items if item_key(i) not in keys
                           or isinstance(i, Seq) and i.is_header()]
    smaller.prune()
    return None if validate(smaller) else smaller


def reduce_keys(program, keys, attempt):
    size = max(1, (len(keys) + 1) // 2)
    while keys:
        position = 0
        while position < len(keys):
            smaller = attempt(program, set(keys[position:position + size]))
            if smaller is None:
                position += size
            else:
                program = smaller
                del keys[position:position + size]
        if size == 1:
            break
        size = max(1, size // 2)
    return program


def statement_count(program):
    return sum(1 for place in program.sequences(library=True) for item in place.seq.items
               if not (isinstance(item, Seq) and item.is_header()))


def minimise(directory, mode=None, budget=120.0, timeout=None):
    saved = Saved(directory, mode, timeout)
    text = (saved.directory / "program.json").read_text(encoding="utf-8")
    original = Program.from_json(json.loads(text))
    deadline = time.monotonic() + budget
    checks = 0
    with pipeline.workspace() as work:
        def holds(program):
            nonlocal checks
            checks += 1
            try:
                source = pipeline.lift_to(program, saved.language)
                path = pipeline.write_source(work, saved.language, source)
            except Exception:
                return False
            return saved.matches(path)

        def attempt(program, keys):
            if time.monotonic() > deadline:
                return None
            smaller = without(program, keys)
            return smaller if smaller is not None and holds(smaller) else None

        if not any(holds(original) for _ in range(RECHECKS + 1)):
            print("the saved program does not reproduce its signature; nothing written")
            return 1
        best = original
        while time.monotonic() < deadline:
            before = best
            depth = 0
            while keys := keys_at(best, depth):
                best = reduce_keys(best, keys, attempt)
                depth += 1
            if best is before:
                break
        kept = sum(holds(best) for _ in range(RECHECKS + 1))
        if not kept:
            print("the reduced program did not reproduce again; nothing written")
            return 1
    source = pipeline.lift_to(best, saved.language)
    replace_text(saved.directory / f"minimised.{EXTENSIONS[saved.language]}", source)
    write_json(saved.directory / "minimised.json", best.to_json())
    print(f"{saved.signature}\nstatements {statement_count(original)} -> {statement_count(best)}, "
          f"nodes {len(original.nodes)} -> {len(best.nodes)}, bytes "
          f"{len(saved.test.read_bytes())} -> {len(source.encode())}, {checks} checks, "
          f"reproduced {kept} of {RECHECKS + 1} reruns, "
          f"{'budget exhausted' if time.monotonic() > deadline else 'fixpoint reached'}\n"
          f"{saved.directory / ('minimised.' + EXTENSIONS[saved.language])}")
    return 0


def main(argv=None):
    parser = build_parser()
    given = vars(parser.parse_args(argv))
    single = {k: given.pop(k) for k in ("mode", "repeat", "budget") if k in given}
    actions = [name for name in ("reproduce", "minimise") if name in given]
    try:
        if actions:
            allowed = {"reproduce": ("mode", "repeat"), "minimise": ("mode", "budget")}
            chosen = {k: v for k, v in single.items() if k in allowed[actions[0]]}
            function = {"reproduce": reproduce, "minimise": minimise}[actions[0]]
            return function(given[actions[0]], timeout=given.get("timeout"), **chosen)
        if single:
            parser.error("--mode, --repeat and --budget need --reproduce or --minimise")
        if "out" not in given:
            parser.error("--out is required")
        return start(given)
    except (LostWrites, OSError, ValueError) as problem:
        print(f"seqfuzz: {problem}", file=sys.stderr)
        return 3 if isinstance(problem, LostWrites) else 2


if __name__ == "__main__":
    sys.exit(main())

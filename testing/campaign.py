import json
import os
import signal
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from testing.pipeline import LANGUAGES, Worker, derived_rng
from testing.triage import replace_text

STATE = "state.json"
META = "campaign.json"
STATS = "stats.jsonl"
EVENTS = "events.jsonl"
SUMMARY = "summary.md"
QUEUE = "queue"
CRASHES = "crashes"
DIVERGENCES = "divergences"
BUGS = "bugs"
STATE_VERSION = 1
SCORES = {"divergence": 8.0, "new_error_class": 4.0, "slow": 2.0, "survived": 1.0}
SURVIVOR_ADMISSION = 0.25
STATUSES = ("ok", "error", "timeout", "crash", "sanitizer")
COUNTERS = ("tests", "syntax_valid", "survivors", "findings", "divergences", "failures",
            "executions")
MEMORY_RECOVERY = 1.5
MEGABYTE = 1 << 20


class LostWrites(Exception):
    pass


class Output:
    def __init__(self, root):
        self.root = Path(root).absolute()
        self.token = None

    def path(self, *names):
        return self.root.joinpath(*names)

    def create(self, meta):
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            if any(self.root.iterdir()):
                raise FileExistsError(f"{self.root} is not empty; use --resume or another --out")
            meta["token"] = uuid.uuid4().hex
            for name in (QUEUE, CRASHES, DIVERGENCES, BUGS):
                self.path(name).mkdir()
            replace_text(self.path(META), json.dumps(meta, indent=2))
        except FileExistsError:
            raise
        except OSError as error:
            raise LostWrites(f"cannot create the campaign directory: {error}") from error
        self.token = meta["token"]

    def open(self):
        try:
            meta = json.loads(self.path(META).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise LostWrites(f"cannot read {self.path(META)}: {error}") from error
        self.token = meta["token"]
        return meta

    def check(self):
        try:
            held = json.loads(self.path(META).read_text(encoding="utf-8")).get("token")
        except (OSError, ValueError) as error:
            raise LostWrites(f"campaign directory {self.root} is gone: {error}") from error
        if held != self.token:
            raise LostWrites(f"campaign directory {self.root} was replaced during the run")

    @contextmanager
    def writing(self):
        self.check()
        try:
            yield
        except OSError as error:
            raise LostWrites(f"write to {self.root} failed: {error}") from error
        self.check()

    def replace(self, name, text):
        with self.writing():
            replace_text(self.path(name), text)

    def append(self, name, row):
        with self.writing(), open(self.path(name), "a", encoding="utf-8",
                                  errors="replace") as handle:
            handle.write(json.dumps(row) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def usage(self):
        total = 0
        for parent, _, names in os.walk(self.root):
            for name in names:
                try:
                    total += os.lstat(os.path.join(parent, name)).st_size
                except OSError:
                    continue
        return total


class Queue:
    def __init__(self, limit):
        self.limit = limit
        self.entries = {}
        self.texts = {}
        self.serial = 0

    def __len__(self):
        return len(self.entries)

    def add(self, entry, text):
        if self.limit <= 0:
            return None
        if len(self.entries) >= self.limit:
            weakest = min(self.entries, key=lambda k: (self.weight(k), int(k)))
            if entry["score"] < self.weight(weakest):
                return None
            self.drop(weakest)
        self.serial += 1
        key = str(self.serial)
        self.entries[key] = {**entry, "uses": 0}
        self.texts[key] = text
        return key

    def weight(self, key):
        entry = self.entries[key]
        return entry["score"] / (1 + entry["uses"])

    def drop(self, key):
        del self.entries[key]
        del self.texts[key]

    def pick(self, rng, arm, origin=None):
        keys = [k for k, e in self.entries.items()
                if e["arm"] == arm and (origin is None or e["origin"] == origin)]
        if not keys:
            return None
        key = rng.choices(keys, [self.weight(k) for k in keys])[0]
        self.entries[key]["uses"] += 1
        return key

    def save(self, output):
        directory = output.path(QUEUE)
        with output.writing():
            present = {p.stem for p in directory.glob("*.json")}
            for key in self.entries.keys() - present:
                replace_text(directory / f"{key}.json", self.texts[key])
        return present - self.entries.keys()

    def discard(self, output, keys):
        for key in keys:
            output.path(QUEUE, f"{key}.json").unlink(missing_ok=True)

    def to_json(self):
        return {"serial": self.serial, "entries": self.entries}

    def load(self, output, data):
        self.serial = data["serial"]
        for key, entry in data["entries"].items():
            try:
                self.texts[key] = output.path(QUEUE, f"{key}.json").read_text(encoding="utf-8")
            except OSError:
                continue
            self.entries[key] = entry


def new_cell():
    return {**{name: 0 for name in COUNTERS}, "from_queue": 0, "seconds": 0.0, "status": {}}


def merge_cells(cells):
    merged = new_cell()
    for cell in cells:
        for name in (*COUNTERS, "from_queue", "seconds"):
            merged[name] += cell[name]
        for mode, counts in cell["status"].items():
            held = merged["status"].setdefault(mode, {})
            for status, count in counts.items():
                held[status] = held.get(status, 0) + count
    return merged


def arm_family(arm):
    return arm.partition(":")[0]


class State:
    def __init__(self, queue_limit):
        self.next_index = 0
        self.pending = []
        self.elapsed = 0.0
        self.cells = {}
        self.classes = {language: {} for language in LANGUAGES}
        self.signatures = {CRASHES: {}, DIVERGENCES: {}}
        self.exceptions = Counter()
        self.filtered = Counter()
        self.lost_tasks = 0
        self.candidates = 0
        self.deepest = 0
        self.queue = Queue(queue_limit)

    def to_json(self, in_flight=()):
        return {"version": STATE_VERSION, "next_index": self.next_index,
                "pending": [*in_flight, *self.pending], "elapsed": self.elapsed,
                "cells": self.cells, "classes": self.classes, "signatures": self.signatures,
                "exceptions": self.exceptions, "filtered": self.filtered,
                "lost_tasks": self.lost_tasks, "candidates": self.candidates,
                "deepest": self.deepest, "queue": self.queue.to_json()}

    def save(self, output, in_flight=()):
        stale = self.queue.save(output)
        output.replace(STATE, json.dumps(self.to_json(in_flight)))
        self.queue.discard(output, stale)

    @classmethod
    def load(cls, output, queue_limit):
        state = cls(queue_limit)
        path = output.path(STATE)
        if not path.exists():
            return state
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["version"] != STATE_VERSION:
            raise ValueError(f"unsupported campaign state version {data['version']}")
        for name in ("next_index", "pending", "elapsed", "cells", "classes", "signatures",
                     "lost_tasks", "candidates", "deepest"):
            setattr(state, name, data[name])
        state.exceptions = Counter(data["exceptions"])
        state.filtered = Counter(data["filtered"])
        state.queue.load(output, data["queue"])
        return state

    def cell(self, arm, language, mix):
        return self.cells.setdefault(f"{arm}|{language}|{mix}", new_cell())

    def select(self, arm=None, language=None, mix=None):
        chosen = []
        for key, cell in self.cells.items():
            its_arm, its_language, its_mix = key.split("|")
            if arm in (None, arm_family(its_arm)) and language in (None, its_language) \
                    and (mix is None or its_mix.count("+") + 1 == mix):
                chosen.append(cell)
        return merge_cells(chosen)

    def tests(self):
        return sum(cell["tests"] for cell in self.cells.values())

    def note_signature(self, group, event):
        known = self.signatures[group].get(event["signature"])
        if known is None:
            known = self.signatures[group][event["signature"]] = {
                "language": event["language"], "kind": event["kind"],
                "summary": event["summary"], "directory": event["directory"], "count": 0,
                "arms": {}, "mixes": {}, "first_test": self.tests(),
                "first_elapsed": round(self.elapsed, 1), "reproduced": 0, "in_seed": None,
                "modes": {}}
        known["count"] += 1
        known["reproduced"] += 1 if event["reproduced"] else 0
        for name, key in (("arms", arm_family(event["arm"])), ("mixes", event["mix"]),
                          ("modes", event["mode"])):
            known[name][key] = known[name].get(key, 0) + 1
        if event["in_seed"] is not None:
            known["in_seed"] = bool(known["in_seed"] or event["in_seed"])
        return known["count"] == 1

    def unique(self, group, arm=None, language=None):
        return [s for s, k in self.signatures[group].items()
                if language in (None, k["language"]) and (arm is None or arm in k["arms"])]

    def absorb(self, record):
        fresh = []
        self.candidates += 1
        self.deepest = max(self.deepest, record["generation"])
        for name, count in record["filtered"].items():
            self.filtered[name] += count
        if record["failure"]:
            self.exceptions[record["failure"]] += 1
        for language, target in record["targets"].items():
            cell = self.cell(record["arm"], language, record["mix"])
            cell["tests"] += 1
            cell["from_queue"] += 1 if record["generation"] > 1 else 0
            cell["seconds"] += target["seconds"]
            if target["failure"]:
                self.exceptions[target["failure"]] += 1
                cell["failures"] += 1
                continue
            cell["syntax_valid"] += target["syntax_valid"]
            cell["survivors"] += target["survived"]
            cell["executions"] += len(target["runs"])
            if target["syntax_valid"]:
                for mode, status, _, _ in target["runs"]:
                    counts = cell["status"].setdefault(mode, {})
                    counts[status] = counts.get(status, 0) + 1
            diverged = False
            for group in (CRASHES, DIVERGENCES):
                for event in target[group]:
                    cell["findings" if group == CRASHES else group] += 1
                    if self.note_signature(group, event):
                        fresh.append((group, event))
                        diverged = diverged or group == DIVERGENCES
            self.consider(record, language, target, diverged)
        return fresh

    def consider(self, record, language, target, diverged):
        if target["faulted"]:
            return
        reasons = target["interesting"] + (["divergence"] if diverged else [])
        for _, status, _, name in target["runs"]:
            if status == "error" and name and target["syntax_valid"]:
                seen = self.classes[language]
                if name not in seen:
                    reasons.append("new_error_class")
                seen[name] = seen.get(name, 0) + 1
        if not reasons or record["program"] is None:
            return
        if set(reasons) == {"survived"} and derived_rng(
                "admit", record["index"], language).random() >= SURVIVOR_ADMISSION:
            return
        self.queue.add({"arm": record["arm"], "language": language,
                        "origin": record["origin"], "nodes": record["nodes"],
                        "score": max(SCORES[r] for r in reasons),
                        "reasons": sorted(set(reasons)), "generation": record["generation"],
                        "ancestors": record["ancestors"]}, record["program"])


def process_table():
    children = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            try:
                with open(f"/proc/{name}/stat", encoding="utf-8", errors="replace") as handle:
                    fields = handle.read().rpartition(")")[2].split()
            except OSError:
                continue
            children.setdefault(int(fields[1]), []).append(int(name))
    return children


def descendants(pid):
    children = process_table()
    found = []
    stack = [pid]
    while stack:
        for child in children.get(stack.pop(), ()):
            found.append(child)
            stack.append(child)
    return found


def kill_descendants(pid):
    found = descendants(pid)
    for child in found:
        try:
            os.kill(child, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            continue
    return found


class FuzzWorker(Worker):
    def close(self):
        if self.task is not None and self.process.is_alive():
            os.kill(self.process.pid, signal.SIGSTOP)
            kill_descendants(self.process.pid)
        super().close()


def available_memory():
    with open("/proc/meminfo", encoding="ascii") as handle:
        rows = dict(line.split(":", 1) for line in handle)
    found = int(rows["MemAvailable"].split()[0]) * 1024
    try:
        limit = Path("/sys/fs/cgroup/memory.max").read_text(encoding="ascii").strip()
        if limit != "max":
            used = int(Path("/sys/fs/cgroup/memory.current").read_text(encoding="ascii"))
            found = min(found, int(limit) - used)
    except (OSError, ValueError):
        pass
    return found


class MemoryGuard:
    def __init__(self, jobs, floor, probe=available_memory):
        self.jobs = jobs
        self.floor = floor
        self.allowed = jobs
        self.probe = probe
        self.free = None
        self.backoffs = 0

    def update(self):
        self.free = self.probe()
        if self.free < self.floor:
            if self.allowed > 1:
                self.allowed = max(1, self.allowed // 2)
                self.backoffs += 1
        elif self.free > self.floor * MEMORY_RECOVERY and self.allowed < self.jobs:
            self.allowed += 1
        return self.allowed


def share(part, whole, scale=100.0):
    return round(scale * part / whole, 2) if whole else None


def status_shares(counts):
    whole = sum(counts.values())
    return {status: share(counts.get(status, 0), whole) for status in STATUSES}


def snapshot(state, now_rate, extra):
    languages = {}
    for language in LANGUAGES:
        cell = state.select(language=language)
        if cell["tests"]:
            languages[language] = {
                "tests": cell["tests"],
                "syntax_valid": share(cell["syntax_valid"], cell["tests"] - cell["failures"]),
                "survivors": share(cell["survivors"], cell["tests"]),
                "status": {mode: status_shares(c) for mode, c in cell["status"].items()}}
    total = state.select()
    kinds = Counter()
    for known in state.signatures[CRASHES].values():
        kinds[known["kind"]] += known["count"]
    return {"time": round(time.time(), 1), "elapsed": round(state.elapsed, 1),
            "tests": total["tests"], "executions": total["executions"],
            "tests_per_second": now_rate, "languages": languages,
            "findings": dict(kinds), "unique_signatures": len(state.signatures[CRASHES]),
            "divergences": total["divergences"],
            "unique_divergences": len(state.signatures[DIVERGENCES]),
            "filtered": dict(state.filtered), "queue": len(state.queue),
            "deepest_generation": state.deepest,
            "error_classes": {k: len(v) for k, v in state.classes.items()},
            "stage_exceptions": dict(state.exceptions), "lost_tasks": state.lost_tasks,
            **extra}


def status_line(row):
    valid = " ".join(f"{name}:{cell['syntax_valid']}/{cell['survivors']}"
                     for name, cell in row["languages"].items())
    return (f"[{row['elapsed']:.0f}s] tests {row['tests']} ({row['tests_per_second']}/s) "
            f"valid%/ok% {valid} | findings {sum(row['findings'].values())} "
            f"({row['unique_signatures']} unique) divergences {row['divergences']} "
            f"({row['unique_divergences']} unique) | queue {row['queue']} "
            f"gen {row['deepest_generation']} | exceptions "
            f"{sum(row['stage_exceptions'].values())} lost {row['lost_tasks']} | "
            f"jobs {row['jobs']} free {row['free_mb']} MB disk {row['disk_mb']} MB")


def table(headers, rows):
    def show(value):
        text = "-" if value is None else str(value)
        return " ".join(text.replace("|", "\\|").replace("<", "&lt;").split())

    lines = ["| " + " | ".join(headers) + " |", "|" + " --- |" * len(headers)]
    return "\n".join(lines + ["| " + " | ".join(show(v) for v in row) + " |" for row in rows])


def ablation_row(state, language, arm):
    cell = state.select(arm, language)
    tests = cell["tests"]
    findings, divergences = (state.unique(group, arm, language) for group in (CRASHES, DIVERGENCES))
    return [language, arm, tests, cell["findings"], share(cell["findings"], tests, 1000.0),
            len(findings), share(len(findings), tests, 1000.0), cell["divergences"],
            share(cell["divergences"], tests, 1000.0), len(divergences),
            share(len(divergences), tests, 1000.0), share(cell["survivors"], tests, 1000.0),
            share(cell["from_queue"], tests)]


def exclusive(state, group, arm, other):
    return [s for s, k in state.signatures[group].items() if arm in k["arms"]
            and other not in k["arms"]]


def seed_word(value):
    return {None: "not checked", True: "yes", False: "no"}[value]


def signature_rows(state, group, root):
    rows = []
    ordered = sorted(state.signatures[group].items(), key=lambda pair: -pair[1]["count"])
    for signature, known in ordered:
        directory = known["directory"]
        try:
            directory = str(Path(directory).relative_to(root))
        except ValueError:
            pass
        rows.append([known["language"], known["kind"], signature, known["summary"],
                     known["count"], known["reproduced"], seed_word(known["in_seed"]),
                     " ".join(f"{k}:{v}" for k, v in sorted(known["modes"].items())),
                     " ".join(f"{k}:{v}" for k, v in sorted(known["arms"].items())),
                     " ".join(f"{k}:{v}" for k, v in sorted(known["mixes"].items())),
                     known["first_test"], directory])
    return rows


def render_summary(state, meta, output, reason):
    total = state.select()
    languages = [x for x in LANGUAGES if state.select(language=x)["tests"]]
    arms = sorted({arm_family(key.split("|")[0]) for key in state.cells}, reverse=True)
    status = []
    for language in languages:
        cell = state.select(language=language)
        for mode, counts in cell["status"].items():
            shares = status_shares(counts)
            status.append([language, mode, sum(counts.values()), *(shares[s] for s in STATUSES)])
    parts = [
        f"# Campaign {output.root.name}", "",
        f"Stopped: {reason}. {total['tests']} tests from {state.candidates} candidates, "
        f"{total['executions']} executions in {state.elapsed:.0f} s "
        f"({share(total['tests'], state.elapsed, 1.0)} tests/s). A test is one program lifted to "
        f"one language and run in every mode of that language.", "",
        "Options: `" + json.dumps(meta["options"]) + "`", "",
        "Binaries: `" + json.dumps(meta["binaries"]) + "`", "",
        "## Pooled against native", "",
        table(["target", "arm", "tests", "findings", "/1000", "unique signatures", "/1000",
               "divergences", "/1000", "unique divergences", "/1000", "survivors /1000",
               "% from queue"],
              [ablation_row(state, language, arm) for language in languages for arm in arms]),
        "", "Unique signatures per 1,000 tests fall as a campaign gets longer, so compare arms "
        "only at similar test counts.", ""]
    if {"pooled", "native"} <= set(arms):
        for group in (CRASHES, DIVERGENCES):
            for arm, other in (("pooled", "native"), ("native", "pooled")):
                found = exclusive(state, group, arm, other)
                clean = sum(1 for s in found if state.signatures[group][s]["in_seed"] is False)
                parts.append(f"- {group} found only by {arm}: {len(found)}, of which "
                             f"{clean} do not occur in the unmutated ancestor seeds")
        parts.append("")
    parts += [
        "## Pooled arm by number of origin languages", "",
        table(["target", "origins", "tests", "survivors /1000", "findings", "divergences"],
              [[language, mix, cell["tests"], share(cell["survivors"], cell["tests"], 1000.0),
                cell["findings"], cell["divergences"]]
               for language in languages for mix in (1, 2, 3)
               if (cell := state.select("pooled", language, mix))["tests"]]), "",
        "## Run status by mode (% of syntax-valid tests)", "",
        table(["target", "mode", "runs", *STATUSES], status), "",
        "Syntax-valid: " + ", ".join(
            f"{x} {share(c['syntax_valid'], c['tests'] - c['failures'])}%" for x in languages
            for c in [state.select(language=x)]) + ".", ""]
    headers = ["target", "kind", "signature", "summary", "count", "reproduced", "in seed",
               "modes", "arms", "origins", "first at test", "directory"]
    for title, group in (("Findings", CRASHES), ("Divergences", DIVERGENCES)):
        rows = signature_rows(state, group, output.root)
        parts += [f"## {title}", "", table(headers, rows) if rows else "None.", ""]
    parts += [
        "Suppressed: " + (", ".join(f"{k} {v}" for k, v in sorted(state.filtered.items()))
                          or "nothing") + ".", "",
        "## Harness", "",
        "Stage exceptions: " + (", ".join(f"{k} {v}" for k, v in state.exceptions.most_common())
                                or "0") + ".", "",
        f"Tasks lost to a dead or hung worker: {state.lost_tasks}. Queue: {len(state.queue)} "
        f"programs, deepest generation {state.deepest}. Runtime error classes seen: "
        + ", ".join(f"{k} {len(v)}" for k, v in state.classes.items() if k in languages) + ".", ""]
    return "\n".join(parts)

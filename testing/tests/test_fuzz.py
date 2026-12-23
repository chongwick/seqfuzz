import json
import os
import random
import shutil
import signal
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import pytest

from nodes.program import Program
from testing import campaign, fuzz, pipeline
from testing.tests.test_pipeline import build_tree

ROOT = Path(__file__).resolve().parents[2]
MARKER = '"boom"'
SHELL = "#!/bin/sh"
FIND_SOURCE = f"""
for last in "$@"; do :; done
marked=no
case "$*" in
    *--check*) ;;
    *) if [ -f "$last" ] && grep -q '{MARKER}' "$last"; then marked=yes; fi ;;
esac
"""
CRASHING = SHELL + FIND_SOURCE + """
if [ $marked = yes ]; then kill -SEGV $$; fi
exec node "$@"
"""
MISCOMPILING = SHELL + FIND_SOURCE + """
case "$*" in *--always-turbofan*) ;; *) marked=no ;; esac
if [ $marked = yes ]; then node "$@"; code=$?; echo miscompiled 41; exit $code; fi
exec node "$@"
"""
NONDETERMINISTIC = SHELL + FIND_SOURCE + """
if [ $marked = yes ]; then node "$@"; code=$?; date +%N; exit $code; fi
exec node "$@"
"""


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    root = tmp_path_factory.mktemp("corpus")
    build_tree(root)
    return root


@pytest.fixture
def out(tmp_path):
    return tmp_path / "run"


def arguments(tree, out, *extra):
    return ["--corpus", str(tree / "ir"), "--pool-size", "5", "--out", str(out), "--jobs", "6",
            "--timeout", "5", "--interval", "2", "--min-free-mb", "1", *extra]


def state_of(out):
    return json.loads((out / "state.json").read_text())


def count_tests(state):
    return sum(cell["tests"] for cell in state["cells"].values())


def install(monkeypatch, tmp_path, script):
    path = tmp_path / "interpreter"
    path.write_text(script)
    path.chmod(0o755)
    monkeypatch.setenv("SEQFUZZ_JS", str(path))


def only_directory(out, group):
    found = [p for p in (out / group / "js").iterdir() if p.is_dir()]
    assert len(found) == 1
    return found[0]


def test_campaign_completes_and_resumes(tree, out, capsys):
    assert fuzz.main(arguments(tree, out, "--max-tests", "150")) == 0
    state = state_of(out)
    total = count_tests(state)
    assert 148 <= total <= 150
    assert state["pending"] == [] and state["exceptions"] == {} and state["lost_tasks"] == 0
    assert {key.split("|")[0].split(":")[0] for key in state["cells"]} == {"pooled", "native"}
    for key in state["cells"]:
        arm, language, mix = key.split("|")
        assert arm == "pooled" or arm == f"native:{language}" and mix == language
    rows = [json.loads(line) for line in (out / "stats.jsonl").read_text().splitlines()]
    assert rows[-1]["tests"] == total and set(rows[-1]["languages"]) == {"php", "js", "ruby"}
    assert rows[-1]["queue"] == len(list((out / "queue").glob("*.json"))) > 0
    summary = (out / "summary.md").read_text()
    for heading in ("## Pooled against native", "## Findings", "## Divergences", "## Harness"):
        assert heading in summary
    assert "valid%/ok%" in capsys.readouterr().err
    assert fuzz.main(arguments(tree, out)) == 2
    assert fuzz.main(["--out", str(out), "--resume", "--seed", "9"]) == 2
    assert fuzz.main(["--out", str(out), "--resume", "--max-tests", "200"]) == 0
    resumed = state_of(out)
    assert 198 <= count_tests(resumed) <= 200
    assert resumed["next_index"] > state["next_index"]
    assert resumed["candidates"] == resumed["next_index"]
    assert resumed["elapsed"] > state["elapsed"] and resumed["deepest"] > 1
    assert resumed["queue"]["serial"] >= state["queue"]["serial"]


def test_planted_crash_is_saved_reproduced_and_minimised(tree, out, tmp_path, monkeypatch,
                                                         capsys):
    install(monkeypatch, tmp_path, CRASHING)
    assert fuzz.main(arguments(tree, out, "--targets", "js", "--max-tests", "70", "--modes",
                               "js=default+interp", "--arms", "pooled=2,native")) == 0
    state = state_of(out)
    crashes = state["signatures"]["crashes"]
    events = sum(cell["findings"] for cell in state["cells"].values())
    assert events > len(crashes) >= 1
    assert all(k["kind"] == "crash" and "SIGSEGV" in s for s, k in crashes.items())
    assert any(k["in_seed"] for k in crashes.values())
    known = max(crashes.values(), key=lambda k: k["count"])
    directory = Path(known["directory"])
    lineage = json.loads((directory / "lineage.json").read_text())
    assert lineage["arm"] and lineage["origin_mix"] and lineage["generation"] >= 1
    capsys.readouterr()
    assert fuzz.main(["--reproduce", str(directory), "--repeat", "2"]) == 0
    assert "2 of 2 runs reproduced" in capsys.readouterr().out
    before = Program.load(directory / "program.json")
    assert fuzz.main(["--minimise", str(directory), "--budget", "90"]) == 0
    after = Program.load(directory / "minimised.json")
    assert MARKER in (directory / "minimised.js").read_text()
    assert fuzz.statement_count(after) <= min(3, fuzz.statement_count(before))
    monkeypatch.delenv("SEQFUZZ_JS")
    assert fuzz.main(["--reproduce", str(directory), "--repeat", "1"]) == 1
    assert fuzz.main(["--minimise", str(directory)]) == 1


def test_mode_divergence_is_saved_reproduced_and_minimised(tree, out, tmp_path, monkeypatch,
                                                           capsys):
    install(monkeypatch, tmp_path, MISCOMPILING)
    assert fuzz.main(arguments(tree, out, "--targets", "js", "--max-tests", "60")) == 0
    state = state_of(out)
    found = state["signatures"]["divergences"]
    assert state["signatures"]["crashes"] == {}
    assert found and all("miscompiled N" in s and set(k["modes"]) == {"jit"}
                         for s, k in found.items())
    directory = Path(next(iter(found.values()))["directory"])
    details = json.loads((directory / "divergence.json").read_text())
    assert details["reference"] == "interp" and details["kind"] == "stdout"
    assert "miscompiled 41" in (directory / "stdout.jit.txt").read_text()
    assert "miscompiled" not in (directory / "stdout.interp.txt").read_text()
    assert fuzz.main(["--reproduce", str(directory), "--repeat", "2"]) == 0
    nested = next((directory / "reproducers").iterdir())
    assert fuzz.main(["--reproduce", str(nested), "--repeat", "1"]) == 0
    assert fuzz.main(["--minimise", str(directory), "--budget", "90"]) == 0
    assert MARKER in (directory / "minimised.js").read_text()


def test_nondeterminism_is_not_a_divergence(tree, out, tmp_path, monkeypatch):
    install(monkeypatch, tmp_path, NONDETERMINISTIC)
    assert fuzz.main(arguments(tree, out, "--targets", "js", "--max-tests", "60")) == 0
    state = state_of(out)
    assert state["filtered"]["nondeterministic"] > 0
    assert state["signatures"]["divergences"] == {}


@pytest.mark.parametrize("limit, saved", (("100", True), ("0", False)))
def test_stage_exceptions_are_counted_and_the_disk_guard_holds(tree, out, monkeypatch, limit,
                                                               saved):
    real = pipeline.prepare

    def explode(program, target, *rest):
        if target == "ruby":
            raise RuntimeError("injected")
        return real(program, target, *rest)

    monkeypatch.setattr(pipeline, "prepare", explode)
    assert fuzz.main(arguments(tree, out, "--max-tests", "40", "--disk-limit-mb", limit)) == 0
    state = state_of(out)
    failures = state["exceptions"]["prepare:RuntimeError"]
    assert failures == sum(c["failures"] for c in state["cells"].values()) > 0
    assert sum(c["tests"] - c["failures"] for c in state["cells"].values()) > 0
    held = [p for p in (out / "bugs").rglob("*.json")]
    assert len(held) == (min(failures, pipeline.BUG_CAP) if saved else 0)


def test_a_broken_environment_stops_the_campaign(tree, out, monkeypatch):
    def explode(*args):
        raise OSError("no processes left")

    monkeypatch.setattr(pipeline, "execute", explode)
    monkeypatch.setattr(fuzz, "BROKEN_STREAK", 10)
    monkeypatch.setattr(fuzz, "failure_name", lambda failure: "run:OSError")
    monkeypatch.setattr(pipeline, "lift_to", explode)
    assert fuzz.main(arguments(tree, out)) == 4
    assert "BROKEN" in (out / "summary.md").read_text()


def test_hung_and_dead_workers_are_replaced(tree, out, monkeypatch):
    real = fuzz.evaluate

    def unreliable(task):
        if task["index"] == 3:
            subprocess.run(["sleep", "300"])
        if task["index"] == 5:
            os._exit(7)
        if task["index"] == 7:
            raise KeyError("harness bug")
        return real(task)

    monkeypatch.setattr(fuzz, "evaluate", unreliable)
    monkeypatch.setattr(fuzz, "task_seconds", lambda options: 20)
    assert fuzz.main(arguments(tree, out, "--targets", "js", "--max-tests", "40")) == 0
    state = state_of(out)
    assert state["lost_tasks"] == 2 and state["exceptions"]["harness:KeyError"] == 1
    assert count_tests(state) == 40
    events = (out / "events.jsonl").read_text()
    assert "worker died with 7" in events and "task exceeded" in events


def test_lost_writes_stop_the_campaign_loudly(tree, out, tmp_path, monkeypatch, capsys):
    install(monkeypatch, tmp_path, CRASHING)

    def refuse(*args):
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr(fuzz, "save_finding", refuse)
    assert fuzz.main(arguments(tree, out, "--targets", "js")) == 3
    text = capsys.readouterr().err
    assert "UNSAVED FINDING" in text and "LOST WRITES" in text and "boom" in text
    assert state_of(out)["pending"]


def test_a_vanished_directory_is_detected(tmp_path):
    output = campaign.Output(tmp_path / "gone")
    output.create({"options": {}})
    output.append("stats.jsonl", {})
    shutil.rmtree(tmp_path / "gone")
    for action in (output.check, lambda: output.append("stats.jsonl", {}),
                   lambda: output.replace("state.json", "")):
        with pytest.raises(campaign.LostWrites):
            action()
    assert not (tmp_path / "gone").exists()


def test_sigterm_stops_cleanly_and_the_campaign_resumes(tree, out):
    command = [sys.executable, "-m", "testing.fuzz", *arguments(tree, out, "--interval", "0.5")]
    child = subprocess.Popen(command, cwd=ROOT, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 90
    while not (out / "stats.jsonl").exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    family = campaign.descendants(child.pid)
    child.send_signal(signal.SIGTERM)
    _, errors = child.communicate(timeout=60)
    assert child.returncode == 143, errors
    assert "Stopped: signal SIGTERM" in (out / "summary.md").read_text()
    assert family
    for pid in family:
        stat = Path(f"/proc/{pid}/stat")
        assert not stat.exists() or stat.read_text().rpartition(")")[2].split()[0] == "Z"
    state = state_of(out)
    assert state["pending"] and state["next_index"] == state["candidates"] + len(state["pending"])
    goal = count_tests(state) + 40
    assert fuzz.main(["--out", str(out), "--resume", "--max-tests", str(goal)]) == 0
    after = state_of(out)
    assert after["pending"] == [] and after["candidates"] == after["next_index"]


@pytest.mark.parametrize("language, source, flags, expected", (
    ("php", "$v1 = memory_get_usage();", "", True), ("php", "$v1 = 1;", "", False),
    ("php", "ini_set('opcache.jit', 1);", "", True),
    ("php", "debug_zval_refcount($v1);", "", True),
    ("ruby", "GC.stat", "", True), ("ruby", "GC.start", "", False),
    ("js", "eval(\"%StringMaxLength()\")", "", True),
    ("js", "eval(\"%StringMaxLength()\")", "--allow-natives-syntax", False),
    ("js", "eval(\"%GetOptimizationStatus(f)\")", "--allow-natives-syntax", True)))
def test_programs_that_inspect_the_engine(monkeypatch, language, source, flags, expected):
    monkeypatch.setenv("SEQFUZZ_JS_FLAGS", flags)
    assert fuzz.inspects_engine(language, source) is expected


def test_queue_is_bounded_and_prefers_scores():
    queue = campaign.Queue(3)
    entry = {"arm": "pooled", "origin": "php", "score": 1.0}
    keys = [queue.add(entry, str(n)) for n in range(3)]
    best = queue.add({**entry, "score": 8.0}, "best")
    assert len(queue) == 3 and keys[0] not in queue.entries
    picks = Counter(queue.pick(random.Random(n), "pooled") for n in range(40))
    assert picks[best] > max(picks[k] for k in keys[1:])
    assert queue.pick(random.Random(0), "native:php") is None
    assert queue.pick(random.Random(0), "pooled", "ruby") is None
    assert campaign.Queue(0).add(entry, "x") is None


def test_memory_guard_backs_off_and_recovers():
    free = [50, 50, 50, 120, 200, 200]
    guard = campaign.MemoryGuard(8, 100, lambda: free.pop(0))
    assert [guard.update() for _ in range(6)] == [4, 2, 1, 1, 2, 3]


def test_plans_are_deterministic_and_balanced(tree, tmp_path):
    options = {**fuzz.defaults(), "own_share": 0.5, "queue_share": 0.0}
    built = fuzz.Campaign(options, None, {}, campaign.State(5))
    plans = [built.plan(n) for n in range(3000)]
    assert plans[:50] == [built.plan(n) for n in range(50)]
    tests = Counter()
    for plan in plans:
        tests[plan["arm"].partition(":")[0]] += len(plan["targets"])
        if plan["arm"] != "pooled":
            assert plan["targets"] == [plan["seed_language"]] == [plan["arm"][7:]]
    assert 0.9 < tests["pooled"] / tests["native"] < 1.1


@pytest.mark.parametrize("words", (["--arms", "seed", "--out", "x"], ["--targets", "perl"],
                                   ["--modes", "php=turbo"], ["--mode", "jit", "--out", "x"], []))
def test_bad_options_are_rejected(words):
    with pytest.raises(SystemExit):
        fuzz.main(words)

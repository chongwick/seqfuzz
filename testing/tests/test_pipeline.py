import json
import os
import random
from collections import Counter
from pathlib import Path

import pytest

from mutation.engine import MutationConfig
from nodes.program import Program
from testing import pilot, pipeline
from testing.runners.base import RunResult

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ir"
ARMS = ("pooled", "native:php", "native:js", "native:ruby", "seed:php", "seed:js", "seed:ruby")


def build_tree(root):
    rows = {language: [] for language in pipeline.LANGUAGES}
    for path in sorted(FIXTURES.glob("*.json")):
        program = Program.load(path)
        for language in pipeline.LANGUAGES:
            if program.origin != language and any(
                    n.DIALECT is not None for n in program.nodes.values()):
                continue
            data = program.to_json()
            data["origin"] = language
            for node in data["nodes"]:
                node["origin"] = language
            directory = root / "ir" / language
            directory.mkdir(parents=True, exist_ok=True)
            (directory / path.name).write_text(json.dumps(data), encoding="ascii")
            rows[language].append({"id": path.stem, "nodes": len(program.nodes),
                                   "seed_source_repo": "ruby/spec", "seed_source_path": "a/b"})
    for language, found in rows.items():
        text = "".join(json.dumps(row) + "\n" for row in found)
        (root / "ir" / language / "index.jsonl").write_text(text)


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    root = tmp_path_factory.mktemp("corpus")
    build_tree(root)
    return root


@pytest.fixture(scope="module")
def corpus(tree):
    return pipeline.Corpus(tree / "ir")


@pytest.fixture
def settings(corpus, tmp_path):
    return pipeline.Settings(corpus, corpus.pool(5), seed=3, depth=False,
                             bugs=pipeline.BugStore(tmp_path / "bugs", "unit"),
                             crashes=str(tmp_path / "crashes"))


def test_corpus_filters_and_weights(tree):
    whole = pipeline.Corpus(tree / "ir", 1, 10 ** 6)
    small = pipeline.Corpus(tree / "ir", 5, 20)
    assert 0 < small.sizes()["php"] < whole.sizes()["php"]
    assert all(5 <= e.nodes <= 20 for found in small.entries.values() for e in found)
    assert set(whole.weights) <= {"ruby/spec", "js/webkit"}
    muted = pipeline.Corpus(tree / "ir", weights={"ruby/spec": 0})
    with pytest.raises(ValueError):
        muted.sample(random.Random(1), "ruby")
    assert muted.sample(random.Random(1), "ruby", donor=True).origin == "ruby"


@pytest.mark.parametrize("arm", ARMS)
def test_generate_is_deterministic_and_respects_the_arm(corpus, arm):
    kind, language = pipeline.parse_arm(arm)
    for index in range(6):
        first, second = (pipeline.generate(corpus, random.Random(index), arm) for _ in range(2))
        assert first.program.dumps() == second.program.dumps()
        assert first.lineage == second.lineage == json.loads(json.dumps(first.lineage))
        donors = {d["language"] for d in first.lineage["donors"]}
        if kind == "pooled":
            assert donors == set(pipeline.LANGUAGES)
        else:
            assert first.lineage["target"]["language"] == language
            assert {n.origin for n in first.program.nodes.values()} == {language}
            assert donors == ({language} if kind == "native" else set())
        assert (first.lineage["mutation"] is None) == (kind == "seed")


def test_pooled_arm_mixes_languages(corpus):
    config = MutationConfig(min_operators=4, self_splice_probability=0)
    mixes = Counter(sum(1 for n in pipeline.generate(corpus, random.Random(i), "pooled", config)
                        .lineage["origins"].values() if n) for i in range(20))
    assert mixes[2] + mixes[3] > 0


@pytest.mark.parametrize("arm", ("", "native", "pooled:php", "seed:perl"))
def test_unknown_arms_are_rejected(arm):
    with pytest.raises(ValueError):
        pipeline.parse_arm(arm)


@pytest.mark.parametrize("language", pipeline.LANGUAGES)
def test_realise_and_execute_every_mode(settings, language):
    candidate = pipeline.generate(settings.corpus, random.Random(2), "seed:php")
    texts = {pipeline.realise(candidate, language, settings.pool, random.Random(4)).source
             for _ in range(2)}
    assert len(texts) == 1
    realised = pipeline.realise(candidate, language, settings.pool, random.Random(4))
    assert realised.stats["source_bytes"] == len(realised.source.encode())
    assert set(realised.stats["dialect"]) == {"degraded", "null", "pool", "removed"}
    outcomes = pipeline.execute(realised, language, ("interp", "jit"), 20)
    assert [o.mode for o in outcomes] == ["interp", "jit"]
    assert all(o.syntax_valid and o.result.status in ("ok", "error") for o in outcomes)
    assert not os.path.exists(outcomes[0].source_path)


@pytest.mark.parametrize("stage, name", (("mutate", "mutate"), ("prepare", "prepare"),
                                         ("lift", "lift_to")))
def test_stage_exceptions_are_attributed_and_saved(settings, monkeypatch, stage, name):
    def explode(*args, **kwargs):
        raise RuntimeError(f"injected {random.random()}")

    monkeypatch.setattr(pipeline, name, explode)
    records = [pipeline.evaluate(settings, "pooled", index) for index in range(3)]
    failures = [f for r in records for f in
                [r["failure"], *(t["failure"] for t in r["targets"].values())] if f]
    assert len(failures) == (3 if stage == "mutate" else 9)
    assert {(f["stage"], f["type"]) for f in failures} == {(stage, "RuntimeError")}
    saved = sorted((settings.bugs.root / stage).iterdir())
    assert len(saved) == min(len(failures), pipeline.BUG_CAP)
    held = json.loads(saved[0].read_text())
    assert held["lineage"]["target"]["id"] and Program.from_json(held["program"]).nodes


def test_syntax_failures_are_saved(settings, monkeypatch):
    monkeypatch.setattr(pipeline, "lift_to", lambda program, target: "<?php ) ( = end }")
    record = pipeline.evaluate(settings, "pooled", 0)
    for language, target in record["targets"].items():
        assert target["syntax_valid"] is False
        assert Program.from_json(json.loads(Path(target["bug"]).read_text())["program"]).nodes
        extension = pipeline.EXTENSIONS[language]
        assert Path(target["bug"]).with_suffix(f".{extension}").read_text().startswith("<?php")


def test_crashes_are_verified_and_saved(settings, monkeypatch):
    monkeypatch.setattr(pipeline, "lift_to", lambda program, target:
                        "Process.kill(:SEGV, Process.pid); sleep 1")
    settings.targets = ("ruby",)
    run = pipeline.evaluate(settings, "pooled", 0)["targets"]["ruby"]["runs"][0]
    assert run["status"] == "crash" and run["finding"]["reproduces"]
    assert len(run["finding"]["crashing_parents"]) >= 1
    assert run["finding"]["reproduced"] == "3 of 3" and run["dropped"] is None
    assert (Path(run["finding"]["directory"]) / "test.rb").exists()


def test_stack_exhaustion_is_dropped_and_counted(settings, monkeypatch):
    monkeypatch.setattr(pipeline, "lift_to", lambda program, target:
                        "Process.kill(:SEGV, Process.pid); sleep 1")
    monkeypatch.setattr(pipeline, "confirm", lambda *args, **kwargs: None)
    settings.targets = ("ruby",)
    record = pipeline.evaluate(settings, "pooled", 0)
    run = record["targets"]["ruby"]["runs"][0]
    assert run["finding"] is None and run["dropped"]["reason"] == "stack exhaustion"
    assert not Path(settings.crashes).exists()
    meta = {"arms": ["pooled"], "modes": ["default"], "run": "x", "seed": 3, "timeout": 5,
            "weights": {}}
    summary = pilot.summarise([record], meta)
    assert summary["findings"] == [] and len(summary["dropped"]) == 1
    assert "not counted above: 1: pooled-0 (ruby)." in pilot.render(summary)
    del run["dropped"]
    assert "recorded before" in pilot.render(pilot.summarise([record], meta))


def test_depth_counts_completed_statements(settings):
    program = Program("ruby")
    text = program.new_node("Literal", attrs={"type": "str", "value": "x"})
    first = program.new_node("Print", operands=[program.new_slot(text.nid)])
    thrown = program.new_node("Throw", operands=[program.new_slot(text.nid)])
    last = program.new_node("Print", operands=[program.new_slot(text.nid)])
    program.root.items = [text.nid, first.nid, thrown.nid, last.nid]
    for language in pipeline.LANGUAGES:
        found = pipeline.execution_depth(pipeline.Realised("", program, {}), language,
                                         "default", 20)
        assert found == {"statements": 4, "reached": 2, "status": "error"}


ERRORS = (
    ("php", "PHP Fatal error:  Uncaught TypeError: Unsupported operand types: string + array in "
            "/tmp/a.php:2\nStack trace:\n#0 {main}", "TypeError: Unsupported operand types",
     "string + array"),
    ("php", "PHP Warning:  x\nPHP Fatal error:  Uncaught Error: Call to undefined function foo() "
            "in /tmp/a.php:2", "Error: Call to undefined function", "foo"),
    ("js", "/tmp/a.js:2\nv12.foo(1)\n    ^\n\nTypeError: v12.foo is not a function\n    at x",
     "TypeError: x is not a function", "vN.foo"),
    ("js", "\n/tmp/a.js:1\nthrow 5\n^\n5\n(Use `node --trace-uncaught ...`)",
     "uncaught non-Error value", "5"),
    ("ruby", "/tmp/a.rb:2: warning: x\n/tmp/a.rb:2:in 'Object#f': undefined method 'foo' for nil "
             "(NoMethodError)\n\nv1.foo", "NoMethodError: undefined method", "foo for nil"),
    ("ruby", "(eval at /tmp/seqfuzz-work/s/program.rb:9):1:in '<main>': bar (RuntimeError)",
     "RuntimeError: bar", "bar"),
    ("ruby", "a.rb:3: syntax error found (SyntaxError)\n> 3 | def _1\n    |     ^~ _1 is reserved",
     "SyntaxError: _N is reserved", "_1 is reserved"),
    ("php", "PHP Fatal error:  Uncaught Exception in /tmp/a.php:2", "Exception", ""),
    ("php", "PHP Fatal error:  Uncaught Exception:  in /tmp/a.php:2", "Exception", ""),
    ("ruby", "a.rb:1:in 'f': stack level too deep (SystemStackError)",
     "SystemStackError: stack level too deep", "stack level too deep"),
)


@pytest.mark.parametrize("language, stderr, name, detail", ERRORS)
def test_error_classes(language, stderr, name, detail):
    result = RunResult("error", 1, None, "", stderr, 0.1)
    assert pipeline.error_class(result, language) == (name, detail)


def die_on_two(number):
    if number == 2:
        os._exit(7)
    if number == 3:
        raise KeyError("three")
    return number * 10


def test_run_parallel_survives_dead_workers():
    found = {task[0]: (good, value) for task, good, value
             in pipeline.run_parallel(die_on_two, [(n,) for n in range(6)], 2, 30)}
    assert found[2] == (False, "worker died with 7")
    assert not found[3][0] and "three" in found[3][1]
    assert [found[n] for n in (0, 1, 4, 5)] == [(True, n * 10) for n in (0, 1, 4, 5)]


def test_pilot_produces_every_section(tree, tmp_path, capsys):
    out = tmp_path / "runs" / "small"
    report = tmp_path / "report.md"
    arguments = ["--mutants", "8", "--native-mutants", "3", "--seeds-baseline", "1",
                 "--jobs", "4", "--timeout", "20", "--corpus", str(tree / "ir"), "--pool-size",
                 "5", "--out", str(out), "--report", str(report)]
    assert pilot.main(arguments) == 0
    records = pilot.read_records(out)
    assert len(records) == 20
    summary = json.loads((out / "summary.json").read_text())
    assert len(summary["arms"]) == 15 and len(summary["ablation"]) == 3
    assert summary["depth"] and summary["builtins"] and summary["throughput"]["executions"]
    text = report.read_text()
    assert text in capsys.readouterr().out
    for heading in ("## 1.", "## 2.", "## Ablation", "## 3.", "## 4.", "## 5.", "## 6.", "## 7.",
                    "## 8.", "## 9."):
        assert f"\n{heading}" in text
    assert "/proc/self/fd" not in text + (out / "records.jsonl").read_text()
    assert pilot.main(["--render", str(out)]) == 0
    assert (out / "pilot.md").read_text() == text

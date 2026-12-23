import json
import os
import shutil
import signal
import time
from pathlib import Path

import pytest

from nodes.program import Program
from nodes.validate import validate
from testing import build_corpus
from translation import php

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "src"
CHOSEN = {
    "php": ["inline_html", "nullsafe", "strings", "namespaces", "generators"],
    "js": ["loop_reassign", "native_hints", "block_shadowing", "generators", "labels"],
    "ruby": ["evaluation_order", "block_mutation", "interpolation", "printing", "class_simple"],
}
BROKEN = {"php": "<?php function (", "js": "function (", "ruby": "def ("}
HUGE = {
    "php": "<?php\n" + "".join(f"echo {i};\n" for i in range(400)),
    "js": "".join(f"console.log({i});\n" for i in range(400)),
    "ruby": "".join(f"puts {i}\n" for i in range(400)),
}
CAP = 200


def make_tree(root, langs=build_corpus.LANGUAGES):
    for lang in langs:
        directory = root / lang
        directory.mkdir(parents=True)
        suffix = build_corpus.SUFFIXES[lang]
        for name in CHOSEN[lang]:
            shutil.copy(FIXTURES / lang / f"{name}{suffix}", directory / f"{name}{suffix}")
        (directory / f"broken{suffix}").write_text(BROKEN[lang])
        (directory / f"huge{suffix}").write_text(HUGE[lang])
        with open(directory / "index.jsonl", "w") as handle:
            for name in CHOSEN[lang]:
                handle.write(json.dumps({"id": name, "source_repo": "repo",
                                         "source_path": f"{name}{suffix}"}) + "\n")


def run(tmp_path, *extra):
    arguments = ["--seeds-root", str(tmp_path / "seeds"), "--out-root", str(tmp_path / "ir"),
                 "--jobs", "4", "--max-nodes", str(CAP), *extra]
    assert build_corpus.main(arguments) == 0


def reasons(out):
    return {e["id"]: e["reason"] for e in build_corpus.read_lines(out / "skipped.jsonl")}


def snapshot(out):
    return {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in out.glob("*.json")}


def test_build_index_report_and_rerun(tmp_path):
    make_tree(tmp_path / "seeds")
    run(tmp_path)
    before = {}
    for lang in build_corpus.LANGUAGES:
        out = tmp_path / "ir" / lang
        files = sorted(out.glob("*.json"))
        assert [p.stem for p in files] == sorted(CHOSEN[lang])
        for path in files:
            assert validate(Program.load(path)) == []
        entries = build_corpus.read_lines(out / "index.jsonl")
        assert [e["id"] for e in entries] == [p.stem for p in files]
        for entry, path in zip(entries, files):
            program = Program.load(path)
            assert entry["lang"] == lang
            assert entry["nodes"] == len(program.nodes) == sum(entry["kinds"].values())
            assert entry["control"] == sum(n.CATEGORY == "control"
                                           for n in program.nodes.values())
            assert entry["data"] == sum(n.CATEGORY == "data" for n in program.nodes.values())
            assert entry["seed_source_repo"] == "repo"
            assert entry["seed_source_path"].startswith(entry["id"])
        assert reasons(out) == {"broken": "translation_error", "huge": "too_large"}
        assert not list(out.glob("*.tmp"))
        before[lang] = snapshot(out)
    report = (tmp_path / "ir" / "corpus.md").read_text()
    assert "translation_error: 1" in report
    assert "too_large: 1" in report
    run(tmp_path)
    for lang in build_corpus.LANGUAGES:
        out = tmp_path / "ir" / lang
        assert snapshot(out) == before[lang]
        assert len(build_corpus.read_lines(out / "timing.jsonl")) == 1
    assert "this run: translated 0 seeds" in (tmp_path / "ir" / "corpus.md").read_text()


def test_force_and_limit(tmp_path):
    make_tree(tmp_path / "seeds", ["php"])
    run(tmp_path, "--langs", "php", "--limit", "3")
    out = tmp_path / "ir" / "php"
    first = sorted(build_corpus.seed_files(tmp_path / "seeds", "php"))[:3]
    assert sorted([p.stem for p in out.glob("*.json")] + list(reasons(out))) == first
    run(tmp_path, "--langs", "php")
    run(tmp_path, "--langs", "php", "--force")
    assert [e["translated"] for e in build_corpus.read_lines(out / "timing.jsonl")] == [3, 4, 7]
    assert len(list(out.glob("*.json"))) == 5


def test_timeout_kills_hung_translator(tmp_path, monkeypatch):
    make_tree(tmp_path / "seeds", ["php"])
    original = php.translate

    def sluggish(path):
        if "strings" in path:
            time.sleep(60)
        return original(path)

    monkeypatch.setattr(php, "translate", sluggish)
    started = time.monotonic()
    run(tmp_path, "--langs", "php", "--timeout", "2")
    assert time.monotonic() - started < 30
    out = tmp_path / "ir" / "php"
    assert reasons(out)["strings"] == "timeout"
    assert len(list(out.glob("*.json"))) == 4


@pytest.mark.parametrize("fault, reason", [("raise", "exception"), ("die", "crash")])
def test_broken_translator_is_counted(tmp_path, monkeypatch, fault, reason):
    make_tree(tmp_path / "seeds", ["php"])
    original = php.translate

    def faulty(path):
        if "strings" in path:
            if fault == "die":
                os.kill(os.getpid(), signal.SIGKILL)
            raise KeyError("boom")
        return original(path)

    monkeypatch.setattr(php, "translate", faulty)
    run(tmp_path, "--langs", "php")
    out = tmp_path / "ir" / "php"
    assert reasons(out)["strings"] == reason
    assert len(list(out.glob("*.json"))) == 4


def test_quality_filters():
    def program(plain, opaque):
        built = Program("php")
        for _ in range(plain):
            built.new_node("Literal", attrs={"value": 1})
        for _ in range(opaque):
            built.new_node("Opaque", attrs={"lang": "php", "text": "x"})
        return built

    assert build_corpus.quality(program(2, 0), 10)["reason"] == "too_small"
    assert build_corpus.quality(program(2, 3), 10)["reason"] == "too_opaque"
    assert build_corpus.quality(program(3, 3), 10) is None
    assert build_corpus.quality(program(11, 0), 10)["reason"] == "too_large"

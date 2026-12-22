from __future__ import annotations

import json
import os
import tempfile

import pytest

from nodes import (
    ControlOp,
    DataOp,
    StructOp,
    collect_nodes,
    deserialize,
    deserialize_json,
    serialize,
    serialize_json,
    validate,
)

from translation import (
    TranslationError,
    corpus_paths,
    translate,
    translate_corpus,
)

SEEDS = corpus_paths()
SEED_IDS = [os.path.basename(p) for p in SEEDS]

STAGE1_OPS = set(DataOp) | {StructOp.MEMREGION} | set(ControlOp)


def _manifest():
    path = os.path.join(os.path.dirname(SEEDS[0]), "manifest.json")
    with open(path) as fh:
        return json.load(fh)


def test_corpus_has_fourteen_seeds():
    assert len(SEEDS) == 14


@pytest.mark.parametrize("seed_path", SEEDS, ids=SEED_IDS)
def test_seed_translates_and_validates(seed_path):
    program = translate(seed_path)
    result = validate(program)
    assert result.ok, result.reason + " " + result.detail


@pytest.mark.parametrize("seed_path", SEEDS, ids=SEED_IDS)
def test_seed_nonempty_and_provenance(seed_path):
    base = os.path.basename(seed_path)
    seed_id = int(base[:2])
    program = translate(seed_path)
    nodes = collect_nodes(program)
    assert nodes
    for n in nodes:
        assert n.prov.seed_id == seed_id


def test_union_covers_every_stage1_op():
    covered = set()
    for sp in translate_corpus():
        for n in collect_nodes(sp.program):
            covered.add(n.op)
    missing = STAGE1_OPS - covered
    assert not missing, "uncovered Stage-1 ops: " + ", ".join(sorted(o.name for o in missing))


@pytest.mark.parametrize("seed_path", SEEDS, ids=SEED_IDS)
def test_pickle_roundtrip(seed_path):
    program = translate(seed_path)
    reloaded = deserialize(serialize(program))
    assert validate(reloaded).ok
    assert serialize_json(reloaded) == serialize_json(program)


@pytest.mark.parametrize("seed_path", SEEDS, ids=SEED_IDS)
def test_json_roundtrip(seed_path):
    program = translate(seed_path)
    text = serialize_json(program)
    reloaded = deserialize_json(text)
    assert validate(reloaded).ok
    assert serialize_json(reloaded) == text


def test_loop_trip_counts_match_seed_constants():
    trips = {}
    for sp in translate_corpus():
        loops = [n.attrs["trips"] for n in collect_nodes(sp.program) if n.op is ControlOp.COUNTED_LOOP]
        if loops:
            trips[sp.name] = sorted(loops)
    assert trips["09_counted_loop.s"] == [12]
    assert trips["11_loop_fill_reduce.s"] == [16, 16]
    assert trips["14_call_dag_loop_if.s"] == [10]


def test_call_graph_is_dag_with_nested_call():
    program = None
    for sp in translate_corpus():
        if sp.name == "14_call_dag_loop_if.s":
            program = sp.program
    assert program is not None
    func_heads = [f.head for f in program.funcs]
    assert any(h.attrs.get("params") == 1 for h in func_heads)
    assert any(h.attrs.get("params") == 2 for h in func_heads)
    assert validate(program).ok


def _write_tmp_asm(body: str) -> str:
    d = tempfile.mkdtemp(prefix="seqir_reject_")
    path = os.path.join(d, "bad.s")
    with open(path, "w") as fh:
        fh.write(body)
    return path


REJECT_CASES = {
    "integer_divide": "    udiv x2, x0, x1\n",
    "shifted_add": "    add x2, x0, x1, lsl #2\n",
    "floating_point": "    scvtf d0, x0\n",
}


@pytest.mark.parametrize("name", sorted(REJECT_CASES), ids=sorted(REJECT_CASES))
def test_out_of_subset_rejected_cleanly(name):
    body = (
        ".text\n.global _start\n_start:\n"
        "    mov x0, #10\n"
        "    mov x1, #3\n"
        + REJECT_CASES[name]
        + "    mov x8, #93\n    svc #0\n"
    )
    path = _write_tmp_asm(body)
    with pytest.raises(TranslationError) as excinfo:
        translate(path)
    assert str(excinfo.value)


def test_translate_corpus_returns_all():
    results = translate_corpus()
    assert len(results) == 14
    assert {r.name for r in results} == set(SEED_IDS)

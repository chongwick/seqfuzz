from __future__ import annotations

import random

import pytest

from nodes import Builder, DataOp, collect_nodes, out, swap_set, visible_scope

from mutation.dataflow import (
    EDGE_VALUES,
    operand_alternatives,
    replace_const,
    replace_operand,
    replace_operator,
)

from .common import assert_valid, changed_nids, rich_program, snapshot


@pytest.mark.parametrize("mutation", [replace_operator, replace_operand, replace_const])
def test_dataflow_mutation_is_valid_and_differs(mutation):
    program = rich_program()
    before = snapshot(program)
    for seed in range(100):
        result = mutation(program, random.Random(seed))
        assert result is not None
        mutant, lineage = result
        assert_valid(mutant)
        assert changed_nids(program, mutant) == set(lineage.touched_nids)
        assert snapshot(program) == before


def test_operator_stays_in_swap_set():
    program = rich_program()
    old = {n.nid: n.op for n in collect_nodes(program)}
    for seed in range(200):
        mutant, lineage = replace_operator(program, random.Random(seed))
        nid = lineage.touched_nids[0]
        new = next(n for n in collect_nodes(mutant) if n.nid == nid)
        assert new.op is not old[nid]
        assert new.op in swap_set(old[nid])


def test_operator_never_drops_a_used_result():
    b = Builder()
    a = b.const(1)
    subs = b.subs(out(a), out(a))
    use = b.mov(out(subs))
    program = b.program(main=[a, subs, use])
    seen = set()
    for seed in range(100):
        mutant, lineage = replace_operator(program, random.Random(seed))
        assert_valid(mutant)
        if lineage.touched_nids == (subs.nid,):
            seen.add(mutant.main[1].op)
    assert seen == {DataOp.ADDS}


def test_operator_cmp_gains_fresh_result():
    b = Builder()
    a = b.const(1)
    cmp = b.cmp(out(a), out(a))
    program = b.program(main=[a, cmp])
    mutant, lineage = replace_operator(program, random.Random(0))
    assert_valid(mutant)
    assert len(mutant.main[1].defines) == 2
    assert mutant.main[1].defines[1].vid == out(cmp)
    assert lineage.detail["added_vids"] == [mutant.main[1].defines[0].vid]


def test_const_uses_edge_values():
    program = rich_program()
    for seed in range(100):
        _, lineage = replace_const(program, random.Random(seed))
        assert lineage.detail["new_imm"] in EDGE_VALUES
        assert lineage.detail["new_imm"] != lineage.detail["old_imm"]


def test_operand_never_targets_out_of_scope_vid():
    b = Builder()
    a = b.const(1)
    c = b.const(2)
    inside = b.const(3)
    loop = b.loop(2, [inside])
    use = b.mov(out(a))
    later = b.const(4)
    params = []

    def body(p):
        params.extend(p)
        return [b.ret([p[0]])]

    func = b.func(1, 1, body)
    program = b.program(main=[a, c, loop, use, later], funcs=[func])
    forbidden = {out(inside), out(later), params[0], out(use)}

    assert operand_alternatives(program, use.nid, 0) == [out(c)]
    for seed in range(200):
        _, lineage = replace_operand(program, random.Random(seed))
        assert lineage.detail["new_vid"] not in forbidden


def test_operand_targets_are_in_scope_and_type_compatible():
    program = rich_program()
    types = {v.vid: v.type for n in collect_nodes(program) for v in n.defines}
    for seed in range(300):
        _, lineage = replace_operand(program, random.Random(seed))
        nid = lineage.touched_nids[0]
        assert lineage.detail["new_vid"] in visible_scope(program, nid)
        assert types[lineage.detail["new_vid"]] is types[lineage.detail["old_vid"]]


def test_no_candidates_returns_none():
    program = Builder().program(main=[])
    for mutation in (replace_operator, replace_operand, replace_const):
        assert mutation(program, random.Random(0)) is None

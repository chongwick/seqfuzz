from __future__ import annotations

import random

from nodes import Builder, CondCode, ValueType, out

from mutation.splice import splice, splice_at

from .common import assert_valid, changed_nids, rich_program, snapshot


def test_splice_is_valid_and_leaves_input_untouched():
    program = rich_program()
    before = snapshot(program)
    mutant, lineage = splice(program, random.Random(1))
    assert snapshot(program) == before
    assert_valid(mutant)
    assert changed_nids(program, mutant)
    assert lineage.kind == "splice"
    assert set(lineage.detail["nid_map"].values()) <= set(lineage.touched_nids)


def test_splice_from_nested_scope_copies_the_cone():
    b = Builder()
    a = b.const(1)
    hidden = b.const(2)
    deep = b.add(out(hidden), out(a))
    loop = b.loop(2, [hidden, deep])
    use = b.mov(out(a))
    program = b.program(main=[a, loop, use])

    mutant, lineage = splice_at(program, use.nid, 0, deep.nid)
    assert_valid(mutant)
    new_vid = lineage.detail["new_vid"]
    assert mutant.main[-1].data_deps == [new_vid]
    assert new_vid != out(deep)
    assert [n.nid for n in mutant.main[2:-1]] == sorted(lineage.detail["nid_map"].values())


def test_splice_flag_producer_into_if():
    b = Builder()
    a = b.const(1)
    cmp = b.cmp(out(a), out(a))
    subs = b.subs(out(a), out(a))
    branch = b.if_(out(cmp), CondCode.EQ, [])
    program = b.program(main=[a, cmp, subs, branch])

    mutant, lineage = splice_at(program, branch.head.nid, 0, subs.nid)
    assert_valid(mutant)
    values = {v.vid: v.type for i in mutant.main[:-1] for v in i.defines}
    assert values[lineage.detail["new_vid"]] is ValueType.NZCV


def test_splice_refuses_func_param_cone_outside_its_func():
    program = rich_program()
    donor = program.funcs[0].body[0]
    tail = program.main[-1]
    assert splice_at(program, tail.nid, 0, donor.nid) is None


def test_splice_rejects_over_budget():
    b = Builder()
    a = b.const(1)
    use = b.mov(out(a))
    program = b.program(main=[a, use], budget=2)
    assert splice_at(program, use.nid, 0, a.nid) is None
    assert splice(program, random.Random(0)) is None

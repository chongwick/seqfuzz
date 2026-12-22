from __future__ import annotations

from nodes import Reason, validate
from nodes.build import Builder, out
from nodes.model import CondCode, DataOp, Subsequence
from nodes.tests.common import full_program


def test_data_dep_cycle():
    b = Builder()
    a = b.add(0, 0)
    c = b.add(0, 0)
    a.data_deps = [out(c), out(c)]
    c.data_deps = [out(a), out(a)]
    p = b.program(main=[a, c])
    r = validate(p)
    assert not r.ok
    assert r.reason == Reason.DATA_CYCLE


def test_int64_into_if_type_mismatch():
    b = Builder()
    c = b.const(5)
    if_sub = b.if_(out(c), CondCode.EQ, [])
    p = b.program(main=[c, if_sub])
    r = validate(p)
    assert not r.ok
    assert r.reason == Reason.TYPE_MISMATCH


def test_over_budget_loop_nest():
    b = Builder()
    inner = b.loop(100, [b.const(0)])
    outer = b.loop(100, [inner])
    p = b.program(main=[outer], budget=50)
    r = validate(p)
    assert not r.ok
    assert r.reason == Reason.BUDGET_EXCEEDED


def test_non_control_head():
    b = Builder()
    c = b.const(0)
    bad = Subsequence(head=c, body=[])
    p = b.program(main=[bad])
    r = validate(p)
    assert not r.ok
    assert r.reason == Reason.NON_CONTROL_HEAD


def test_self_recursive_call():
    b = Builder()

    def fbody(params):
        return []

    f = b.func(0, 0, fbody)
    f.body.append(b.call(f, []))
    p = b.program(main=[b.call(f, [])], funcs=[f])
    r = validate(p)
    assert not r.ok
    assert r.reason == Reason.CALL_RECURSION


def test_mutual_recursive_call():
    b = Builder()

    f = b.func(0, 0, lambda params: [])
    g = b.func(0, 0, lambda params: [])
    f.body.append(b.call(g, []))
    g.body.append(b.call(f, []))
    p = b.program(main=[], funcs=[f, g])
    r = validate(p)
    assert not r.ok
    assert r.reason == Reason.CALL_RECURSION


def test_value_escaped_nested_subsequence():
    b = Builder()
    inner = b.const(0)
    loop_sub = b.loop(2, [inner])
    use = b.add(out(inner), out(inner))
    p = b.program(main=[loop_sub, use])
    r = validate(p)
    assert not r.ok
    assert r.reason == Reason.OUT_OF_SCOPE


def test_if_producer_operands_out_of_scope():
    b = Builder()
    ca = b.const(1)
    cb = b.const(2)
    loop_sub = b.loop(2, [ca, cb])
    cmp = b.cmp(out(ca), out(cb))
    if_sub = b.if_(out(cmp), CondCode.EQ, [])
    p = b.program(main=[loop_sub, cmp, if_sub])
    r = validate(p)
    assert not r.ok
    assert r.reason == Reason.REMAT_PRECONDITION


def test_call_too_many_args():
    b = Builder()
    a = b.const(1)
    c = b.const(2)
    f = b.func(2, 1, lambda params: [b.ret([params[0]])])
    call = b.call(f, [out(a), out(c)])
    call.data_deps.append(out(a))
    p = b.program(main=[a, c, call], funcs=[f])
    r = validate(p)
    assert not r.ok
    assert r.reason == Reason.CALL_SIGNATURE


def test_call_defines_count_mismatch():
    b = Builder()
    a = b.const(1)
    c = b.const(2)
    f = b.func(2, 1, lambda params: [b.ret([params[0]])])
    call = b.call(f, [out(a), out(c)], n_returns=0)
    p = b.program(main=[a, c, call], funcs=[f])
    r = validate(p)
    assert not r.ok
    assert r.reason == Reason.CALL_SIGNATURE


def test_return_count_mismatch():
    b = Builder()
    f = b.func(1, 1, lambda params: [b.ret([])])
    p = b.program(main=[], funcs=[f])
    r = validate(p)
    assert not r.ok
    assert r.reason == Reason.CALL_SIGNATURE


def test_baseline_valid_sanity():
    assert validate(full_program()).ok

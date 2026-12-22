from __future__ import annotations

from nodes import Reason, validate
from nodes.build import Builder, out
from nodes.model import CondCode, ControlOp, DataOp, StructOp
from nodes.validate import collect_nodes
from nodes.tests.common import full_program


def _just_arith():
    b = Builder()
    c0 = b.const(10)
    c1 = b.const(20)
    s = b.add(out(c0), out(c1))
    return b.program(main=[c0, c1, s])


def _loop_if_else():
    b = Builder()
    c0 = b.const(3)
    c1 = b.const(4)
    cmp = b.cmp(out(c0), out(c1))
    inner = b.add(out(c0), out(c1))
    if_sub = b.if_(out(cmp), CondCode.NE, [inner])
    else_sub = b.else_(if_sub, [b.sub(out(c0), out(c1))])
    loop_sub = b.loop(5, [b.mul(out(c0), out(c1))])
    return b.program(main=[c0, c1, cmp, if_sub, else_sub, loop_sub])


def _func_call():
    b = Builder()
    a = b.const(1)
    bb = b.const(2)

    def fbody(params):
        x = b.sub(params[0], params[1])
        return [x, b.ret([out(x)])]

    f = b.func(2, 1, fbody)
    call = b.call(f, [out(a), out(bb)])
    return b.program(main=[a, bb, call], funcs=[f])


def _memory():
    b = Builder()
    mem = b.memregion(32)
    idx = b.const(0)
    val = b.const(99)
    st = b.store(out(idx), out(val), mem)
    ld = b.load(out(idx), mem)
    use = b.add(out(ld), out(val))
    return b.program(main=[idx, val, st, ld, use], memregions=[mem])


def _nested_scope_inflow():
    b = Builder()
    c0 = b.const(1)
    c1 = b.const(2)
    cmp = b.cmp(out(c0), out(c1))
    loop_inner = b.loop(2, [b.add(out(c0), out(c1))])
    if_sub = b.if_(out(cmp), CondCode.LT, [loop_inner])
    return b.program(main=[c0, c1, cmp, if_sub])


ALL_VALID = [
    full_program(),
    _just_arith(),
    _loop_if_else(),
    _func_call(),
    _memory(),
    _nested_scope_inflow(),
]


def test_all_programs_accept():
    for p in ALL_VALID:
        r = validate(p)
        assert r.ok, r.reason + ": " + r.detail


def test_coverage_every_stage1_op():
    used = set()
    for p in ALL_VALID:
        for n in collect_nodes(p):
            used.add(n.op)
    expected = set(DataOp) | set(StructOp) | set(ControlOp)
    missing = expected - used
    assert not missing, "uncovered ops: " + str(missing)


def test_matched_call_return_signature():
    b = Builder()
    a = b.const(5)
    c = b.const(6)

    def fbody(params):
        s = b.add(params[0], params[1])
        return [s, b.ret([out(s)])]

    f = b.func(2, 1, fbody)
    call = b.call(f, [out(a), out(c)])
    use = b.add(out(call), out(a))
    p = b.program(main=[a, c, call, use], funcs=[f])
    r = validate(p)
    assert r.ok, r.reason + ": " + r.detail


def test_result_is_truthy():
    r = validate(_just_arith())
    assert r
    assert r.reason == Reason.OK

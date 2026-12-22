import platform
import shutil
import struct

import pytest

from nodes import CondCode, builder, out, validate
from lifting import BuildFail, FailReason, build, lift, parse_snapshot
from lifting.manifest import MAGIC

try:
    from testing.engines import NativeEngine, QemuEngine
except Exception:
    NativeEngine = None
    QemuEngine = None

live = pytest.mark.skipif(
    platform.system() != "Linux" or platform.machine() != "aarch64" or not shutil.which("as"),
    reason="needs aarch64 Linux with binutils",
)

_HAS_QEMU = bool(shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64"))


def _cells(region_data):
    return [struct.unpack_from("<Q", region_data, i * 8)[0] for i in range(len(region_data) // 8)]


def run_both(prog, name, tmp_path):
    assert validate(prog).ok, validate(prog).reason
    elf, result = build(prog, str(tmp_path), name)
    native = NativeEngine(timeout_s=2.0).run(elf)
    assert native.term_signal is None and native.exit_code == 0, (native.exit_code, native.term_signal)
    assert native.stdout[:8] == MAGIC
    parsed = parse_snapshot(native.stdout)
    if _HAS_QEMU:
        qemu = QemuEngine(timeout_s=5.0).run(elf)
        assert qemu.term_signal is None and qemu.exit_code == 0, (qemu.exit_code, qemu.term_signal)
        assert native.stdout == qemu.stdout, "native and qemu snapshots diverge"
    assert len(native.stdout) == result.snapshot_len
    return native.stdout, parsed, result


def gpr(parsed, reg):
    for idx, val in parsed["gprs"]:
        if idx == reg:
            return val
    raise KeyError(reg)


def prog_alu():
    b = builder(seed_id=1)
    c1 = b.const(10)
    c2 = b.const(7)
    s = b.add(out(c1), out(c2))
    x = b.eor(out(s), out(c2))
    m = b.const(255)
    masked = b.and_(out(x), out(m))
    return b.program(main=[c1, c2, s, x, m, masked]), masked


def prog_flags_if_else():
    b = builder(seed_id=2)
    region = b.memregion(64)
    idx0 = b.const(0)
    a = b.const(5)
    bb = b.const(3)
    cmpn = b.cmp(out(a), out(bb))
    then_val = b.const(111)
    then_store = b.store(out(idx0), out(then_val), region)
    else_val = b.const(222)
    else_store = b.store(out(idx0), out(else_val), region)
    if_sub = b.if_(out(cmpn), CondCode.GT, [then_val, then_store])
    else_sub = b.else_(if_sub, [else_val, else_store])
    r = b.load(out(idx0), region)
    mask = b.const(255)
    res = b.and_(out(r), out(mask))
    main = [idx0, a, bb, cmpn, if_sub, else_sub, r, mask, res]
    return b.program(main=main, memregions=[region]), region


def prog_if_no_else():
    b = builder(seed_id=3)
    region = b.memregion(64)
    idx0 = b.const(0)
    a = b.const(5)
    neg = b.neg(out(a))
    three = b.const(3)
    cmpn = b.cmp(out(neg), out(three))
    tval = b.const(99)
    tstore = b.store(out(idx0), out(tval), region)
    if_sub = b.if_(out(cmpn), CondCode.LT, [tval, tstore])
    r = b.load(out(idx0), region)
    mask = b.const(255)
    res = b.and_(out(r), out(mask))
    main = [idx0, a, neg, three, cmpn, if_sub, r, mask, res]
    return b.program(main=main, memregions=[region]), region


def prog_counted_loop():
    b = builder(seed_id=4)
    region = b.memregion(64)
    idx0 = b.const(0)
    inc = b.const(1)
    v = b.load(out(idx0), region)
    nv = b.add(out(v), out(inc))
    st = b.store(out(idx0), out(nv), region)
    loop = b.loop(5, [v, nv, st])
    r = b.load(out(idx0), region)
    mask = b.const(255)
    res = b.and_(out(r), out(mask))
    main = [idx0, inc, loop, r, mask, res]
    return b.program(main=main, memregions=[region]), region


def prog_memory():
    b = builder(seed_id=5)
    region = b.memregion(64)
    i3 = b.const(3)
    i12 = b.const(12)
    v1 = b.const(111)
    v2 = b.const(222)
    s1 = b.store(out(i3), out(v1), region)
    s2 = b.store(out(i12), out(v2), region)
    l1 = b.load(out(i3), region)
    l2 = b.load(out(i12), region)
    summ = b.add(out(l1), out(l2))
    mask = b.const(255)
    res = b.and_(out(summ), out(mask))
    main = [i3, i12, v1, v2, s1, s2, l1, l2, summ, mask, res]
    return b.program(main=main, memregions=[region]), region


def prog_leaf_func():
    b = builder(seed_id=6)

    def body(ps):
        p0, p1 = ps
        s = b.add(p0, p1)
        m = b.mul(out(s), p0)
        ret = b.ret([out(m)])
        return [s, m, ret]

    fn = b.func(2, 1, body)
    a = b.const(6)
    bb = b.const(4)
    call = b.call(fn, [out(a), out(bb)])
    mask = b.const(255)
    res = b.and_(out(call), out(mask))
    return b.program(main=[a, bb, call, mask, res], funcs=[fn]), call


def prog_call_dag():
    b = builder(seed_id=7)

    def triple_body(ps):
        p0 = ps[0]
        one = b.const(1)
        sh = b.lsl(p0, out(one))
        r = b.add(out(sh), p0)
        ret = b.ret([out(r)])
        return [one, sh, r, ret]

    triple = b.func(1, 1, triple_body)

    def step_body(ps):
        a, bb = ps
        ca = b.call(triple, [a])
        r = b.add(out(ca), bb)
        ret = b.ret([out(r)])
        return [ca, r, ret]

    step = b.func(2, 1, step_body)

    region = b.memregion(64)
    idx0 = b.const(0)
    a = b.const(7)
    bb = b.const(5)
    callstep = b.call(step, [out(a), out(bb)])
    twenty = b.const(20)
    cmpn = b.cmp(out(callstep), out(twenty))
    one11 = b.const(111)
    tstore = b.store(out(idx0), out(one11), region)
    two22 = b.const(222)
    estore = b.store(out(idx0), out(two22), region)
    if_sub = b.if_(out(cmpn), CondCode.GT, [one11, tstore])
    else_sub = b.else_(if_sub, [two22, estore])
    r = b.load(out(idx0), region)
    mask = b.const(255)
    res = b.and_(out(r), out(mask))
    main = [idx0, a, bb, callstep, twenty, cmpn, if_sub, else_sub, r, mask, res]
    return b.program(main=main, memregions=[region], funcs=[triple, step]), region


def prog_loop_with_call():
    b = builder(seed_id=8)

    def inc_body(ps):
        p0 = ps[0]
        one = b.const(1)
        r = b.add(p0, out(one))
        ret = b.ret([out(r)])
        return [one, r, ret]

    inc = b.func(1, 1, inc_body)

    region = b.memregion(64)
    idx0 = b.const(0)
    v = b.load(out(idx0), region)
    nv = b.call(inc, [out(v)])
    st = b.store(out(idx0), out(nv), region)
    loop = b.loop(4, [v, nv, st])
    r = b.load(out(idx0), region)
    mask = b.const(255)
    res = b.and_(out(r), out(mask))
    main = [idx0, loop, r, mask, res]
    return b.program(main=main, memregions=[region], funcs=[inc]), region


def prog_crossing():
    b = builder(seed_id=9)

    def body(ps):
        p0, p1 = ps
        s = b.add(p0, p1)
        ret = b.ret([out(s)])
        return [s, ret]

    fn = b.func(2, 1, body)
    a = b.const(6)
    bb = b.const(4)
    pre = b.const(9)
    call = b.call(fn, [out(a), out(bb)])
    summ = b.add(out(call), out(pre))
    mask = b.const(255)
    res = b.and_(out(summ), out(mask))
    return b.program(main=[a, bb, pre, call, summ, mask, res], funcs=[fn]), res


def prog_dead_values():
    b = builder(seed_id=10)
    a = b.const(40)
    bb = b.const(2)
    s = b.add(out(a), out(bb))
    dead_c = b.const(255)
    dead = b.and_(out(s), out(dead_c))
    return b.program(main=[a, bb, s, dead_c, dead]), dead


@live
def test_alu(tmp_path):
    prog, _ = prog_alu()
    _, parsed, _ = run_both(prog, "alu", tmp_path)
    assert gpr(parsed, 2) == 22
    assert parsed["regions"] == []


@live
def test_flags_if_else(tmp_path):
    prog, _ = prog_flags_if_else()
    _, parsed, _ = run_both(prog, "ifelse", tmp_path)
    assert _cells(parsed["regions"][0]["data"])[0] == 111


@live
def test_if_no_else(tmp_path):
    prog, _ = prog_if_no_else()
    _, parsed, _ = run_both(prog, "ifnoelse", tmp_path)
    assert _cells(parsed["regions"][0]["data"])[0] == 99


@live
def test_counted_loop(tmp_path):
    prog, _ = prog_counted_loop()
    _, parsed, _ = run_both(prog, "loop", tmp_path)
    assert _cells(parsed["regions"][0]["data"])[0] == 5


@live
def test_memory(tmp_path):
    prog, _ = prog_memory()
    _, parsed, _ = run_both(prog, "mem", tmp_path)
    cells = _cells(parsed["regions"][0]["data"])
    assert cells[3] == 111 and cells[4] == 222


@live
def test_leaf_func(tmp_path):
    prog, call = prog_leaf_func()
    _, parsed, _ = run_both(prog, "leaf", tmp_path)
    assert 60 in [v for _, v in parsed["gprs"]]


@live
def test_call_dag(tmp_path):
    prog, _ = prog_call_dag()
    _, parsed, _ = run_both(prog, "dag", tmp_path)
    assert _cells(parsed["regions"][0]["data"])[0] == 111


@live
def test_loop_with_call(tmp_path):
    prog, _ = prog_loop_with_call()
    _, parsed, _ = run_both(prog, "loopcall", tmp_path)
    assert _cells(parsed["regions"][0]["data"])[0] == 4


@live
def test_crossing(tmp_path):
    prog, _ = prog_crossing()
    _, parsed, _ = run_both(prog, "cross", tmp_path)
    regs = [v for v, _ in parsed["gprs"]]
    assert any(19 <= v <= 26 for v in regs), "value live across a call must land in a callee-saved register"
    assert 19 in [val for _, val in parsed["gprs"]]


@live
def test_dead_values(tmp_path):
    prog, _ = prog_dead_values()
    _, parsed, _ = run_both(prog, "dead", tmp_path)
    assert 42 in [v for _, v in parsed["gprs"]]


@live
def test_determinism_native_repeat(tmp_path):
    prog, _ = prog_call_dag()
    elf, _ = build(prog, str(tmp_path), "detok")
    outs = {NativeEngine(timeout_s=2.0).run(elf).stdout for _ in range(8)}
    assert len(outs) == 1


@live
def test_specificity_distinct_programs(tmp_path):
    p1, _ = prog_alu()
    p2, _ = prog_memory()
    s1, _, _ = run_both(p1, "spec1", tmp_path)
    s2, _, _ = run_both(p2, "spec2", tmp_path)
    assert s1 != s2


def test_liveness_cap_build_fail():
    b = builder(seed_id=11)
    consts = [b.const(i + 1) for i in range(30)]
    adds = [b.add(out(consts[2 * k]), out(consts[2 * k + 1])) for k in range(15)]
    prog = b.program(main=consts + adds)
    assert validate(prog).ok
    with pytest.raises(BuildFail) as excinfo:
        lift(prog)
    assert excinfo.value.reason == FailReason.LIVENESS_CAP


def test_lift_is_pure_python_without_toolchain():
    prog, _ = prog_leaf_func()
    result = lift(prog)
    assert result.asm.startswith(".text")
    assert result.snapshot_len > 0

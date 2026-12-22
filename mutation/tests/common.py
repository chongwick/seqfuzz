from __future__ import annotations

from nodes import Builder, CondCode, collect_nodes, out, to_dict, validate


def rich_program():
    b = Builder(seed_id=11)
    mem = b.memregion(64)

    def inner_body(p):
        s = b.add(p[0], p[1])
        ld = b.load(out(s), mem)
        x = b.eor(out(ld), p[0])
        return [s, ld, x, b.ret([out(x)])]

    inner = b.func(2, 1, inner_body)

    def outer_body(p):
        m = b.mul(p[0], p[0])
        call = b.call(inner, [out(m), p[0]])
        return [m, call, b.ret([out(call)])]

    outer = b.func(1, 1, outer_body)

    c0 = b.const(3)
    c1 = b.const(5)
    add = b.add(out(c0), out(c1))
    st = b.store(out(c0), out(add), mem)
    ld = b.load(out(c1), mem)
    mov = b.mov(out(ld))
    lsl = b.lsl(out(mov), out(c0))
    cmp = b.cmp(out(add), out(lsl))
    subs = b.subs(out(add), out(c1))
    call = b.call(outer, [out(add)])

    then_const = b.const(9)
    then_add = b.add(out(then_const), out(call))
    then_cmp = b.cmp(out(then_add), out(c0))
    nested = b.if_(out(then_cmp), CondCode.LT, [b.sub(out(then_add), out(c1))])
    if_sub = b.if_(out(cmp), CondCode.EQ, [then_const, then_add, then_cmp, nested])
    else_sub = b.else_(if_sub, [b.neg(out(add))])

    body_add = b.add(out(add), out(subs))
    loop = b.loop(3, [body_add, b.store(out(body_add), out(add), mem)])
    tail = b.orr(out(add), out(call))

    return b.program(
        main=[c0, c1, add, st, ld, mov, lsl, cmp, subs, call, if_sub, else_sub, loop, tail],
        memregions=[mem],
        funcs=[inner, outer],
    )


def nids(program):
    return {n.nid for n in collect_nodes(program)}


def vids(program):
    return {v.vid for n in collect_nodes(program) for v in n.defines}


def node_dicts(program):
    return {
        n.nid: (n.op, tuple(n.data_deps), tuple(n.struct_deps), tuple((v.vid, v.type) for v in n.defines), dict(n.attrs))
        for n in collect_nodes(program)
    }


def changed_nids(before, after):
    a, b = node_dicts(before), node_dicts(after)
    return {nid for nid in a.keys() | b.keys() if a.get(nid) != b.get(nid)}


def snapshot(program):
    return repr(to_dict(program))


def assert_valid(program):
    result = validate(program)
    assert result.ok, result.reason + ": " + result.detail

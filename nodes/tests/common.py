from __future__ import annotations

from nodes.build import Builder, out
from nodes.model import CondCode, DataOp, Provenance


def full_program():
    b = Builder(seed_id=7)

    mem = b.memregion(64)

    c0 = b.const(0)
    c1 = b.const(1)
    c7 = b.const(7)

    add = b.add(out(c0), out(c1))
    sub = b.sub(out(add), out(c0))
    andn = b.and_(out(add), out(sub))
    orn = b.orr(out(add), out(sub))
    eorn = b.eor(out(add), out(sub))
    mul = b.mul(out(add), out(sub))
    lsl = b.lsl(out(add), out(c1))
    lsr = b.lsr(out(add), out(c1))
    mov = b.mov(out(add))
    neg = b.neg(out(add))
    mvn = b.mvn(out(add))

    st = b.store(out(c0), out(add), mem)
    ld = b.load(out(c0), mem)

    cmp = b.cmp(out(add), out(sub))
    subs = b.subs(out(add), out(sub))
    adds = b.adds(out(add), out(sub))

    if_body = [b.add(out(add), out(sub))]
    if_sub = b.if_(out(cmp), CondCode.EQ, if_body)
    else_sub = b.else_(if_sub, [b.sub(out(add), out(sub))])

    loop_sub = b.loop(3, [b.add(out(add), out(sub))])

    def fbody(params):
        fa = b.add(params[0], params[1])
        r = b.ret([out(fa)])
        return [fa, r]

    f = b.func(2, 1, fbody)
    call = b.call(f, [out(c0), out(c1)])

    c0.prov = Provenance(seed_id=7, origin_node_id=c0.nid)

    main = [
        c0, c1, c7,
        add, sub, andn, orn, eorn, mul, lsl, lsr, mov, neg, mvn,
        st, ld, cmp, subs, adds,
        if_sub, else_sub, loop_sub,
        call,
    ]
    return b.program(main=main, memregions=[mem], funcs=[f], entry_meta={"name": "seq_main", "v": 1})

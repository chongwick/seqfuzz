from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence

from . import optable
from .model import (
    DEFAULT_INSTR_BUDGET,
    MAX_TRIPS,
    AnyOp,
    CondCode,
    ControlOp,
    DataOp,
    Node,
    NodeKind,
    Program,
    Provenance,
    StructOp,
    Subsequence,
    Value,
    ValueType,
)


class Builder:
    def __init__(self, seed_id: Optional[int] = None):
        self._nid = 0
        self._vid = 0
        self._seed_id = seed_id

    def _next_nid(self) -> int:
        self._nid += 1
        return self._nid

    def _next_vid(self) -> int:
        self._vid += 1
        return self._vid

    def _prov(self, origin: Optional[int] = None) -> Provenance:
        return Provenance(seed_id=self._seed_id, origin_node_id=origin)

    def _node(self, op: AnyOp, data_deps=(), struct_deps=(), attrs=None, define_types=None) -> Node:
        nid = self._next_nid()
        spec = optable.OPTABLE[op]
        if define_types is None:
            define_types = spec.defines_types
        defines = [Value(self._next_vid(), t, nid, 0) for t in define_types]
        return Node(
            nid=nid,
            kind=spec.kind,
            op=op,
            data_deps=list(data_deps),
            struct_deps=list(struct_deps),
            defines=defines,
            attrs=dict(attrs) if attrs else {},
            prov=self._prov(nid),
        )

    def const(self, imm: int) -> Node:
        return self._node(DataOp.CONST, attrs={"imm": int(imm)})

    def binop(self, op: DataOp, a: int, b: int) -> Node:
        return self._node(op, data_deps=(a, b))

    def unop(self, op: DataOp, a: int) -> Node:
        return self._node(op, data_deps=(a,))

    def add(self, a: int, b: int) -> Node:
        return self.binop(DataOp.ADD, a, b)

    def sub(self, a: int, b: int) -> Node:
        return self.binop(DataOp.SUB, a, b)

    def and_(self, a: int, b: int) -> Node:
        return self.binop(DataOp.AND, a, b)

    def orr(self, a: int, b: int) -> Node:
        return self.binop(DataOp.ORR, a, b)

    def eor(self, a: int, b: int) -> Node:
        return self.binop(DataOp.EOR, a, b)

    def mul(self, a: int, b: int) -> Node:
        return self.binop(DataOp.MUL, a, b)

    def lsl(self, a: int, b: int) -> Node:
        return self.binop(DataOp.LSL, a, b)

    def lsr(self, a: int, b: int) -> Node:
        return self.binop(DataOp.LSR, a, b)

    def mov(self, a: int) -> Node:
        return self.unop(DataOp.MOV, a)

    def neg(self, a: int) -> Node:
        return self.unop(DataOp.NEG, a)

    def mvn(self, a: int) -> Node:
        return self.unop(DataOp.MVN, a)

    def cmp(self, a: int, b: int) -> Node:
        return self._node(DataOp.CMP, data_deps=(a, b))

    def subs(self, a: int, b: int) -> Node:
        return self._node(DataOp.SUBS, data_deps=(a, b))

    def adds(self, a: int, b: int) -> Node:
        return self._node(DataOp.ADDS, data_deps=(a, b))

    def load(self, idx: int, region: Node) -> Node:
        return self._node(DataOp.LOAD, data_deps=(idx,), struct_deps=(region.nid,))

    def store(self, idx: int, val: int, region: Node) -> Node:
        return self._node(DataOp.STORE, data_deps=(idx, val), struct_deps=(region.nid,))

    def memregion(self, size: int) -> Node:
        return self._node(StructOp.MEMREGION, attrs={"size": int(size), "init": "zero"})

    def if_(self, nzcv: int, cond: CondCode, body: Sequence[Any]) -> Subsequence:
        head = self._node(ControlOp.IF, data_deps=(nzcv,), attrs={"cond_code": cond})
        return Subsequence(head=head, body=list(body))

    def else_(self, if_sub: Subsequence, body: Sequence[Any]) -> Subsequence:
        head = self._node(ControlOp.ELSE, struct_deps=(if_sub.head.nid,))
        return Subsequence(head=head, body=list(body))

    def loop(self, trips: int, body: Sequence[Any]) -> Subsequence:
        clamped = max(0, min(int(trips), MAX_TRIPS))
        head = self._node(ControlOp.COUNTED_LOOP, attrs={"trips": clamped})
        return Subsequence(head=head, body=list(body))

    def func(self, n_params: int, n_returns: int, body_fn: Callable[[List[int]], Sequence[Any]]) -> Subsequence:
        nid = self._next_nid()
        params = [Value(self._next_vid(), ValueType.INT64, nid, 0) for _ in range(n_params)]
        head = Node(
            nid=nid,
            kind=NodeKind.CONTROL,
            op=ControlOp.FUNC,
            data_deps=[],
            struct_deps=[],
            defines=params,
            attrs={"params": n_params, "returns": n_returns},
            prov=self._prov(nid),
        )
        body = list(body_fn([p.vid for p in params]))
        return Subsequence(head=head, body=body)

    def call(self, func_sub: Subsequence, args: Sequence[int], n_returns: Optional[int] = None) -> Node:
        nr = func_sub.head.attrs["returns"] if n_returns is None else n_returns
        nid = self._next_nid()
        rets = [Value(self._next_vid(), ValueType.INT64, nid, 0) for _ in range(nr)]
        return Node(
            nid=nid,
            kind=NodeKind.CONTROL,
            op=ControlOp.CALL,
            data_deps=list(args),
            struct_deps=[func_sub.head.nid],
            defines=rets,
            attrs={},
            prov=self._prov(nid),
        )

    def ret(self, values: Sequence[int]) -> Node:
        return self._node(ControlOp.RETURN, data_deps=tuple(values))

    def program(
        self,
        main: Sequence[Any],
        memregions: Sequence[Node] = (),
        funcs: Sequence[Subsequence] = (),
        budget: int = DEFAULT_INSTR_BUDGET,
        entry_meta: Optional[Dict[str, Any]] = None,
    ) -> Program:
        return Program(
            main=list(main),
            memregions=list(memregions),
            funcs=list(funcs),
            budget=budget,
            entry_meta=dict(entry_meta) if entry_meta else {},
        )


def builder(seed_id: Optional[int] = None) -> Builder:
    return Builder(seed_id=seed_id)


def out(node: Node, index: int = 0) -> int:
    return node.defines[index].vid


def outs(node: Node) -> List[int]:
    return [v.vid for v in node.defines]

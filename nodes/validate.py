from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set

from . import optable
from .model import (
    INT64_MAX,
    INT64_MIN,
    MAX_FUNC_PARAMS,
    MAX_FUNC_RETURNS,
    MAX_TRIPS,
    CondCode,
    ControlOp,
    DataOp,
    Node,
    NodeKind,
    Program,
    StructOp,
    Subsequence,
    Value,
    ValueType,
)


class Reason:
    OK = "OK"
    DUP_NID = "DUP_NID"
    DUP_VID = "DUP_VID"
    DEFINE_OWNER = "DEFINE_OWNER"
    UNKNOWN_OP = "UNKNOWN_OP"
    KIND_MISMATCH = "KIND_MISMATCH"
    NON_CONTROL_HEAD = "NON_CONTROL_HEAD"
    MISPLACED_CONTROL = "MISPLACED_CONTROL"
    BAD_ARITY = "BAD_ARITY"
    BAD_DEFINES = "BAD_DEFINES"
    BAD_ATTRS = "BAD_ATTRS"
    BAD_TRIPS = "BAD_TRIPS"
    BAD_STRUCT_DEP = "BAD_STRUCT_DEP"
    CALL_SIGNATURE = "CALL_SIGNATURE"
    UNRESOLVED_DATA_DEP = "UNRESOLVED_DATA_DEP"
    TYPE_MISMATCH = "TYPE_MISMATCH"
    DATA_CYCLE = "DATA_CYCLE"
    REMAT_PRECONDITION = "REMAT_PRECONDITION"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    CALL_RECURSION = "CALL_RECURSION"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"


@dataclass
class Result:
    ok: bool
    reason: str = Reason.OK
    detail: str = ""

    def __bool__(self) -> bool:
        return self.ok


def _ok() -> Result:
    return Result(True, Reason.OK, "")


def _fail(reason: str, detail: str) -> Result:
    return Result(False, reason, detail)


def _is_pow2(n: int) -> bool:
    return n > 0 and (n & (n - 1)) == 0


def _walk_items(seq):
    for item in seq:
        if isinstance(item, Subsequence):
            yield item.head
            for n in _walk_items(item.body):
                yield n
        else:
            yield item


def collect_nodes(program: Program) -> List[Node]:
    nodes: List[Node] = []
    for n in _walk_items(program.main):
        nodes.append(n)
    for f in program.funcs:
        nodes.append(f.head)
        for n in _walk_items(f.body):
            nodes.append(n)
    for m in program.memregions:
        nodes.append(m)
    return nodes


def compute_scopes(program: Program) -> Dict[int, Set[int]]:
    scopes: Dict[int, Set[int]] = {}

    def walk(seq, seed: Set[int]):
        acc = set(seed)
        for item in seq:
            if isinstance(item, Subsequence):
                head = item.head
                scopes[head.nid] = set(acc)
                if head.op is ControlOp.FUNC:
                    body_seed = {v.vid for v in head.defines}
                else:
                    body_seed = set(acc) | {v.vid for v in head.defines}
                walk(item.body, body_seed)
            else:
                scopes[item.nid] = set(acc)
                acc |= {v.vid for v in item.defines}

    walk(program.main, set())
    for f in program.funcs:
        scopes[f.head.nid] = set()
        walk(f.body, {v.vid for v in f.head.defines})
    for m in program.memregions:
        scopes[m.nid] = set()
    return scopes


def visible_scope(program: Program, nid: int) -> Set[int]:
    return compute_scopes(program).get(nid, set())


def _check_uniqueness(nodes) -> Result:
    seen_nid: Set[int] = set()
    seen_vid: Set[int] = set()
    for n in nodes:
        if n.nid in seen_nid:
            return _fail(Reason.DUP_NID, "duplicate nid " + str(n.nid))
        seen_nid.add(n.nid)
    for n in nodes:
        for v in n.defines:
            if v.vid in seen_vid:
                return _fail(Reason.DUP_VID, "duplicate vid " + str(v.vid))
            seen_vid.add(v.vid)
            if v.def_node != n.nid:
                return _fail(
                    Reason.DEFINE_OWNER,
                    "vid " + str(v.vid) + " def_node " + str(v.def_node) + " != " + str(n.nid),
                )
    return _ok()


def _check_attrs(n: Node) -> Result:
    op = n.op
    if op is DataOp.CONST:
        imm = n.attrs.get("imm")
        if not isinstance(imm, int) or isinstance(imm, bool):
            return _fail(Reason.BAD_ATTRS, "CONST imm not int")
        if imm < INT64_MIN or imm > INT64_MAX:
            return _fail(Reason.BAD_ATTRS, "CONST imm out of i64 range")
    elif op is StructOp.MEMREGION:
        size = n.attrs.get("size")
        if not isinstance(size, int) or isinstance(size, bool):
            return _fail(Reason.BAD_ATTRS, "MEMREGION size not int")
        if size <= 0 or size % 8 != 0 or not _is_pow2(size >> 3):
            return _fail(Reason.BAD_ATTRS, "MEMREGION size not pow2 multiple of 8")
        if n.attrs.get("init") != "zero":
            return _fail(Reason.BAD_ATTRS, "MEMREGION init must be zero")
    elif op is ControlOp.IF:
        if not isinstance(n.attrs.get("cond_code"), CondCode):
            return _fail(Reason.BAD_ATTRS, "IF cond_code not CondCode")
    elif op is ControlOp.COUNTED_LOOP:
        trips = n.attrs.get("trips")
        if not isinstance(trips, int) or isinstance(trips, bool):
            return _fail(Reason.BAD_ATTRS, "loop trips not int")
        if trips < 0 or trips > MAX_TRIPS:
            return _fail(Reason.BAD_TRIPS, "loop trips out of [0,MAX_TRIPS]")
    elif op is ControlOp.FUNC:
        p = n.attrs.get("params")
        r = n.attrs.get("returns")
        if not isinstance(p, int) or not isinstance(r, int):
            return _fail(Reason.BAD_ATTRS, "FUNC params/returns not int")
        if p < 0 or p > MAX_FUNC_PARAMS:
            return _fail(Reason.BAD_ATTRS, "FUNC params out of range")
        if r < 0 or r > MAX_FUNC_RETURNS:
            return _fail(Reason.BAD_ATTRS, "FUNC returns out of range")
        if len(n.defines) != p:
            return _fail(Reason.BAD_DEFINES, "FUNC defines count != params")
    return _ok()


def _check_node_shape(n: Node, node_index) -> Result:
    if n.op not in optable.OPTABLE:
        return _fail(Reason.UNKNOWN_OP, "unknown op " + repr(n.op))
    spec = optable.OPTABLE[n.op]
    if n.kind is not spec.kind:
        return _fail(Reason.KIND_MISMATCH, "node " + str(n.nid) + " kind != optable kind")

    if spec.variadic_operands is None:
        if len(n.data_deps) != len(spec.operand_types):
            return _fail(Reason.BAD_ARITY, "node " + str(n.nid) + " operand arity")

    if spec.variadic_defines is None:
        if len(n.defines) != len(spec.defines_types):
            return _fail(Reason.BAD_DEFINES, "node " + str(n.nid) + " defines arity")
        for v, t in zip(n.defines, spec.defines_types):
            if v.type is not t:
                return _fail(Reason.BAD_DEFINES, "node " + str(n.nid) + " define type")
    else:
        if n.op is ControlOp.CALL and len(n.defines) > MAX_FUNC_RETURNS:
            return _fail(Reason.BAD_DEFINES, "CALL returns out of range")
        for v in n.defines:
            if v.type is not spec.variadic_defines:
                return _fail(Reason.BAD_DEFINES, "node " + str(n.nid) + " variadic define type")

    r = _check_attrs(n)
    if not r.ok:
        return r

    if spec.struct_dep_target is not None:
        found = False
        for sd in n.struct_deps:
            tgt = node_index.get(sd)
            if tgt is not None and tgt.op is spec.struct_dep_target:
                found = True
                break
        if not found:
            return _fail(
                Reason.BAD_STRUCT_DEP,
                "node " + str(n.nid) + " missing struct_dep -> " + spec.struct_dep_target.name,
            )

    for sd in n.struct_deps:
        if sd not in node_index:
            return _fail(Reason.BAD_STRUCT_DEP, "node " + str(n.nid) + " struct_dep " + str(sd) + " unresolved")

    return _ok()


def _check_placement(program: Program) -> Result:
    def walk(seq):
        for item in seq:
            if isinstance(item, Subsequence):
                head = item.head
                if head.kind is not NodeKind.CONTROL:
                    return _fail(Reason.NON_CONTROL_HEAD, "head nid " + str(head.nid) + " is not control")
                if not optable.has_body(head.op):
                    return _fail(Reason.NON_CONTROL_HEAD, "head op " + head.op.name + " has no body")
                r = walk(item.body)
                if not r.ok:
                    return r
            else:
                if isinstance(item.op, ControlOp) and optable.has_body(item.op):
                    return _fail(Reason.MISPLACED_CONTROL, "node " + str(item.nid) + " needs a body subsequence")
        return _ok()

    r = walk(program.main)
    if not r.ok:
        return r
    for f in program.funcs:
        if f.head.op is not ControlOp.FUNC:
            return _fail(Reason.NON_CONTROL_HEAD, "funcs head must be FUNC")
        r = walk(f.body)
        if not r.ok:
            return r
    return _ok()


def _check_call_signature(program: Program, nodes, node_index) -> Result:
    for n in nodes:
        if n.op is ControlOp.CALL:
            tgt = _call_target(n, node_index)
            if tgt is None:
                continue
            fn = node_index[tgt]
            params = fn.attrs.get("params", 0)
            returns = fn.attrs.get("returns", 0)
            if len(n.data_deps) != params:
                return _fail(
                    Reason.CALL_SIGNATURE,
                    "CALL " + str(n.nid) + " passes " + str(len(n.data_deps)) + " args, FUNC expects " + str(params),
                )
            if len(n.defines) != returns:
                return _fail(
                    Reason.CALL_SIGNATURE,
                    "CALL " + str(n.nid) + " defines " + str(len(n.defines)) + " returns, FUNC yields " + str(returns),
                )
    for f in program.funcs:
        returns = f.head.attrs.get("returns", 0)
        for n in _walk_items(f.body):
            if n.op is ControlOp.RETURN and len(n.data_deps) != returns:
                return _fail(
                    Reason.CALL_SIGNATURE,
                    "RETURN " + str(n.nid) + " yields " + str(len(n.data_deps)) + ", FUNC expects " + str(returns),
                )
    return _ok()


def _check_resolvable(nodes, value_index) -> Result:
    for n in nodes:
        for vid in n.data_deps:
            if vid not in value_index:
                return _fail(Reason.UNRESOLVED_DATA_DEP, "node " + str(n.nid) + " dep vid " + str(vid))
    return _ok()


def _check_types(nodes, value_index) -> Result:
    for n in nodes:
        spec = optable.OPTABLE[n.op]
        if spec.variadic_operands is None:
            for vid, t in zip(n.data_deps, spec.operand_types):
                if value_index[vid].type is not t:
                    return _fail(
                        Reason.TYPE_MISMATCH,
                        "node " + str(n.nid) + " operand vid " + str(vid) + " expected " + t.name,
                    )
        else:
            for vid in n.data_deps:
                if value_index[vid].type is not spec.variadic_operands:
                    return _fail(
                        Reason.TYPE_MISMATCH,
                        "node " + str(n.nid) + " operand vid " + str(vid) + " expected " + spec.variadic_operands.name,
                    )
    return _ok()


def _check_cycle(nodes, value_index) -> Result:
    WHITE, GREY, BLACK = 0, 1, 2
    color: Dict[int, int] = {n.nid: WHITE for n in nodes}
    adj: Dict[int, List[int]] = {}
    for n in nodes:
        outs = []
        for vid in n.data_deps:
            src = value_index.get(vid)
            if src is not None:
                outs.append(src.def_node)
        adj[n.nid] = outs

    def dfs(start) -> Optional[int]:
        stack = [(start, iter(adj.get(start, [])))]
        color[start] = GREY
        while stack:
            node, it = stack[-1]
            advanced = False
            for nxt in it:
                c = color.get(nxt, BLACK)
                if c == GREY:
                    return nxt
                if c == WHITE:
                    color[nxt] = GREY
                    stack.append((nxt, iter(adj.get(nxt, []))))
                    advanced = True
                    break
            if not advanced:
                color[node] = BLACK
                stack.pop()
        return None

    for n in nodes:
        if color[n.nid] == WHITE:
            hit = dfs(n.nid)
            if hit is not None:
                return _fail(Reason.DATA_CYCLE, "data cycle at nid " + str(hit))
    return _ok()


def _check_remat(nodes, node_index, value_index, scopes) -> Result:
    for n in nodes:
        if n.op is not ControlOp.IF:
            continue
        if len(n.data_deps) != 1:
            continue
        nzcv = n.data_deps[0]
        pv = value_index.get(nzcv)
        if pv is None:
            continue
        producer = node_index.get(pv.def_node)
        if producer is None:
            continue
        scope = scopes.get(n.nid, set())
        for operand in producer.data_deps:
            if operand not in scope:
                return _fail(
                    Reason.REMAT_PRECONDITION,
                    "IF " + str(n.nid) + " producer operand vid " + str(operand) + " not in visible_scope",
                )
    return _ok()


def _check_scope(nodes, scopes) -> Result:
    for n in nodes:
        scope = scopes.get(n.nid, set())
        for vid in n.data_deps:
            if vid not in scope:
                return _fail(
                    Reason.OUT_OF_SCOPE,
                    "node " + str(n.nid) + " uses vid " + str(vid) + " out of visible_scope",
                )
    return _ok()


def _call_target(node: Node, node_index) -> Optional[int]:
    for sd in node.struct_deps:
        t = node_index.get(sd)
        if t is not None and t.op is ControlOp.FUNC:
            return sd
    return None


def _check_call_dag(program: Program, node_index) -> Result:
    funcs_by_nid = {f.head.nid: f for f in program.funcs}
    adj: Dict[int, List[int]] = {}
    for fid, f in funcs_by_nid.items():
        outs = []
        for n in _walk_items(f.body):
            if n.op is ControlOp.CALL:
                tgt = _call_target(n, node_index)
                if tgt is not None:
                    outs.append(tgt)
        adj[fid] = outs

    WHITE, GREY, BLACK = 0, 1, 2
    color = {fid: WHITE for fid in funcs_by_nid}

    def dfs(start) -> Optional[int]:
        stack = [(start, iter(adj.get(start, [])))]
        color[start] = GREY
        while stack:
            node, it = stack[-1]
            advanced = False
            for nxt in it:
                if nxt not in color:
                    continue
                c = color[nxt]
                if c == GREY:
                    return nxt
                if c == WHITE:
                    color[nxt] = GREY
                    stack.append((nxt, iter(adj.get(nxt, []))))
                    advanced = True
                    break
            if not advanced:
                color[node] = BLACK
                stack.pop()
        return None

    for fid in funcs_by_nid:
        if color[fid] == WHITE:
            hit = dfs(fid)
            if hit is not None:
                return _fail(Reason.CALL_RECURSION, "call cycle at func nid " + str(hit))
    return _ok()


def _budget_cost(program: Program, node_index) -> int:
    funcs_by_nid = {f.head.nid: f for f in program.funcs}

    def cost(seq, factor, visiting) -> int:
        total = 0
        for item in seq:
            if isinstance(item, Subsequence):
                head = item.head
                total += factor
                if head.op is ControlOp.COUNTED_LOOP:
                    total += cost(item.body, factor * int(head.attrs.get("trips", 0)), visiting)
                else:
                    total += cost(item.body, factor, visiting)
            else:
                total += factor
                if item.op is ControlOp.CALL:
                    tgt = _call_target(item, node_index)
                    if tgt is not None and tgt in funcs_by_nid and tgt not in visiting:
                        total += factor * cost(funcs_by_nid[tgt].body, 1, visiting | {tgt})
        return total

    return cost(program.main, 1, frozenset())


def _check_budget(program: Program, node_index) -> Result:
    c = _budget_cost(program, node_index)
    if c > program.budget:
        return _fail(Reason.BUDGET_EXCEEDED, "cost " + str(c) + " > budget " + str(program.budget))
    return _ok()


def validate(program: Program) -> Result:
    nodes = collect_nodes(program)

    r = _check_uniqueness(nodes)
    if not r.ok:
        return r

    node_index = {n.nid: n for n in nodes}
    value_index: Dict[int, Value] = {}
    for n in nodes:
        for v in n.defines:
            value_index[v.vid] = v

    for n in nodes:
        r = _check_node_shape(n, node_index)
        if not r.ok:
            return r

    r = _check_placement(program)
    if not r.ok:
        return r

    r = _check_call_signature(program, nodes, node_index)
    if not r.ok:
        return r

    r = _check_resolvable(nodes, value_index)
    if not r.ok:
        return r

    r = _check_types(nodes, value_index)
    if not r.ok:
        return r

    r = _check_cycle(nodes, value_index)
    if not r.ok:
        return r

    scopes = compute_scopes(program)

    r = _check_remat(nodes, node_index, value_index, scopes)
    if not r.ok:
        return r

    r = _check_scope(nodes, scopes)
    if not r.ok:
        return r

    r = _check_call_dag(program, node_index)
    if not r.ok:
        return r

    r = _check_budget(program, node_index)
    if not r.ok:
        return r

    return _ok()

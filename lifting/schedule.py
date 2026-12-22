from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from nodes import ControlOp, DataOp, Node, Subsequence, ValueType

from .errors import LiftError

PARAM = "param"
DATA = "data"
CALL = "call"
RET = "ret"
IF_BEGIN = "if_begin"
ELSE_SEP = "else_sep"
IF_END = "if_end"
LOOP_BEGIN = "loop_begin"
LOOP_END = "loop_end"


@dataclass
class Step:
    kind: str
    node: Optional[Node]
    defs: Tuple[int, ...]
    uses: Tuple[int, ...]
    producer: Optional[Node]
    trips: int


def _int64_outs(node: Node) -> List[int]:
    return [v.vid for v in node.defines if v.type is ValueType.INT64]


def clamp_trips(trips: int) -> int:
    return max(0, min(int(trips), 4096))


def plan_unit(items, param_vids: List[int], value_def_node: Dict[int, Node]) -> List[Step]:
    steps: List[Step] = []
    visited = set(param_vids)

    for pv in param_vids:
        steps.append(Step(PARAM, None, (pv,), (), None, 0))

    def emit_data(node: Node) -> None:
        outs = _int64_outs(node)
        if outs and outs[0] in visited:
            return
        for dep in node.data_deps:
            if dep not in visited:
                raise LiftError("data_dep vid " + str(dep) + " used before def in node " + str(node.nid))
        steps.append(Step(DATA, node, tuple(outs), tuple(node.data_deps), None, 0))
        for v in outs:
            visited.add(v)

    def walk(seq) -> None:
        i = 0
        n = len(seq)
        while i < n:
            item = seq[i]
            if isinstance(item, Subsequence):
                head = item.head
                if head.op is ControlOp.IF:
                    else_sub = None
                    if (
                        i + 1 < n
                        and isinstance(seq[i + 1], Subsequence)
                        and seq[i + 1].head.op is ControlOp.ELSE
                        and head.nid in seq[i + 1].head.struct_deps
                    ):
                        else_sub = seq[i + 1]
                        i += 1
                    producer = value_def_node[head.data_deps[0]]
                    steps.append(Step(IF_BEGIN, head, (), tuple(producer.data_deps), producer, 0))
                    walk(item.body)
                    steps.append(Step(ELSE_SEP, head, (), (), None, 0))
                    if else_sub is not None:
                        walk(else_sub.body)
                    steps.append(Step(IF_END, head, (), (), None, 0))
                elif head.op is ControlOp.COUNTED_LOOP:
                    trips = clamp_trips(head.attrs.get("trips", 0))
                    steps.append(Step(LOOP_BEGIN, head, (), (), None, trips))
                    walk(item.body)
                    steps.append(Step(LOOP_END, head, (), (), None, trips))
                else:
                    raise LiftError("unexpected subsequence head op " + str(head.op))
            else:
                node = item
                if isinstance(node.op, DataOp):
                    if node.op is DataOp.CMP:
                        pass
                    else:
                        emit_data(node)
                elif node.op is ControlOp.CALL:
                    outs = _int64_outs(node)
                    steps.append(Step(CALL, node, tuple(outs), tuple(node.data_deps), None, 0))
                    for v in outs:
                        visited.add(v)
                elif node.op is ControlOp.RETURN:
                    steps.append(Step(RET, node, (), tuple(node.data_deps), None, 0))
                else:
                    raise LiftError("unexpected bare node op " + str(node.op))
            i += 1

    walk(items)
    return steps

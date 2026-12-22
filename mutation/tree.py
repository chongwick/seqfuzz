from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from nodes import ControlOp, Program, Subsequence


@dataclass
class Slot:
    item: Any
    node: Any
    container: list
    func: Optional[int]
    order: int
    ancestors: Tuple[int, ...]


def subtree(item):
    if isinstance(item, Subsequence):
        yield item.head
        for child in item.body:
            yield from subtree(child)
    else:
        yield item


def index(program: Program) -> Dict[int, Slot]:
    slots: Dict[int, Slot] = {}

    def add(item, container, func, ancestors):
        node = item.head if isinstance(item, Subsequence) else item
        slots[node.nid] = Slot(item, node, container, func, len(slots), ancestors)
        if isinstance(item, Subsequence):
            inner = node.nid if node.op is ControlOp.FUNC else func
            for child in item.body:
                add(child, item.body, inner, ancestors + (node.nid,))

    for region in program.memregions:
        add(region, program.memregions, None, ())
    for func in program.funcs:
        add(func, program.funcs, None, ())
    for item in program.main:
        add(item, program.main, None, ())
    return slots


def value_index(slots: Dict[int, Slot]) -> Dict[int, Any]:
    return {v.vid: v for slot in slots.values() for v in slot.node.defines}


def position(container: List[Any], item: Any) -> int:
    for i, other in enumerate(container):
        if other is item:
            return i
    raise ValueError("item not in container")

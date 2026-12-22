from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, Iterable, List, Optional, Union

from nodes import ControlOp, Node, Program, Provenance, StructOp, Subsequence, Value

from .ids import IdCounter
from .tree import Slot, index, subtree, value_index


@dataclass
class Cone:
    items: List[Any]
    memregions: List[Node]
    funcs: List[Subsequence]
    nid_map: Dict[int, int]
    vid_map: Dict[int, int]
    external: FrozenSet[int]


def cone(
    program: Program,
    roots: Union[int, Iterable[int]],
    counter: Optional[IdCounter] = None,
    keep: Iterable[int] = (),
) -> Cone:
    counter = counter or IdCounter.from_program(program)
    slots = index(program)
    values = value_index(slots)
    keep = frozenset(keep)
    units: Dict[int, Slot] = {}
    covered: set = set()
    external: set = set()
    pending = [roots] if isinstance(roots, int) else list(roots)

    while pending:
        nid = pending.pop()
        if nid in covered:
            continue
        slot = slots[nid]
        units[nid] = slot
        members = list(subtree(slot.item))
        covered.update(n.nid for n in members)
        for node in members:
            pending.extend(node.struct_deps)
            for vid in node.data_deps:
                producer = slots[values[vid].def_node].node
                if vid in keep:
                    external.add(vid)
                elif producer.op is ControlOp.FUNC:
                    if producer.nid not in slot.ancestors:
                        continue
                    external.add(vid)
                else:
                    pending.append(producer.nid)

    tops = sorted(
        (s for s in units.values() if not any(a in units for a in s.ancestors)),
        key=lambda s: s.order,
    )

    nid_map: Dict[int, int] = {}
    vid_map: Dict[int, int] = {}
    for top in tops:
        for node in subtree(top.item):
            nid_map[node.nid] = counter.nid()
            for value in node.defines:
                vid_map[value.vid] = counter.vid()

    def clone_node(node: Node) -> Node:
        nid = nid_map[node.nid]
        return Node(
            nid=nid,
            kind=node.kind,
            op=node.op,
            data_deps=[vid_map.get(v, v) for v in node.data_deps],
            struct_deps=[nid_map[s] for s in node.struct_deps],
            defines=[Value(vid_map[v.vid], v.type, nid, 0) for v in node.defines],
            attrs=copy.deepcopy(node.attrs),
            prov=Provenance(seed_id=node.prov.seed_id, origin_node_id=node.nid),
        )

    def clone(item):
        if isinstance(item, Subsequence):
            return Subsequence(head=clone_node(item.head), body=[clone(c) for c in item.body])
        return clone_node(item)

    result = Cone([], [], [], nid_map, vid_map, frozenset(external - vid_map.keys()))
    for top in tops:
        copied = clone(top.item)
        if top.node.op is StructOp.MEMREGION:
            result.memregions.append(copied)
        elif top.node.op is ControlOp.FUNC:
            result.funcs.append(copied)
        else:
            result.items.append(copied)
    return result

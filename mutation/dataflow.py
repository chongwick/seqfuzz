from __future__ import annotations

import copy
from typing import List, Optional

from nodes import (
    INT64_MAX,
    INT64_MIN,
    DataOp,
    Node,
    Program,
    Value,
    defines_types,
    swap_set,
    visible_scope,
)

from .ids import IdCounter
from .lineage import Lineage, Mutant, checked
from .tree import index, value_index

OPERATOR = "operator"
OPERAND = "operand"
CONST = "const"

EDGE_VALUES = (0, 1, -1, INT64_MIN, INT64_MAX)


def _used_vids(slots) -> set:
    return {vid for s in slots.values() for vid in s.node.data_deps}


def _operator_targets(node: Node, used: set) -> List[DataOp]:
    targets = []
    for op in sorted(swap_set(node.op), key=lambda o: o.value):
        if op is node.op:
            continue
        kept = defines_types(op)
        if all(v.type in kept or v.vid not in used for v in node.defines):
            targets.append(op)
    return targets


def replace_operator(program: Program, rng) -> Optional[Mutant]:
    mutant = copy.deepcopy(program)
    slots = index(mutant)
    used = _used_vids(slots)
    candidates = [(s.node, t) for s in slots.values() if (t := _operator_targets(s.node, used))]
    if not candidates:
        return None
    node, targets = rng.choice(candidates)
    old_op, new_op = node.op, rng.choice(targets)
    counter = IdCounter.from_program(mutant)
    existing = {v.type: v for v in node.defines}
    dropped = [v.vid for v in node.defines if v.type not in defines_types(new_op)]
    defines = [existing.get(t) or Value(counter.vid(), t, node.nid, 0) for t in defines_types(new_op)]
    added = [v.vid for v in defines if v.type not in existing]
    node.op = new_op
    node.defines = defines
    return checked(
        mutant,
        Lineage(
            OPERATOR,
            (node.nid,),
            tuple(added + dropped),
            {"old_op": old_op.name, "new_op": new_op.name, "added_vids": added, "dropped_vids": dropped},
        ),
    )


def operand_alternatives(program: Program, nid: int, operand: int) -> List[int]:
    slots = index(program)
    values = value_index(slots)
    current = slots[nid].node.data_deps[operand]
    wanted = values[current].type
    return sorted(v for v in visible_scope(program, nid) if v != current and values[v].type is wanted)


def replace_operand(program: Program, rng) -> Optional[Mutant]:
    mutant = copy.deepcopy(program)
    slots = index(mutant)
    sites = [(s.node, i) for s in slots.values() for i in range(len(s.node.data_deps))]
    rng.shuffle(sites)
    for node, i in sites:
        alternatives = operand_alternatives(mutant, node.nid, i)
        if not alternatives:
            continue
        old_vid, new_vid = node.data_deps[i], rng.choice(alternatives)
        node.data_deps[i] = new_vid
        return checked(
            mutant,
            Lineage(OPERAND, (node.nid,), (old_vid, new_vid), {"operand": i, "old_vid": old_vid, "new_vid": new_vid}),
        )
    return None


def replace_const(program: Program, rng) -> Optional[Mutant]:
    mutant = copy.deepcopy(program)
    consts = [s.node for s in index(mutant).values() if s.node.op is DataOp.CONST]
    if not consts:
        return None
    node = rng.choice(consts)
    old = node.attrs["imm"]
    new = rng.choice([v for v in EDGE_VALUES if v != old])
    node.attrs["imm"] = new
    return checked(mutant, Lineage(CONST, (node.nid,), (node.defines[0].vid,), {"old_imm": old, "new_imm": new}))

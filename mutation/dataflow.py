from collections import namedtuple

from nodes.ops import same_arity

LOOPS = ("While", "DoWhile", "For")
CLOSURES = ("Closure", "Block")
SILENT = ("Param", "Spread", "Print", "Unset", "Destructure")
PICKS = 16

Source = namedtuple("Source", "index program")
Imported = namedtuple("Imported", "nodes slots source own")


def bring(program, source):
    own = source.index is None
    origin = program.clone() if own else source.program
    remap = program.absorb(origin)
    return Imported(remap["nodes"], remap["slots"], origin, own)


def replaceable_slots(program):
    found = []
    for nid in sorted(program.nodes):
        node = program.nodes[nid]
        if node.KIND in LOOPS:
            continue
        for index in range(len(node.operands)):
            if node.KIND == "NativeHint" and index == 0:
                continue
            if node.attrs.get("block") and index == len(node.operands) - 1:
                continue
            found.append((nid, index))
    return found


def value_candidates(program):
    return [n.nid for n in program.value_nodes() if n.KIND not in SILENT]


def point_slot(program, slot, source, candidates, rng):
    if source.index is not None:
        picked = rng.choice(candidates)
        program.slots[slot] = bring(program, source).nodes[picked]
        return picked
    for _ in range(PICKS):
        picked = rng.choice(candidates)
        if picked != program.slots[slot] and not program.would_cycle(slot, picked):
            program.slots[slot] = picked
            return picked
    return None


def splice_dataflow(program, source, rng, config):
    slots = replaceable_slots(program)
    candidates = value_candidates(source.program)
    if not slots or not candidates:
        return None
    nid, index = rng.choice(slots)
    node = program.nodes[nid]
    picked = point_slot(program, node.operands[index], source, candidates, rng)
    if picked is None:
        return None
    return {"nid": nid, "kind": node.KIND, "operand": index, "value": picked,
            "value_kind": source.program.nodes[picked].KIND}


def replace_operator(program, source, rng, config):
    found = [n for n in sorted(program.nodes)
             if "op" in program.nodes[n].ATTRS and program.nodes[n].attrs["op"] is not None]
    if not found:
        return None
    node = program.nodes[rng.choice(found)]
    compound = node.KIND not in ("BinaryOp", "UnaryOp", "UpdateOp")
    old = node.attrs["op"]
    node.attrs["op"] = rng.choice(same_arity(old, compound=compound))
    return {"nid": node.nid, "kind": node.KIND, "from": old, "to": node.attrs["op"]}


def swap_operands(program, source, rng, config):
    groups = {}
    for nid, index in replaceable_slots(program):
        groups.setdefault(nid, []).append(index)
    pairs = []
    for nid, indexes in groups.items():
        feeds = program.operand_nids(program.nodes[nid])
        pairs.extend((nid, a, b) for a, b in zip(indexes, indexes[1:]) if feeds[a] != feeds[b])
    if not pairs:
        return None
    nid, first, second = rng.choice(pairs)
    node = program.nodes[nid]
    left, right = node.operands[first], node.operands[second]
    program.slots[left], program.slots[right] = program.slots[right], program.slots[left]
    return {"nid": nid, "kind": node.KIND, "operands": [first, second]}

from __future__ import annotations

import copy
from typing import Optional

from nodes import NodeKind, Program, visible_scope

from .cone import cone
from .lineage import Lineage, Mutant, checked
from .tree import index, position, value_index

SPLICE = "splice"


def splice_at(program: Program, use_nid: int, operand: int, donor_nid: int) -> Optional[Mutant]:
    mutant = copy.deepcopy(program)
    slots = index(mutant)
    values = value_index(slots)
    use = slots[use_nid]
    donor = slots[donor_nid].node
    old_vid = use.node.data_deps[operand]
    wanted = values[old_vid].type
    source = next((v.vid for v in donor.defines if v.type is wanted), None)
    if donor.kind is not NodeKind.DATA or donor_nid == use_nid or source is None or source == old_vid:
        return None

    copied = cone(mutant, donor_nid)
    if not copied.external <= visible_scope(mutant, use_nid):
        return None

    new_vid = copied.vid_map[source]
    use.node.data_deps[operand] = new_vid
    at = position(use.container, use.item)
    use.container[at:at] = copied.items
    mutant.memregions.extend(copied.memregions)
    mutant.funcs.extend(copied.funcs)

    return checked(
        mutant,
        Lineage(
            SPLICE,
            (use_nid,) + tuple(sorted(copied.nid_map.values())),
            (old_vid,) + tuple(sorted(copied.vid_map.values())),
            {
                "operand": operand,
                "donor_nid": donor_nid,
                "old_vid": old_vid,
                "new_vid": new_vid,
                "nid_map": dict(copied.nid_map),
                "vid_map": dict(copied.vid_map),
            },
        ),
    )


def splice(program: Program, rng, max_attempts: int = 16) -> Optional[Mutant]:
    slots = index(program)
    values = value_index(slots)
    donors = [s.node for s in slots.values() if s.node.kind is NodeKind.DATA]
    candidates = []
    for slot in slots.values():
        for i, vid in enumerate(slot.node.data_deps):
            wanted = values[vid].type
            for donor in donors:
                if donor.nid != slot.node.nid and any(v.type is wanted and v.vid != vid for v in donor.defines):
                    candidates.append((slot.node.nid, i, donor.nid))
    for _ in range(max_attempts if candidates else 0):
        result = splice_at(program, *rng.choice(candidates))
        if result is not None:
            return result
    return None

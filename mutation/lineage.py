from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

from nodes import Program, validate


@dataclass(frozen=True)
class Lineage:
    kind: str
    touched_nids: Tuple[int, ...]
    touched_vids: Tuple[int, ...]
    detail: Dict[str, Any] = field(default_factory=dict)


Mutant = Tuple[Program, Lineage]


def checked(program: Program, lineage: Lineage) -> Optional[Mutant]:
    if not validate(program).ok:
        return None
    return program, lineage

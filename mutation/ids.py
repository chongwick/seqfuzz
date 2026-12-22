from __future__ import annotations

from nodes import Program, collect_nodes


class IdCounter:
    def __init__(self, nid: int = 0, vid: int = 0):
        self._nid = nid
        self._vid = vid

    @classmethod
    def from_program(cls, program: Program) -> "IdCounter":
        nodes = collect_nodes(program)
        return cls(
            max((n.nid for n in nodes), default=0),
            max((v.vid for n in nodes for v in n.defines), default=0),
        )

    def nid(self) -> int:
        self._nid += 1
        return self._nid

    def vid(self) -> int:
        self._vid += 1
        return self._vid

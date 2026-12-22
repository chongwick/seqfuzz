from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from nodes import Program

from .driver import assemble_link
from .emit import ProgramEmitter
from .manifest import StateManifest, plan_snapshot


@dataclass
class LiftResult:
    asm: str
    manifest: StateManifest
    snapshot_len: int


def lift(program: Program) -> LiftResult:
    asm, manifest = ProgramEmitter(program).emit()
    snapshot_len = plan_snapshot(manifest).total_len
    return LiftResult(asm=asm, manifest=manifest, snapshot_len=snapshot_len)


def build(program: Program, workdir: str, name: str = "unit") -> Tuple[str, LiftResult]:
    result = lift(program)
    elf = assemble_link(result.asm, workdir, name)
    return elf, result

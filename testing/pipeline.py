import os
from dataclasses import dataclass, field
from typing import Dict, Optional, Sequence, Tuple

import lifting
import translation
from lifting.manifest import StateManifest
from nodes import Program

from .engines import get_engine
from .runresult import RunResult

DEFAULT_ENGINES = ("native", "qemu")


@dataclass
class RoundTrip:
    name: str
    program: Program
    elf_path: Optional[str] = None
    manifest: Optional[StateManifest] = None
    results: Dict[str, RunResult] = field(default_factory=dict)
    build_failed: bool = False
    reason: Optional[str] = None


def translate_seed(seed_path) -> Program:
    return translation.translate(os.fspath(seed_path))


def lift_and_build(program: Program, workdir, name: str) -> Tuple[str, lifting.LiftResult]:
    return lifting.build(program, os.fspath(workdir), name)


def run_all(elf_path, engines: Sequence[str] = DEFAULT_ENGINES) -> Dict[str, RunResult]:
    return {engine: get_engine(engine).run(elf_path) for engine in engines}


def round_trip(seed_path, workdir) -> RoundTrip:
    name = os.path.splitext(os.path.basename(os.fspath(seed_path)))[0]
    trip = RoundTrip(name=name, program=translate_seed(seed_path))
    try:
        trip.elf_path, lifted = lift_and_build(trip.program, workdir, name)
    except lifting.BuildFail as failure:
        trip.build_failed = True
        trip.reason = str(failure)
        return trip
    trip.manifest = lifted.manifest
    trip.results = run_all(trip.elf_path)
    return trip

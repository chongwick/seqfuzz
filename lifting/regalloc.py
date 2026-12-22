from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Set

from . import isa
from .errors import BuildFail, FailReason
from .schedule import CALL, LOOP_BEGIN, LOOP_END, Step


@dataclass
class AllocResult:
    home: Dict[int, int]
    crossing: Set[int]
    peak: int
    has_call: bool
    max_loop_depth: int
    counter_regs: List[int] = field(default_factory=list)
    callee_saved_homes: List[int] = field(default_factory=list)


def _intervals(steps: List[Step]):
    def_pos: Dict[int, int] = {}
    last_use: Dict[int, int] = {}
    for pos, step in enumerate(steps):
        for v in step.defs:
            def_pos[v] = pos
            last_use.setdefault(v, pos)
        for v in step.uses:
            last_use[v] = max(last_use.get(v, pos), pos)
    for v, d in def_pos.items():
        if last_use[v] < d:
            last_use[v] = d
    return def_pos, last_use


def _loop_regions(steps: List[Step]):
    regions = []
    stack = []
    for pos, step in enumerate(steps):
        if step.kind is LOOP_BEGIN:
            stack.append(pos)
        elif step.kind is LOOP_END:
            begin = stack.pop()
            regions.append((begin, pos))
    return regions


def _extend_loops(def_pos, last_use, regions) -> None:
    changed = True
    while changed:
        changed = False
        for begin, end in regions:
            for v, d in def_pos.items():
                if d < begin and begin <= last_use[v] <= end:
                    if last_use[v] != end:
                        last_use[v] = end
                        changed = True


def _max_loop_depth(steps: List[Step]) -> int:
    depth = 0
    best = 0
    for step in steps:
        if step.kind is LOOP_BEGIN:
            depth += 1
            best = max(best, depth)
        elif step.kind is LOOP_END:
            depth -= 1
    return best


def allocate(steps: List[Step]) -> AllocResult:
    def_pos, last_use = _intervals(steps)
    regions = _loop_regions(steps)
    _extend_loops(def_pos, last_use, regions)

    call_positions = [pos for pos, step in enumerate(steps) if step.kind is CALL]
    crossing: Set[int] = set()
    for v, d in def_pos.items():
        for p in call_positions:
            if d < p < last_use[v]:
                crossing.add(v)
                break

    order = sorted(def_pos.keys(), key=lambda v: (def_pos[v], v))
    active = []
    used: Set[int] = set()
    home: Dict[int, int] = {}
    peak = 0
    for v in order:
        d = def_pos[v]
        survivors = []
        for end, reg in active:
            if end < d:
                used.discard(reg)
            else:
                survivors.append((end, reg))
        active = survivors
        pref = isa.CROSS_PREF if v in crossing else isa.NONCROSS_PREF
        chosen = None
        for reg in pref:
            if reg not in used:
                chosen = reg
                break
        if chosen is None:
            if v in crossing:
                raise BuildFail(
                    FailReason.CALL_CROSSING_PRESSURE,
                    "no callee-saved register free for value live across a call",
                )
            raise BuildFail(FailReason.LIVENESS_CAP, "more than 24 simultaneously-live INT64 values")
        home[v] = chosen
        used.add(chosen)
        active.append((last_use[v], chosen))
        peak = max(peak, len(active))

    if peak > isa.LIVENESS_CAP:
        raise BuildFail(FailReason.LIVENESS_CAP, "peak live " + str(peak) + " exceeds cap")

    max_depth = _max_loop_depth(steps)
    if max_depth > isa.MAX_LOOP_DEPTH:
        raise BuildFail(FailReason.LOOP_NESTING, "loop nesting depth " + str(max_depth) + " exceeds " + str(isa.MAX_LOOP_DEPTH))

    has_call = len(call_positions) > 0
    counter_regs = list(isa.LOOP_COUNTERS[:max_depth])
    callee_saved_homes = sorted({r for r in home.values() if r in isa.CALLEE_SAVED_POOL})

    return AllocResult(
        home=home,
        crossing=crossing,
        peak=peak,
        has_call=has_call,
        max_loop_depth=max_depth,
        counter_regs=counter_regs,
        callee_saved_homes=callee_saved_homes,
    )

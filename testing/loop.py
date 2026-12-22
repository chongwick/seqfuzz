from __future__ import annotations

import os
import random
import re
import tempfile
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple, Union

import lifting
import translation
from mutation import Lineage, mutate
from translation import SeedProgram

from .engines import Engine, get_engine
from .oracle import AGREE, DIVERGENCE_SEVERITY, MALFORMED, Verdict, classify
from .pipeline import lift_and_build
from .runresult import RunResult

BASELINE = "native"
DEFAULT_ENGINES: Tuple[str, ...] = ("native", "qemu")

NO_MUTATION = "NO_MUTATION"
BUILD_FAIL = "BUILD_FAIL"
PROMOTED = "PROMOTED"
FLAKY = "FLAKY"

EngineSpec = Union[str, Engine]


@dataclass(frozen=True)
class Repro:
    seed_name: str
    lineage: Tuple[Lineage, ...]
    verdict: Verdict


@dataclass
class Trial:
    seed_name: str
    lineage: Tuple[Lineage, ...]
    status: str
    verdict: Optional[Verdict] = None
    candidate_kind: Optional[str] = None
    detail: str = ""


@dataclass
class Campaign:
    tried: int = 0
    built: int = 0
    agreed: int = 0
    discarded: int = 0
    diverged: int = 0
    build_fail: int = 0
    malformed: int = 0
    flaky: int = 0
    promoted: List[Repro] = field(default_factory=list)
    trials: List[Trial] = field(default_factory=list)

    def tally_line(self) -> str:
        return (
            f"tried={self.tried} built={self.built} agreed={self.agreed} "
            f"discarded={self.discarded} diverged={self.diverged} "
            f"promoted={len(self.promoted)} "
            f"(build_fail={self.build_fail} malformed={self.malformed} flaky={self.flaky})"
        )


def _resolve_engines(engines: Sequence[EngineSpec]) -> Tuple[Dict[str, Engine], str]:
    resolved: Dict[str, Engine] = {}
    for item in engines:
        engine = get_engine(item) if isinstance(item, str) else item
        resolved[engine.name] = engine
    if BASELINE not in resolved:
        raise ValueError(f"engine set must include a {BASELINE!r} baseline")
    if len(resolved) < 2:
        raise ValueError("engine set needs a baseline and at least one DUT")
    return resolved, BASELINE


def _run_engines(elf_path: str, engine_map: Dict[str, Engine]) -> Dict[str, RunResult]:
    return {name: engine.run(elf_path) for name, engine in engine_map.items()}


def _classify(results: Dict[str, RunResult], baseline: str, manifest) -> Verdict:
    duts = {name: run for name, run in results.items() if name != baseline}
    return classify(results[baseline], duts, manifest)


def _safe_name(seed_name: str) -> str:
    stem = os.path.splitext(os.path.basename(seed_name))[0]
    return re.sub(r"[^0-9A-Za-z_]", "_", stem) or "seed"


def _mutate_chain(program, rng, max_steps: int):
    steps = rng.randint(1, max_steps)
    current = program
    lineage: List[Lineage] = []
    for _ in range(steps):
        result = mutate(current, rng)
        if result is None:
            break
        current, step = result
        lineage.append(step)
    if not lineage:
        return None, ()
    return current, tuple(lineage)


def _is_divergence(kind: str) -> bool:
    return kind in DIVERGENCE_SEVERITY


def _stability(elf_path, engine_map, baseline, manifest, kind: str, n_stability: int) -> bool:
    for _ in range(n_stability):
        verdict = _classify(_run_engines(elf_path, engine_map), baseline, manifest)
        if verdict.kind != kind:
            return False
    return True


def fuzz_once(
    seed_program: SeedProgram,
    rng,
    workdir,
    engines: Sequence[EngineSpec] = DEFAULT_ENGINES,
    n_stability: int = 3,
    max_steps: int = 3,
) -> Trial:
    engine_map, baseline = _resolve_engines(engines)
    program, lineage = _mutate_chain(seed_program.program, rng, max_steps)
    if program is None:
        return Trial(seed_program.name, (), NO_MUTATION)

    try:
        elf_path, lifted = lift_and_build(program, os.fspath(workdir), _safe_name(seed_program.name))
    except lifting.BuildFail as failure:
        return Trial(seed_program.name, lineage, BUILD_FAIL, detail=str(failure))

    verdict = _classify(_run_engines(elf_path, engine_map), baseline, lifted.manifest)
    if verdict.kind == AGREE or verdict.kind == MALFORMED:
        return Trial(seed_program.name, lineage, verdict.kind, verdict)

    if not _is_divergence(verdict.kind):
        return Trial(seed_program.name, lineage, verdict.kind, verdict)

    stable = _stability(elf_path, engine_map, baseline, lifted.manifest, verdict.kind, n_stability)
    status = PROMOTED if stable else FLAKY
    return Trial(seed_program.name, lineage, status, verdict, verdict.kind)


def _record(campaign: Campaign, trial: Trial) -> None:
    campaign.trials.append(trial)
    if trial.status == NO_MUTATION:
        return
    campaign.tried += 1
    if trial.status == BUILD_FAIL:
        campaign.discarded += 1
        campaign.build_fail += 1
        return
    campaign.built += 1
    if trial.status == AGREE:
        campaign.agreed += 1
        return
    if trial.status == MALFORMED:
        campaign.discarded += 1
        campaign.malformed += 1
        return
    campaign.diverged += 1
    if trial.status == PROMOTED and trial.verdict is not None:
        campaign.promoted.append(Repro(trial.seed_name, trial.lineage, trial.verdict))
        return
    campaign.flaky += 1
    campaign.discarded += 1


def run_campaign(
    iterations: int,
    seed_programs: Optional[Sequence[SeedProgram]] = None,
    rng=None,
    engines: Sequence[EngineSpec] = DEFAULT_ENGINES,
    n_stability: int = 3,
    min_built: Optional[int] = None,
    max_steps: int = 3,
    workdir: Optional[str] = None,
) -> Campaign:
    rng = rng if rng is not None else random.Random()
    if seed_programs is None:
        seed_programs = translation.translate_corpus()
    seed_programs = list(seed_programs)
    if not seed_programs:
        raise ValueError("no seed programs to mutate")

    base = workdir or tempfile.mkdtemp(prefix="hloop-")
    cap = iterations * 8 + (min_built or 0) * 4
    campaign = Campaign()
    attempt = 0
    while attempt < iterations or (min_built is not None and campaign.built < min_built):
        if attempt >= cap:
            break
        seed = rng.choice(seed_programs)
        trial_dir = os.path.join(base, f"trial-{attempt:05d}")
        os.makedirs(trial_dir, exist_ok=True)
        trial = fuzz_once(seed, rng, trial_dir, engines, n_stability, max_steps)
        _record(campaign, trial)
        attempt += 1
    return campaign


def main() -> None:
    rng = random.Random(20261222)
    campaign = run_campaign(24, rng=rng, min_built=20)
    print(campaign.tally_line())
    for repro in campaign.promoted:
        print(f"PROMOTED {repro.seed_name} {repro.verdict.kind} {repro.verdict.per_engine}")


if __name__ == "__main__":
    main()

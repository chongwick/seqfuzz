import platform
import random
import shutil

import pytest

import translation
from testing import engines
from testing.faultengine import FaultEngine
from testing.loop import fuzz_once, run_campaign
from testing.oracle import AGREE, STATE_DIVERGE

live = pytest.mark.skipif(
    platform.system() != "Linux"
    or platform.machine() != "aarch64"
    or not shutil.which("as")
    or not (shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")),
    reason="needs aarch64 Linux with binutils and qemu",
)


@pytest.fixture(scope="module")
def seeds():
    corpus = translation.translate_corpus()
    assert corpus
    return corpus


@live
def test_fault_engine_is_a_guaranteed_state_divergence(seeds, tmp_path):
    rng = random.Random(1)
    fault = FaultEngine(engines.NativeEngine(), name="fault")
    engine_set = [engines.NativeEngine(), fault]
    seen = False
    for i in range(12):
        trial = fuzz_once(seeds[i % len(seeds)], rng, tmp_path / f"s{i}", engine_set, n_stability=3)
        if trial.candidate_kind is not None:
            assert trial.candidate_kind == STATE_DIVERGE
            assert trial.verdict.per_engine == {"fault": STATE_DIVERGE}
            seen = True
    assert seen


@live
def test_sensitivity_planted_divergence_is_promoted(seeds, tmp_path):
    rng = random.Random(7)
    fault = FaultEngine(engines.NativeEngine(), name="fault")
    engine_set = [engines.NativeEngine(), fault]
    campaign = run_campaign(
        12,
        seed_programs=seeds,
        rng=rng,
        engines=engine_set,
        n_stability=3,
        min_built=6,
        workdir=str(tmp_path),
    )
    print()
    print("SENSITIVITY", campaign.tally_line())
    assert campaign.built >= 6
    assert campaign.promoted
    assert campaign.diverged == len(campaign.promoted)
    assert campaign.flaky == 0
    for repro in campaign.promoted:
        assert repro.verdict.kind == STATE_DIVERGE
        assert repro.verdict.per_engine == {"fault": STATE_DIVERGE}
        assert repro.lineage


@live
def test_specificity_real_engines_have_zero_false_positives(seeds, tmp_path):
    rng = random.Random(1234)
    campaign = run_campaign(
        64,
        seed_programs=seeds,
        rng=rng,
        engines=("native", "qemu"),
        n_stability=3,
        min_built=50,
        workdir=str(tmp_path),
    )
    print()
    print("SPECIFICITY", campaign.tally_line())
    assert campaign.built >= 50
    assert campaign.agreed + campaign.malformed + campaign.flaky == campaign.built
    assert campaign.diverged == 0
    assert campaign.promoted == []
    assert campaign.tried == campaign.built + campaign.build_fail

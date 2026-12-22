import os
import platform
import shutil

import pytest

import translation
from lifting.manifest import parse_snapshot
from testing import pipeline

live = pytest.mark.skipif(
    platform.system() != "Linux" or platform.machine() != "aarch64" or not shutil.which("as"),
    reason="needs aarch64 Linux with binutils",
)

SEED_COUNT = 14


def problems_of(trip):
    problems = []
    for engine in pipeline.DEFAULT_ENGINES:
        result = trip.results[engine]
        if (result.exit_code, result.term_signal, result.timed_out) != (0, None, False):
            problems.append(
                f"{engine} unclean: exit={result.exit_code} signal={result.term_signal} timed_out={result.timed_out}"
            )
        try:
            snapshot = parse_snapshot(result.stdout)
        except Exception as error:
            problems.append(f"{engine} snapshot unparseable: {error!r}")
            continue
        if snapshot["version"] != trip.manifest.snapshot_version:
            problems.append(f"{engine} snapshot version differs from manifest")
        if [index for index, _ in snapshot["gprs"]] != list(trip.manifest.gpr_indices):
            problems.append(f"{engine} snapshot registers differ from manifest")
        if [(r["id"], r["len"]) for r in snapshot["regions"]] != [(r.id, r.len) for r in trip.manifest.regions]:
            problems.append(f"{engine} snapshot regions differ from manifest")
    if trip.results["native"].stdout != trip.results["qemu"].stdout:
        problems.append("native and qemu stdout differ")
    return problems


@live
def test_corpus_round_trip(tmp_path):
    seeds = translation.translate_corpus()
    assert len(seeds) == SEED_COUNT

    built = 0
    build_failed = 0
    failures = {}
    print()
    for seed in seeds:
        trip = pipeline.round_trip(os.path.join(translation.seeds_dir(), seed.name), tmp_path)
        if trip.build_failed:
            build_failed += 1
            print(f"{trip.name:40} build-failed  {trip.reason}")
            continue
        built += 1
        problems = problems_of(trip)
        if problems:
            failures[trip.name] = problems
            print(f"{trip.name:40} built         DIVERGE/FAIL  {'; '.join(problems)}")
        else:
            print(f"{trip.name:40} built         native==qemu  snapshot={len(trip.results['native'].stdout)}B")

    print(f"round-tripped {built - len(failures)}/{len(seeds)}, built {built}, build-failed {build_failed}")
    assert built > 0
    assert not failures

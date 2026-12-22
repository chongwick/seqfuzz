import platform
import shutil
import signal
import struct
from dataclasses import replace

import pytest

from lifting import build
from lifting.manifest import MAGIC, RegionSpec, StateManifest, plan_snapshot
from nodes import CondCode, builder, out, validate
from testing import engines
from testing.oracle import (
    AGREE,
    HANG_DIVERGE,
    MALFORMED,
    SIGNAL_DIVERGE,
    STATE_DIVERGE,
    Verdict,
    classify,
    compare_runs,
)
from testing.runresult import RunResult

live = pytest.mark.skipif(
    platform.system() != "Linux"
    or platform.machine() != "aarch64"
    or not shutil.which("as")
    or not (shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")),
    reason="needs aarch64 Linux with binutils and qemu",
)

MANIFEST = StateManifest(gpr_indices=[0, 5], regions=[RegionSpec(id=1, len=16)])


def snapshot(values=(7, 9), data=bytes(range(16)), version=1):
    blob = MAGIC + struct.pack("<II", version, len(MANIFEST.gpr_indices))
    for reg, value in zip(MANIFEST.gpr_indices, values):
        blob += struct.pack("<B3xQ", reg, value)
    blob += struct.pack("<IHHQQ", 1, 1, 0, 0, len(data)) + data
    return blob


def run(stdout=None, exit_code=0, term_signal=None, timed_out=False):
    return RunResult(snapshot() if stdout is None else stdout, exit_code, term_signal, timed_out, 1)


def crashed(number):
    return run(b"", -number, number)


def hung():
    return run(b"", -signal.SIGKILL, signal.SIGKILL, True)


def flip(result, offset):
    stdout = bytearray(result.stdout)
    stdout[offset] ^= 1
    return replace(result, stdout=bytes(stdout))


def test_synthetic_layout_matches_plan():
    assert len(snapshot()) == plan_snapshot(MANIFEST).total_len


def test_agree():
    verdict = classify(run(), {"qemu": run(), "other": run()}, MANIFEST)
    assert verdict == Verdict(AGREE, "", {"qemu": AGREE, "other": AGREE})


@pytest.mark.parametrize("offset", [20, len(snapshot()) - 1])
def test_tweaked_snapshot_diverges(offset):
    verdict = classify(run(), {"qemu": flip(run(), offset)}, MANIFEST)
    assert (verdict.kind, verdict.per_engine) == (STATE_DIVERGE, {"qemu": STATE_DIVERGE})
    assert verdict.detail.startswith("qemu: ") and str(offset) in verdict.detail


@pytest.mark.parametrize(
    "dut",
    [
        run(exit_code=1),
        run(b""),
        run(snapshot()[:-1]),
        run(snapshot()[:14]),
        run(snapshot()[:20]),
        run(snapshot() + b"\x00"),
        run(snapshot(version=2)),
    ],
)
def test_bad_dut_output_is_state_divergence(dut):
    assert classify(run(), {"qemu": dut}, MANIFEST).kind == STATE_DIVERGE


@pytest.mark.parametrize(
    "native,dut",
    [
        (run(), crashed(signal.SIGSEGV)),
        (crashed(signal.SIGSEGV), run()),
        (crashed(signal.SIGSEGV), crashed(signal.SIGILL)),
    ],
)
def test_signal_divergence(native, dut):
    verdict = classify(native, {"qemu": dut}, MANIFEST)
    assert (verdict.kind, verdict.per_engine) == (SIGNAL_DIVERGE, {"qemu": SIGNAL_DIVERGE})


@pytest.mark.parametrize("native,dut", [(run(), hung()), (hung(), run())])
def test_hang_divergence(native, dut):
    verdict = classify(native, {"qemu": dut}, MANIFEST)
    assert (verdict.kind, verdict.per_engine) == (HANG_DIVERGE, {"qemu": HANG_DIVERGE})


@pytest.mark.parametrize(
    "stdout",
    [b"", b"garbage", snapshot()[:-1], snapshot()[:14], snapshot()[:20], snapshot(version=2)],
)
def test_unparseable_native_is_malformed(stdout):
    verdict = classify(run(stdout), {"qemu": run(stdout), "other": hung()}, MANIFEST)
    assert verdict.kind == MALFORMED
    assert verdict.per_engine == {"qemu": MALFORMED, "other": MALFORMED}
    assert "baseline" in verdict.detail


@pytest.mark.parametrize("both", [hung(), crashed(signal.SIGSEGV), run(b"", 7)])
def test_matching_failures_are_malformed_not_agree(both):
    assert classify(both, {"qemu": both}, MANIFEST).kind == MALFORMED


def test_divergence_outranks_matching_failure():
    verdict = classify(hung(), {"same": hung(), "qemu": run()}, MANIFEST)
    assert verdict.kind == HANG_DIVERGE
    assert verdict.per_engine == {"same": MALFORMED, "qemu": HANG_DIVERGE}


def test_severity_order():
    duts = {
        "ok": run(),
        "state": flip(run(), 20),
        "signal": crashed(signal.SIGSEGV),
        "hang": hung(),
    }
    expected = {"ok": AGREE, "state": STATE_DIVERGE, "signal": SIGNAL_DIVERGE, "hang": HANG_DIVERGE}
    for kind, drop in ((HANG_DIVERGE, "hang"), (SIGNAL_DIVERGE, "signal"), (STATE_DIVERGE, "state")):
        verdict = classify(run(), duts, MANIFEST)
        assert (verdict.kind, verdict.per_engine) == (kind, expected)
        assert verdict.detail.startswith(f"{drop}: ")
        del duts[drop], expected[drop]
    assert classify(run(), duts, MANIFEST).kind == AGREE


def test_padding_is_not_state():
    assert compare_runs(run(), flip(run(), 17), MANIFEST) == AGREE


def test_compare_runs():
    assert compare_runs(run(), run(), MANIFEST) == AGREE
    assert compare_runs(run(), flip(run(), 20), MANIFEST) == STATE_DIVERGE


def test_no_duts_is_rejected():
    with pytest.raises(ValueError):
        classify(run(), {}, MANIFEST)


@pytest.fixture(scope="module")
def lifted(tmp_path_factory):
    b = builder(seed_id=1)
    region = b.memregion(64)
    index = b.const(2)
    left = b.const(40)
    right = b.const(2)
    total = b.add(out(left), out(right))
    flags = b.cmp(out(total), out(right))
    store = b.store(out(index), out(total), region)
    taken = b.if_(out(flags), CondCode.GT, [store])
    loaded = b.load(out(index), region)
    program = b.program(main=[index, left, right, total, flags, taken, loaded], memregions=[region])
    assert validate(program).ok, validate(program).reason
    elf, result = build(program, str(tmp_path_factory.mktemp("oracle")), "oracle")
    return elf, result.manifest


@live
def test_live_native_vs_qemu_agrees(lifted):
    elf, manifest = lifted
    native = engines.NativeEngine().run(elf)
    qemu = engines.QemuEngine().run(elf)
    assert classify(native, {"qemu": qemu}, manifest) == Verdict(AGREE, "", {"qemu": AGREE})


@live
def test_live_planted_divergence_is_detected(lifted):
    elf, manifest = lifted
    native = engines.NativeEngine().run(elf)
    layout = plan_snapshot(manifest)
    offsets = [next(iter(layout.gpr_value_off.values())), layout.region_data_off[0] + 16]
    for offset in offsets:
        verdict = classify(native, {"planted": flip(native, offset)}, manifest)
        assert (verdict.kind, verdict.per_engine) == (STATE_DIVERGE, {"planted": STATE_DIVERGE})

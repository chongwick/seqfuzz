from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Dict, Mapping, Optional

from lifting.manifest import StateManifest, parse_snapshot

from .runresult import RunResult

AGREE = "AGREE"
STATE_DIVERGE = "STATE_DIVERGE"
SIGNAL_DIVERGE = "SIGNAL_DIVERGE"
HANG_DIVERGE = "HANG_DIVERGE"
MALFORMED = "MALFORMED"

DIVERGENCE_SEVERITY = (HANG_DIVERGE, SIGNAL_DIVERGE, STATE_DIVERGE)


@dataclass(frozen=True)
class Verdict:
    kind: str
    detail: str
    per_engine: Dict[str, str]


def _is_clean(run: RunResult) -> bool:
    return not run.timed_out and run.term_signal is None and run.exit_code == 0


def _snapshot_error(stdout: bytes, manifest: StateManifest) -> Optional[str]:
    try:
        parsed = parse_snapshot(stdout)
    except (ValueError, IndexError, struct.error) as error:
        return f"unparseable snapshot of {len(stdout)} bytes: {error}"
    if parsed["version"] != manifest.snapshot_version:
        return f"snapshot version {parsed['version']} != manifest {manifest.snapshot_version}"
    if [reg for reg, _ in parsed["gprs"]] != list(manifest.gpr_indices):
        return "snapshot GPR set does not match manifest"
    if [(r["id"], r["len"]) for r in parsed["regions"]] != [(r.id, r.len) for r in manifest.regions]:
        return "snapshot regions do not match manifest"
    return None


def _first_difference(a: bytes, b: bytes) -> int:
    return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))


def _compare(a: RunResult, b: RunResult, manifest: StateManifest):
    if _is_clean(a):
        error = _snapshot_error(a.stdout, manifest)
        if error is not None:
            return MALFORMED, f"baseline: {error}"
    if a.timed_out != b.timed_out:
        return HANG_DIVERGE, f"timed_out {b.timed_out}, baseline {a.timed_out}"
    if a.term_signal != b.term_signal:
        return SIGNAL_DIVERGE, f"signal {b.term_signal}, baseline {a.term_signal}"
    if a.exit_code != b.exit_code:
        return STATE_DIVERGE, f"exit_code {b.exit_code}, baseline {a.exit_code}"
    if not _is_clean(a):
        return MALFORMED, (
            f"no snapshot to compare: baseline exit_code {a.exit_code}, "
            f"signal {a.term_signal}, timed_out {a.timed_out}"
        )
    error = _snapshot_error(b.stdout, manifest)
    if error is not None:
        return STATE_DIVERGE, error
    if parse_snapshot(a.stdout) != parse_snapshot(b.stdout):
        return STATE_DIVERGE, f"snapshot differs from baseline at byte {_first_difference(a.stdout, b.stdout)}"
    return AGREE, ""


def compare_runs(a: RunResult, b: RunResult, manifest: StateManifest) -> str:
    return _compare(a, b, manifest)[0]


def classify(native: RunResult, duts: Mapping[str, RunResult], manifest: StateManifest) -> Verdict:
    if not duts:
        raise ValueError("classify needs at least one DUT run")
    pairs = {name: _compare(native, run, manifest) for name, run in duts.items()}
    per_engine = {name: kind for name, (kind, _) in pairs.items()}

    def verdict(kind: str) -> Verdict:
        detail = "; ".join(f"{name}: {text}" for name, (found, text) in pairs.items() if found == kind and text)
        return Verdict(kind, detail, per_engine)

    if _is_clean(native) and _snapshot_error(native.stdout, manifest) is not None:
        return verdict(MALFORMED)
    for kind in DIVERGENCE_SEVERITY:
        if kind in per_engine.values():
            return verdict(kind)
    return verdict(AGREE if _is_clean(native) else MALFORMED)

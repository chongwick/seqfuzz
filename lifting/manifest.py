from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

MAGIC = b"SEQDUMP\x00"
SNAPSHOT_VERSION = 1

GPR_ENTRY_SIZE = 12
REGION_HEADER_SIZE = 20


@dataclass(frozen=True)
class RegionSpec:
    id: int
    len: int


@dataclass
class StateManifest:
    gpr_indices: List[int] = field(default_factory=list)
    regions: List[RegionSpec] = field(default_factory=list)
    snapshot_version: int = SNAPSHOT_VERSION


@dataclass
class SnapshotLayout:
    manifest: StateManifest
    total_len: int
    gpr_table_off: int
    n_region_off: int
    gpr_value_off: Dict[int, int]
    gpr_regidx_off: Dict[int, int]
    region_id_off: List[int]
    region_len_off: List[int]
    region_data_off: List[int]


def plan_snapshot(manifest: StateManifest) -> SnapshotLayout:
    n_gpr = len(manifest.gpr_indices)
    gpr_table_off = 16
    regidx_off: Dict[int, int] = {}
    value_off: Dict[int, int] = {}
    for i, reg in enumerate(manifest.gpr_indices):
        base = gpr_table_off + i * GPR_ENTRY_SIZE
        regidx_off[reg] = base
        value_off[reg] = base + 4
    n_region_off = gpr_table_off + n_gpr * GPR_ENTRY_SIZE
    cursor = n_region_off + 4
    region_id_off: List[int] = []
    region_len_off: List[int] = []
    region_data_off: List[int] = []
    for r in manifest.regions:
        region_id_off.append(cursor)
        region_len_off.append(cursor + 12)
        region_data_off.append(cursor + REGION_HEADER_SIZE)
        cursor += REGION_HEADER_SIZE + r.len
    return SnapshotLayout(
        manifest=manifest,
        total_len=cursor,
        gpr_table_off=gpr_table_off,
        n_region_off=n_region_off,
        gpr_value_off=value_off,
        gpr_regidx_off=regidx_off,
        region_id_off=region_id_off,
        region_len_off=region_len_off,
        region_data_off=region_data_off,
    )


def parse_snapshot(blob: bytes) -> dict:
    if blob[:8] != MAGIC:
        raise ValueError("bad magic")
    version, n_gpr = struct.unpack_from("<II", blob, 8)
    off = 16
    gprs: List[Tuple[int, int]] = []
    for _ in range(n_gpr):
        reg_idx = blob[off]
        value = struct.unpack_from("<Q", blob, off + 4)[0]
        gprs.append((reg_idx, value))
        off += GPR_ENTRY_SIZE
    (n_region,) = struct.unpack_from("<I", blob, off)
    off += 4
    regions = []
    for _ in range(n_region):
        region_id, _pad = struct.unpack_from("<HH", blob, off)
        offset, length = struct.unpack_from("<QQ", blob, off + 4)
        data = blob[off + REGION_HEADER_SIZE : off + REGION_HEADER_SIZE + length]
        regions.append({"id": region_id, "offset": offset, "len": length, "data": data})
        off += REGION_HEADER_SIZE + length
    if off != len(blob):
        raise ValueError("trailing bytes: parsed " + str(off) + " of " + str(len(blob)))
    return {"version": version, "gprs": gprs, "regions": regions}

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from nodes import (
    CondCode,
    ControlOp,
    DataOp,
    Node,
    Program,
    Subsequence,
    ValueType,
    collect_nodes,
)

from . import isa
from .errors import LiftError
from .isa import addr_into, mov_imm64, xreg
from .manifest import MAGIC, SNAPSHOT_VERSION, RegionSpec, StateManifest, plan_snapshot
from .regalloc import AllocResult, allocate
from .schedule import (
    CALL,
    DATA,
    ELSE_SEP,
    IF_BEGIN,
    IF_END,
    LOOP_BEGIN,
    LOOP_END,
    PARAM,
    RET,
    Step,
    plan_unit,
)


@dataclass
class RegionInfo:
    nid: int
    index: int
    size: int
    label: str

    @property
    def n_elem(self) -> int:
        return self.size >> 3


def _int64_outs(node: Node) -> List[int]:
    return [v.vid for v in node.defines if v.type is ValueType.INT64]


def _binop_mnemonic(op: DataOp) -> str:
    return isa.BINOP_MNEMONIC[op]


def parallel_move(pairs: List[Tuple[int, int]], scratch: int) -> List[str]:
    todo: Dict[int, int] = {}
    for dest, src in pairs:
        if dest != src:
            todo[dest] = src
    lines: List[str] = []
    while todo:
        srcs = set(todo.values())
        ready = [d for d in todo if d not in srcs]
        if ready:
            for d in ready:
                s = todo.pop(d)
                lines.append("mov " + xreg(d) + ", " + xreg(s))
        else:
            d = next(iter(todo))
            s = todo[d]
            lines.append("mov " + xreg(scratch) + ", " + xreg(s))
            for dd in list(todo):
                if todo[dd] == s:
                    todo[dd] = scratch
    return lines


class ProgramEmitter:
    def __init__(self, program: Program) -> None:
        self.program = program
        self.lines: List[str] = []
        self._label = 0
        self.value_def_node: Dict[int, Node] = {}
        for n in collect_nodes(program):
            for v in n.defines:
                self.value_def_node[v.vid] = n
        self.regions: List[RegionInfo] = []
        self.region_by_nid: Dict[int, RegionInfo] = {}
        for idx, m in enumerate(program.memregions):
            info = RegionInfo(nid=m.nid, index=idx, size=int(m.attrs["size"]), label="region_" + str(idx))
            self.regions.append(info)
            self.region_by_nid[m.nid] = info
        self.func_label: Dict[int, str] = {f.head.nid: "fn_" + str(f.head.nid) for f in program.funcs}

    def newlabel(self) -> str:
        self._label += 1
        return str(self._label)

    def _region_of(self, node: Node) -> RegionInfo:
        for sd in node.struct_deps:
            if sd in self.region_by_nid:
                return self.region_by_nid[sd]
        raise LiftError("node " + str(node.nid) + " has no MEMREGION struct_dep")

    def _call_target(self, node: Node) -> str:
        for sd in node.struct_deps:
            if sd in self.func_label:
                return self.func_label[sd]
        raise LiftError("CALL " + str(node.nid) + " has no FUNC struct_dep")

    def emit(self) -> Tuple[str, StateManifest]:
        manifest = self._emit_main()
        for f in self.program.funcs:
            self._emit_func(f)
        self._emit_bss(manifest)
        header = [".text", ".global _start", "_start:"]
        return "\n".join(header + self.lines) + "\n", manifest

    def _emit_main(self) -> StateManifest:
        steps = plan_unit(self.program.main, [], self.value_def_node)
        alloc = allocate(steps)
        for region in self.regions:
            self._emit_zero_region(region)
        self._emit_body(steps, alloc, is_main=True, param_vids=[], returns=0, saved=[], frame=0)
        manifest = self._build_manifest(alloc)
        self._emit_snapshot(manifest)
        return manifest

    def _emit_func(self, sub: Subsequence) -> None:
        head = sub.head
        params = [v.vid for v in head.defines]
        returns = int(head.attrs.get("returns", 0))
        steps = plan_unit(sub.body, params, self.value_def_node)
        alloc = allocate(steps)
        saved = sorted(set(alloc.callee_saved_homes) | set(alloc.counter_regs) | ({isa.LR} if alloc.has_call else set()))
        frame = ((8 * len(saved) + 15) // 16) * 16
        self.lines.append(self.func_label[head.nid] + ":")
        if frame > 0:
            self.lines.append("sub sp, sp, #" + str(frame))
        for i, reg in enumerate(saved):
            self.lines.append("str " + xreg(reg) + ", [sp, #" + str(i * 8) + "]")
        move_pairs = [(alloc.home[pv], isa.ABI_ARG_REGS[i]) for i, pv in enumerate(params) if pv in alloc.home]
        self.lines.extend(parallel_move(move_pairs, isa.SCRATCH_B))
        self._emit_body(steps, alloc, is_main=False, param_vids=params, returns=returns, saved=saved, frame=frame)
        self._emit_func_return(None, returns, alloc, saved, frame)

    def _emit_func_return(self, ret_node, returns: int, alloc: AllocResult, saved: List[int], frame: int) -> None:
        if returns >= 1:
            if ret_node is not None and ret_node.data_deps:
                rv = alloc.home[ret_node.data_deps[0]]
                if rv != isa.ABI_RET_REG:
                    self.lines.append("mov " + xreg(isa.ABI_RET_REG) + ", " + xreg(rv))
            else:
                self.lines.append("mov " + xreg(isa.ABI_RET_REG) + ", #0")
        for i, reg in enumerate(saved):
            self.lines.append("ldr " + xreg(reg) + ", [sp, #" + str(i * 8) + "]")
        if frame > 0:
            self.lines.append("add sp, sp, #" + str(frame))
        self.lines.append("ret")

    def _emit_body(self, steps, alloc, is_main, param_vids, returns, saved, frame) -> None:
        if_stack: List[str] = []
        loop_stack: List[Tuple[str, int]] = []
        for step in steps:
            kind = step.kind
            if kind is PARAM:
                continue
            if kind is DATA:
                self._emit_data(step.node, alloc)
            elif kind is CALL:
                self._emit_call(step.node, alloc)
            elif kind is RET:
                if is_main:
                    self.lines.append("b .Lmain_exit")
                else:
                    self._emit_func_return(step.node, returns, alloc, saved, frame)
            elif kind is IF_BEGIN:
                lid = self.newlabel()
                if_stack.append(lid)
                self._emit_remat(step.producer, step.node, alloc, lid)
            elif kind is ELSE_SEP:
                lid = if_stack[-1]
                self.lines.append("b .Lend_" + lid)
                self.lines.append(".Lelse_" + lid + ":")
            elif kind is IF_END:
                lid = if_stack.pop()
                self.lines.append(".Lend_" + lid + ":")
            elif kind is LOOP_BEGIN:
                lid = self.newlabel()
                depth = len(loop_stack)
                counter = isa.LOOP_COUNTERS[depth]
                loop_stack.append((lid, counter))
                self._emit_loop_begin(lid, counter, step.trips)
            elif kind is LOOP_END:
                lid, counter = loop_stack.pop()
                self._emit_loop_end(lid, counter)
            else:
                raise LiftError("unknown step kind " + str(kind))

    def _emit_data(self, node: Node, alloc: AllocResult) -> None:
        op = node.op
        home = alloc.home
        outs = _int64_outs(node)
        if op is DataOp.CONST:
            self.lines.extend(mov_imm64(home[outs[0]], int(node.attrs["imm"])))
        elif op in isa.BINOP_MNEMONIC:
            d = home[outs[0]]
            a = home[node.data_deps[0]]
            b = home[node.data_deps[1]]
            self.lines.append(_binop_mnemonic(op) + " " + xreg(d) + ", " + xreg(a) + ", " + xreg(b))
        elif op in isa.UNOP_MNEMONIC:
            d = home[outs[0]]
            a = home[node.data_deps[0]]
            self.lines.append(isa.UNOP_MNEMONIC[op] + " " + xreg(d) + ", " + xreg(a))
        elif op in (DataOp.SUBS, DataOp.ADDS):
            d = home[outs[0]]
            a = home[node.data_deps[0]]
            b = home[node.data_deps[1]]
            self.lines.append(isa.FLAG_MNEMONIC[op] + " " + xreg(d) + ", " + xreg(a) + ", " + xreg(b))
        elif op is DataOp.LOAD:
            region = self._region_of(node)
            self._emit_region_base(isa.SCRATCH_A, region)
            self._emit_wrap_index(isa.SCRATCH_B, home[node.data_deps[0]], region.n_elem)
            self.lines.append(
                "ldr " + xreg(home[outs[0]]) + ", [" + xreg(isa.SCRATCH_A) + ", " + xreg(isa.SCRATCH_B) + ", lsl #3]"
            )
        elif op is DataOp.STORE:
            region = self._region_of(node)
            self._emit_region_base(isa.SCRATCH_A, region)
            self._emit_wrap_index(isa.SCRATCH_B, home[node.data_deps[0]], region.n_elem)
            self.lines.append(
                "str " + xreg(home[node.data_deps[1]]) + ", [" + xreg(isa.SCRATCH_A) + ", " + xreg(isa.SCRATCH_B) + ", lsl #3]"
            )
        else:
            raise LiftError("unsupported data op " + str(op))

    def _emit_region_base(self, reg: int, region: RegionInfo) -> None:
        self.lines.append("adrp " + xreg(reg) + ", " + region.label)
        self.lines.append("add " + xreg(reg) + ", " + xreg(reg) + ", :lo12:" + region.label)

    def _emit_wrap_index(self, dst: int, idx: int, n_elem: int) -> None:
        if n_elem <= 1:
            self.lines.append("mov " + xreg(dst) + ", xzr")
        else:
            self.lines.append("and " + xreg(dst) + ", " + xreg(idx) + ", #" + str(n_elem - 1))

    def _emit_remat(self, producer: Node, if_node: Node, alloc: AllocResult, lid: str) -> None:
        a = alloc.home[producer.data_deps[0]]
        b = alloc.home[producer.data_deps[1]]
        if producer.op is DataOp.CMP:
            self.lines.append("cmp " + xreg(a) + ", " + xreg(b))
        elif producer.op is DataOp.SUBS:
            self.lines.append("subs " + xreg(isa.SCRATCH_A) + ", " + xreg(a) + ", " + xreg(b))
        elif producer.op is DataOp.ADDS:
            self.lines.append("adds " + xreg(isa.SCRATCH_A) + ", " + xreg(a) + ", " + xreg(b))
        else:
            raise LiftError("IF producer is not a flag op: " + str(producer.op))
        cond = isa.COND_BRANCH[if_node.attrs["cond_code"]]
        self.lines.append(cond + " .Lthen_" + lid)
        self.lines.append("b .Lelse_" + lid)
        self.lines.append(".Lthen_" + lid + ":")

    def _emit_loop_begin(self, lid: str, counter: int, trips: int) -> None:
        self.lines.append("mov " + xreg(counter) + ", xzr")
        self.lines.append(".Lhead_" + lid + ":")
        self.lines.extend(mov_imm64(isa.SCRATCH_A, trips))
        self.lines.append("cmp " + xreg(counter) + ", " + xreg(isa.SCRATCH_A))
        self.lines.append("b.lt .Lbody_" + lid)
        self.lines.append("b .Lend_" + lid)
        self.lines.append(".Lbody_" + lid + ":")

    def _emit_loop_end(self, lid: str, counter: int) -> None:
        self.lines.append("add " + xreg(counter) + ", " + xreg(counter) + ", #1")
        self.lines.append("b .Lhead_" + lid)
        self.lines.append(".Lend_" + lid + ":")

    def _emit_call(self, node: Node, alloc: AllocResult) -> None:
        pairs = [(isa.ABI_ARG_REGS[i], alloc.home[arg]) for i, arg in enumerate(node.data_deps)]
        self.lines.extend(parallel_move(pairs, isa.SCRATCH_B))
        self.lines.append("bl " + self._call_target(node))
        outs = _int64_outs(node)
        if outs:
            d = alloc.home[outs[0]]
            if d != isa.ABI_RET_REG:
                self.lines.append("mov " + xreg(d) + ", " + xreg(isa.ABI_RET_REG))

    def _emit_zero_region(self, region: RegionInfo) -> None:
        lid = self.newlabel()
        self.lines.append("adrp " + xreg(isa.SCRATCH_A) + ", " + region.label)
        self.lines.append("add " + xreg(isa.SCRATCH_A) + ", " + xreg(isa.SCRATCH_A) + ", :lo12:" + region.label)
        self.lines.extend(mov_imm64(isa.SCRATCH_B, region.size))
        self.lines.append(".Lzero_" + lid + ":")
        self.lines.append("str xzr, [" + xreg(isa.SCRATCH_A) + "]")
        self.lines.append("add " + xreg(isa.SCRATCH_A) + ", " + xreg(isa.SCRATCH_A) + ", #8")
        self.lines.append("subs " + xreg(isa.SCRATCH_B) + ", " + xreg(isa.SCRATCH_B) + ", #8")
        self.lines.append("b.ne .Lzero_" + lid)

    def _build_manifest(self, alloc: AllocResult) -> StateManifest:
        toplevel: List[int] = []
        seen = set()
        for item in self.program.main:
            if isinstance(item, Subsequence):
                continue
            if isinstance(item.op, DataOp) or item.op is ControlOp.CALL:
                for vid in _int64_outs(item):
                    if vid in alloc.home and alloc.home[vid] not in seen:
                        seen.add(alloc.home[vid])
                        toplevel.append(alloc.home[vid])
        gpr_indices = sorted(set(toplevel))
        regions = [RegionSpec(id=r.index, len=r.size) for r in self.regions]
        return StateManifest(gpr_indices=gpr_indices, regions=regions, snapshot_version=SNAPSHOT_VERSION)

    def _emit_snapshot(self, manifest: StateManifest) -> None:
        layout = plan_snapshot(manifest)
        fp = isa.FP
        lr = isa.LR
        self.lines.append(".Lmain_exit:")
        self.lines.append("adrp " + xreg(fp) + ", snapbuf")
        self.lines.append("add " + xreg(fp) + ", " + xreg(fp) + ", :lo12:snapbuf")
        self.lines.extend(mov_imm64(lr, int.from_bytes(MAGIC, "little")))
        self.lines.append("str " + xreg(lr) + ", [" + xreg(fp) + ", #0]")
        self.lines.append("mov " + isa.wreg(lr) + ", #" + str(manifest.snapshot_version))
        self.lines.append("str " + isa.wreg(lr) + ", [" + xreg(fp) + ", #8]")
        self.lines.append("mov " + isa.wreg(lr) + ", #" + str(len(manifest.gpr_indices)))
        self.lines.append("str " + isa.wreg(lr) + ", [" + xreg(fp) + ", #12]")
        for reg in manifest.gpr_indices:
            self.lines.append("mov " + isa.wreg(lr) + ", #" + str(reg))
            self.lines.append("strb " + isa.wreg(lr) + ", [" + xreg(fp) + ", #" + str(layout.gpr_regidx_off[reg]) + "]")
            self.lines.extend(addr_into(lr, fp, layout.gpr_value_off[reg], lr))
            self.lines.append("str " + xreg(reg) + ", [" + xreg(lr) + "]")
        self.lines.append("mov w9, #" + str(len(manifest.regions)))
        self.lines.extend(addr_into(10, fp, layout.n_region_off, 15))
        self.lines.append("str w9, [x10]")
        for j, r in enumerate(self.regions):
            self.lines.append("mov w9, #" + str(manifest.regions[j].id))
            self.lines.extend(addr_into(10, fp, layout.region_id_off[j], 15))
            self.lines.append("strh w9, [x10]")
            self.lines.extend(mov_imm64(9, r.size))
            self.lines.extend(addr_into(10, fp, layout.region_len_off[j], 15))
            self.lines.append("str x9, [x10]")
            self.lines.append("adrp x11, " + r.label)
            self.lines.append("add x11, x11, :lo12:" + r.label)
            self.lines.extend(addr_into(12, fp, layout.region_data_off[j], 15))
            self.lines.extend(mov_imm64(13, r.size))
            clbl = self.newlabel()
            self.lines.append(".Lcopy_" + clbl + ":")
            self.lines.append("ldr x14, [x11]")
            self.lines.append("str x14, [x12]")
            self.lines.append("add x11, x11, #8")
            self.lines.append("add x12, x12, #8")
            self.lines.append("subs x13, x13, #8")
            self.lines.append("b.ne .Lcopy_" + clbl)
        self.lines.append("mov x0, #1")
        self.lines.append("adrp x1, snapbuf")
        self.lines.append("add x1, x1, :lo12:snapbuf")
        self.lines.extend(mov_imm64(2, layout.total_len))
        self.lines.append("mov x8, #64")
        self.lines.append("svc #0")
        self.lines.append("mov x0, #0")
        self.lines.append("mov x8, #93")
        self.lines.append("svc #0")

    def _emit_bss(self, manifest: StateManifest) -> None:
        layout = plan_snapshot(manifest)
        self.lines.append(".bss")
        self.lines.append(".balign 8")
        for r in self.regions:
            self.lines.append(r.label + ":")
            self.lines.append(".skip " + str(r.size))
        self.lines.append(".balign 8")
        self.lines.append("snapbuf:")
        self.lines.append(".skip " + str(layout.total_len))

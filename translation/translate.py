from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import capstone.arm64 as a64

from nodes import (
    Builder,
    CondCode,
    DataOp,
    Program,
    Subsequence,
    out,
)

from .arm import (
    Insn,
    TranslationError,
    UnrecognizedStructure,
    UnsupportedInstruction,
    load_seed,
    reg_index,
)

MASK64 = (1 << 64) - 1

CC_MAP = {
    a64.ARM64_CC_EQ: CondCode.EQ,
    a64.ARM64_CC_NE: CondCode.NE,
    a64.ARM64_CC_LT: CondCode.LT,
    a64.ARM64_CC_GT: CondCode.GT,
    a64.ARM64_CC_GE: CondCode.GE,
    a64.ARM64_CC_LE: CondCode.LE,
}

BINOPS = {
    "add": DataOp.ADD,
    "sub": DataOp.SUB,
    "and": DataOp.AND,
    "orr": DataOp.ORR,
    "eor": DataOp.EOR,
    "mul": DataOp.MUL,
    "lsl": DataOp.LSL,
    "lsr": DataOp.LSR,
}

UNOPS = {
    "neg": DataOp.NEG,
    "mvn": DataOp.MVN,
}

COND_BRANCHES = {
    "b.eq", "b.ne", "b.lt", "b.gt", "b.ge", "b.le",
}

SYSCALL_REG = "x8"


class Env:
    def __init__(self):
        self.regs: Dict[str, int] = {}
        self.last_flag: Optional[int] = None

    def copy(self) -> "Env":
        e = Env()
        e.regs = dict(self.regs)
        e.last_flag = self.last_flag
        return e

    def get(self, reg: str) -> int:
        if reg not in self.regs:
            raise UnrecognizedStructure("value for register " + str(reg) + " not in scope")
        return self.regs[reg]


@dataclass
class BlockMeta:
    scaffold: set
    loops: Dict[int, dict]
    ldrstr_raw: Dict[int, str]
    mask_regs: set
    loopctrl: set


@dataclass
class SeedProgram:
    seed_id: int
    name: str
    program: Program


def _signed64(v: int) -> int:
    v &= MASK64
    if v >= (1 << 63):
        v -= 1 << 64
    return v


def _branch_target(ins: Insn) -> Optional[int]:
    for o in ins.operands:
        if o.kind == "imm":
            return o.imm
    return None


class Translator:
    def __init__(self, insns: List[Insn], elf, seed_id: int):
        self.insns = insns
        self.elf = elf
        self.seed_id = seed_id
        self.b = Builder(seed_id=seed_id)
        self.addr2idx = {ins.addr: ins.idx for ins in insns}
        self.region_by_base: Dict[str, object] = {}
        self.region_nodes: List[object] = []
        self.func_sub: Dict[int, Subsequence] = {}
        self.func_params: Dict[int, int] = {}
        self.func_returns: Dict[int, int] = {}
        self.func_range: Dict[int, Tuple[int, int]] = {}
        self.meta: Optional[BlockMeta] = None
        self.main_range: Tuple[int, int] = (0, len(insns))

    def _text_labels(self) -> List[Tuple[str, int]]:
        labels = []
        seen = set()
        for s in self.elf.symbols:
            if s.shndx != self.elf.text_shndx:
                continue
            if not s.name or s.name.startswith("$"):
                continue
            if s.addr in seen:
                continue
            if s.addr not in self.addr2idx:
                continue
            seen.add(s.addr)
            labels.append((s.name, s.addr))
        labels.sort(key=lambda x: x[1])
        return labels

    def _build_regions(self):
        bases = {}
        region_addrs = set()
        for ins in self.insns:
            if ins.mnem == "adr":
                tgt = _branch_target(ins)
                if tgt is None:
                    continue
                if self.elf.bss_size and self.elf.bss_addr <= tgt < self.elf.bss_addr + self.elf.bss_size:
                    bases[ins.operands[0].reg] = tgt
                    region_addrs.add(tgt)
                else:
                    raise UnsupportedInstruction("adr", ins.addr, "target outside bss region set")
        ordered = sorted(region_addrs)
        end = self.elf.bss_addr + self.elf.bss_size
        size_of = {}
        for i, a in enumerate(ordered):
            nxt = ordered[i + 1] if i + 1 < len(ordered) else end
            size_of[a] = nxt - a
        node_of = {}
        for a in ordered:
            node = self.b.memregion(size_of[a])
            self.region_nodes.append(node)
            node_of[a] = node
        for reg, a in bases.items():
            self.region_by_base[reg] = node_of[a]

    def _classify(self) -> BlockMeta:
        insns = self.insns
        n = len(insns)
        scaffold = set()
        mask_regs = set()
        ldrstr_raw = {}
        loops = {}
        loopctrl = set()

        for i, ins in enumerate(insns):
            if ins.mnem == "adr":
                scaffold.add(i)
            if ins.mnem in ("stp", "ldp"):
                scaffold.add(i)
            if ins.mnem == "svc":
                scaffold.add(i)
            if ins.mnem == "mov" and ins.operands[0].reg == SYSCALL_REG and ins.operands[1].kind == "imm":
                scaffold.add(i)

        for i, ins in enumerate(insns):
            if ins.mnem in ("ldr", "str"):
                mem = ins.mem()
                if mem is None or mem.index is None:
                    raise UnsupportedInstruction(ins.mnem, ins.addr, "unsupported addressing form")
                idxreg = mem.index
                j = i - 1
                found = False
                while j >= 0:
                    dj = insns[j]
                    if dj.mnem == "and" and dj.operands and dj.operands[0].reg == idxreg:
                        scaffold.add(j)
                        raw = dj.operands[1].reg
                        mask = dj.operands[2].reg
                        mask_regs.add(mask)
                        ldrstr_raw[i] = raw
                        found = True
                        break
                    if dj.operands and dj.operands[0].kind == "reg" and dj.operands[0].reg == idxreg:
                        break
                    j -= 1
                if not found:
                    raise UnrecognizedStructure(
                        "load/store at 0x" + format(ins.addr, "x") + " has no mask idiom"
                    )

        for i, ins in enumerate(insns):
            if ins.mnem == "mov" and ins.operands[0].reg in mask_regs and ins.operands[1].kind == "imm":
                scaffold.add(i)

        for i, ins in enumerate(insns):
            if ins.mnem == "b":
                tgt = _branch_target(ins)
                if tgt is None or tgt not in self.addr2idx:
                    continue
                head = self.addr2idx[tgt]
                if head >= i:
                    continue
                guard = insns[head]
                if head + 1 >= n or guard.mnem != "cmp" or insns[head + 1].mnem not in COND_BRANCHES:
                    raise UnrecognizedStructure("loop head at 0x" + format(guard.addr, "x") + " not a counted guard")
                bcond = insns[head + 1]
                inc = insns[i - 1]
                if inc.mnem != "add" or len(inc.operands) != 3:
                    raise UnrecognizedStructure("loop increment at 0x" + format(inc.addr, "x") + " unrecognized")
                counter = guard.operands[0].reg
                limit = guard.operands[1].reg
                step = inc.operands[2].reg
                if inc.operands[0].reg != counter or inc.operands[1].reg != counter:
                    raise UnrecognizedStructure("loop increment does not advance counter")
                loopctrl.update({counter, limit, step})
                scaffold.update({head, head + 1, i - 1, i})
                loops[head] = dict(
                    body_lo=head + 2,
                    body_hi=i - 1,
                    exit_idx=i + 1,
                    counter=counter,
                    limit=limit,
                    step=step,
                    bcond_idx=head + 1,
                )

        imm_env: Dict[str, int] = {}
        for i, ins in enumerate(insns):
            if ins.mnem == "mov" and ins.operands[0].kind == "reg" and ins.operands[1].kind == "imm":
                imm_env[ins.operands[0].reg] = ins.operands[1].imm
            if i in loops:
                lp = loops[i]
                init = imm_env.get(lp["counter"], 0)
                lim = imm_env.get(lp["limit"], 0)
                stp = imm_env.get(lp["step"], 1)
                lp["trips"] = _count_trips(init, lim, stp)

        for i, ins in enumerate(insns):
            if ins.mnem == "mov" and ins.operands[0].reg in loopctrl and ins.operands[1].kind == "imm":
                scaffold.add(i)

        return BlockMeta(
            scaffold=scaffold,
            loops=loops,
            ldrstr_raw=ldrstr_raw,
            mask_regs=mask_regs,
            loopctrl=loopctrl,
        )

    def _fold_const(self, i: int) -> Tuple[int, int]:
        ins = self.insns[i]
        reg = ins.operands[0].reg
        imm = ins.operands[1].imm
        sh = ins.operands[1].shift_val
        acc = (imm << sh) & MASK64 if sh else imm & MASK64
        j = i + 1
        while j < len(self.insns):
            nx = self.insns[j]
            if nx.mnem == "movk" and nx.operands and nx.operands[0].reg == reg:
                ksh = nx.operands[1].shift_val
                kimm = nx.operands[1].imm & 0xFFFF
                acc = (acc & (MASK64 ^ (0xFFFF << ksh))) | (kimm << ksh)
                acc &= MASK64
                j += 1
            else:
                break
        return _signed64(acc), j

    def _func_param_count(self, lo: int, hi: int) -> int:
        written = set()
        params = set()
        for i in range(lo, hi):
            ins = self.insns[i]
            srcs, dests = self._reg_effect(ins)
            for s in srcs:
                if s is not None and 0 <= s <= 7 and s not in written and s not in params:
                    params.add(s)
            for d in dests:
                if d is not None and 0 <= d <= 7:
                    written.add(d)
        if not params:
            return 0
        return max(params) + 1

    def _reg_effect(self, ins: Insn):
        m = ins.mnem
        srcs = []
        dests = []
        if m in ("ldr",):
            dests.append(ins.operands[0].ri)
            mem = ins.mem()
            if mem:
                srcs += [mem.ri, reg_index(mem.index)]
        elif m in ("str",):
            srcs.append(ins.operands[0].ri)
            mem = ins.mem()
            if mem:
                srcs += [mem.ri, reg_index(mem.index)]
        elif m == "cmp":
            srcs += [ins.operands[0].ri, ins.operands[1].ri]
        elif m in ("stp",):
            srcs += [ins.operands[0].ri, ins.operands[1].ri]
        elif m in ("ldp",):
            dests += [ins.operands[0].ri, ins.operands[1].ri]
        elif m == "bl":
            tgt = _branch_target(ins)
            k = self.func_params.get(tgt, 0) if tgt is not None else 0
            srcs += list(range(k))
            dests.append(0)
        elif m in ("b", "ret", "svc", "adr") or m in COND_BRANCHES:
            pass
        elif m == "movk":
            srcs.append(ins.operands[0].ri)
            dests.append(ins.operands[0].ri)
        else:
            if ins.operands and ins.operands[0].kind == "reg":
                dests.append(ins.operands[0].ri)
            for o in ins.operands[1:]:
                if o.kind == "reg":
                    srcs.append(o.ri)
        return srcs, dests

    def _callees(self, lo: int, hi: int) -> List[int]:
        out_edges = []
        for i in range(lo, hi):
            ins = self.insns[i]
            if ins.mnem == "bl":
                tgt = _branch_target(ins)
                if tgt is not None and tgt in self.func_range:
                    out_edges.append(tgt)
        return out_edges

    def build(self) -> Program:
        self._build_regions()
        self.meta = self._classify()
        labels = self._text_labels()
        if not labels:
            raise UnrecognizedStructure("no entry label")
        boundaries = [a for _, a in labels]
        start_addr = labels[0][1]
        func_addrs = []
        for k, (name, addr) in enumerate(labels):
            lo = self.addr2idx[addr]
            if k + 1 < len(labels):
                hi = self.addr2idx[labels[k + 1][1]]
            else:
                hi = len(self.insns)
            if addr == start_addr:
                self.main_range = (lo, hi)
            else:
                self.func_range[addr] = (lo, hi)
                func_addrs.append(addr)

        order = self._topo_funcs(func_addrs)
        for addr in order:
            lo, hi = self.func_range[addr]
            self.func_returns[addr] = 1
            self.func_params[addr] = self._func_param_count(lo, hi)

        for addr in order:
            lo, hi = self.func_range[addr]
            params = self.func_params[addr]
            returns = self.func_returns[addr]

            def body_fn(param_vids, _lo=lo, _hi=hi):
                env = Env()
                for i, vid in enumerate(param_vids):
                    env.regs["x" + str(i)] = vid
                return self._build_seq(_lo, _hi, env, returns_ctx=returns)

            sub = self.b.func(params, returns, body_fn)
            self.func_sub[addr] = sub

        main_env = Env()
        main_items = self._build_seq(self.main_range[0], self.main_range[1], main_env, returns_ctx=0)
        funcs = [self.func_sub[a] for a in order]
        return self.b.program(main_items, memregions=self.region_nodes, funcs=funcs)

    def _topo_funcs(self, func_addrs: List[int]) -> List[int]:
        visited = set()
        order = []

        def dfs(a):
            if a in visited:
                return
            visited.add(a)
            lo, hi = self.func_range[a]
            for c in self._callees(lo, hi):
                dfs(c)
            order.append(a)

        for a in func_addrs:
            dfs(a)
        return order

    def _build_seq(self, lo: int, hi: int, env: Env, returns_ctx: int) -> List[object]:
        items: List[object] = []
        i = lo
        meta = self.meta
        while i < hi:
            if i in meta.loops:
                i = self._emit_loop(i, env, items, returns_ctx)
                continue
            if i in meta.scaffold:
                i += 1
                continue
            ins = self.insns[i]
            m = ins.mnem
            if m == "b":
                i += 1
                continue
            if m in COND_BRANCHES:
                i = self._emit_if(i, hi, env, items, returns_ctx)
                continue
            if m == "bl":
                self._emit_call(ins, env, items)
                i += 1
                continue
            if m == "ret":
                self._emit_return(env, items, returns_ctx)
                i += 1
                continue
            if m == "cmp":
                node = self.b.cmp(env.get(ins.operands[0].reg), env.get(ins.operands[1].reg))
                items.append(node)
                env.last_flag = out(node)
                i += 1
                continue
            if m in ("subs", "adds"):
                a = env.get(ins.operands[1].reg)
                bb = env.get(ins.operands[2].reg)
                node = self.b.subs(a, bb) if m == "subs" else self.b.adds(a, bb)
                items.append(node)
                env.regs[ins.operands[0].reg] = node.defines[0].vid
                env.last_flag = node.defines[1].vid
                i += 1
                continue
            if m in ("mov", "movz") and len(ins.operands) >= 2 and ins.operands[1].kind == "imm":
                value, nxt = self._fold_const(i)
                node = self.b.const(value)
                items.append(node)
                env.regs[ins.operands[0].reg] = out(node)
                i = nxt
                continue
            if m == "mov" and len(ins.operands) == 2 and ins.operands[1].kind == "reg":
                node = self.b.mov(env.get(ins.operands[1].reg))
                items.append(node)
                env.regs[ins.operands[0].reg] = out(node)
                i += 1
                continue
            if m in UNOPS:
                node = self.b.unop(UNOPS[m], env.get(ins.operands[1].reg))
                items.append(node)
                env.regs[ins.operands[0].reg] = out(node)
                i += 1
                continue
            if m in BINOPS:
                self._require_three_regs(ins)
                node = self.b.binop(BINOPS[m], env.get(ins.operands[1].reg), env.get(ins.operands[2].reg))
                items.append(node)
                env.regs[ins.operands[0].reg] = out(node)
                i += 1
                continue
            if m == "ldr":
                region, raw = self._mem_info(i, ins)
                node = self.b.load(env.get(raw), region)
                items.append(node)
                env.regs[ins.operands[0].reg] = out(node)
                i += 1
                continue
            if m == "str":
                region, raw = self._mem_info(i, ins)
                node = self.b.store(env.get(raw), env.get(ins.operands[0].reg), region)
                items.append(node)
                i += 1
                continue
            raise UnsupportedInstruction(m, ins.addr, "not in Stage-1 subset")
        return items

    def _require_three_regs(self, ins: Insn):
        if len(ins.operands) != 3 or any(o.kind != "reg" for o in ins.operands):
            raise UnsupportedInstruction(ins.mnem, ins.addr, "expected three register operands")
        for o in ins.operands:
            if o.shift_val:
                raise UnsupportedInstruction(ins.mnem, ins.addr, "shifted operand not supported")

    def _mem_info(self, i: int, ins: Insn):
        mem = ins.mem()
        if mem is None or mem.base not in self.region_by_base:
            raise UnrecognizedStructure("load/store base not a known region at 0x" + format(ins.addr, "x"))
        raw = self.meta.ldrstr_raw.get(i)
        if raw is None:
            raise UnrecognizedStructure("load/store missing index idiom at 0x" + format(ins.addr, "x"))
        return self.region_by_base[mem.base], raw

    def _emit_loop(self, head: int, env: Env, items: List[object], returns_ctx: int) -> int:
        lp = self.meta.loops[head]
        body_env = env.copy()
        body = self._build_seq(lp["body_lo"], lp["body_hi"], body_env, returns_ctx)
        loop_sub = self.b.loop(lp["trips"], body)
        items.append(loop_sub)
        return lp["exit_idx"]

    def _emit_if(self, b_idx: int, hi: int, env: Env, items: List[object], returns_ctx: int) -> int:
        ins = self.insns[b_idx]
        cond = CC_MAP.get(ins.cc)
        if cond is None:
            raise UnsupportedInstruction(ins.mnem, ins.addr, "unsupported condition code")
        if env.last_flag is None:
            raise UnrecognizedStructure("conditional branch at 0x" + format(ins.addr, "x") + " without flags")
        tgt = _branch_target(ins)
        if tgt is None or tgt not in self.addr2idx:
            raise UnrecognizedStructure("branch target out of range at 0x" + format(ins.addr, "x"))
        then_idx = self.addr2idx[tgt]
        j = None
        merge = None
        for k in range(b_idx + 1, then_idx):
            kk = self.insns[k]
            if kk.mnem == "b" and k + 1 == then_idx:
                et = _branch_target(kk)
                if et is None or et not in self.addr2idx:
                    raise UnrecognizedStructure("else exit branch out of range at 0x" + format(kk.addr, "x"))
                j = k
                merge = self.addr2idx[et]
                break
        if j is None:
            raise UnrecognizedStructure("if/else structure not recognized at 0x" + format(ins.addr, "x"))
        nzcv = env.last_flag
        if_items = self._build_seq(then_idx, merge, env.copy(), returns_ctx)
        if_sub = self.b.if_(nzcv, cond, if_items)
        items.append(if_sub)
        if j > b_idx + 1:
            else_items = self._build_seq(b_idx + 1, j, env.copy(), returns_ctx)
            else_sub = self.b.else_(if_sub, else_items)
            items.append(else_sub)
        return merge

    def _emit_call(self, ins: Insn, env: Env, items: List[object]):
        tgt = _branch_target(ins)
        if tgt is None or tgt not in self.func_sub:
            raise UnrecognizedStructure("call target not a known function at 0x" + format(ins.addr, "x"))
        k = self.func_params[tgt]
        args = [env.get("x" + str(idx)) for idx in range(k)]
        node = self.b.call(self.func_sub[tgt], args)
        items.append(node)
        if self.func_returns[tgt] >= 1:
            env.regs["x0"] = out(node)

    def _emit_return(self, env: Env, items: List[object], returns_ctx: int):
        vals = [env.get("x0")] if returns_ctx >= 1 else []
        node = self.b.ret(vals)
        items.append(node)


def _count_trips(init: int, limit: int, step: int) -> int:
    if step <= 0:
        return 0
    c = init
    cnt = 0
    while c < limit and cnt < (1 << 20):
        c += step
        cnt += 1
    return cnt


def _seed_id_from_name(path: str) -> int:
    base = os.path.basename(path)
    m = re.match(r"(\d+)", base)
    return int(m.group(1)) if m else 0


def translate(seed_path: str) -> Program:
    insns, elf = load_seed(seed_path)
    seed_id = _seed_id_from_name(seed_path)
    return Translator(insns, elf, seed_id).build()


def seeds_dir() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "seeds")


def corpus_paths(directory: Optional[str] = None) -> List[str]:
    d = directory or seeds_dir()
    return sorted(glob.glob(os.path.join(d, "*.s")))


def translate_corpus(directory: Optional[str] = None) -> List[SeedProgram]:
    results = []
    for path in corpus_paths(directory):
        prog = translate(path)
        results.append(
            SeedProgram(
                seed_id=_seed_id_from_name(path),
                name=os.path.basename(path),
                program=prog,
            )
        )
    return results

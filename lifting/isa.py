from __future__ import annotations

from typing import List

from nodes import CondCode, DataOp

MASK64 = (1 << 64) - 1

CALLER_SAVED = list(range(0, 16))
CALLEE_SAVED_POOL = [19, 20, 21, 22, 23, 24, 25, 26]
VALUE_POOL = CALLER_SAVED + CALLEE_SAVED_POOL
NONCROSS_PREF = CALLER_SAVED + CALLEE_SAVED_POOL
CROSS_PREF = CALLEE_SAVED_POOL

LOOP_COUNTERS = [27, 28]
SCRATCH_A = 16
SCRATCH_B = 17
SCRATCH_C = 18
FP = 29
LR = 30

LIVENESS_CAP = 24
MAX_LOOP_DEPTH = len(LOOP_COUNTERS)

ABI_ARG_REGS = list(range(0, 8))
ABI_RET_REG = 0

BINOP_MNEMONIC = {
    DataOp.ADD: "add",
    DataOp.SUB: "sub",
    DataOp.AND: "and",
    DataOp.ORR: "orr",
    DataOp.EOR: "eor",
    DataOp.MUL: "mul",
    DataOp.LSL: "lslv",
    DataOp.LSR: "lsrv",
}

UNOP_MNEMONIC = {
    DataOp.MOV: "mov",
    DataOp.NEG: "neg",
    DataOp.MVN: "mvn",
}

FLAG_MNEMONIC = {
    DataOp.CMP: "cmp",
    DataOp.SUBS: "subs",
    DataOp.ADDS: "adds",
}

COND_BRANCH = {
    CondCode.EQ: "b.eq",
    CondCode.NE: "b.ne",
    CondCode.LT: "b.lt",
    CondCode.GT: "b.gt",
    CondCode.GE: "b.ge",
    CondCode.LE: "b.le",
}


def xreg(i: int) -> str:
    if i == 31:
        return "sp"
    return "x" + str(i)


def wreg(i: int) -> str:
    return "w" + str(i)


def mov_imm64(reg: int, value: int) -> List[str]:
    v = value & MASK64
    chunks = [(v >> 0) & 0xFFFF, (v >> 16) & 0xFFFF, (v >> 32) & 0xFFFF, (v >> 48) & 0xFFFF]
    lines = ["movz " + xreg(reg) + ", #" + str(chunks[0])]
    for idx, shift in ((1, 16), (2, 32), (3, 48)):
        if chunks[idx] != 0:
            lines.append("movk " + xreg(reg) + ", #" + str(chunks[idx]) + ", lsl #" + str(shift))
    return lines


def addr_into(reg: int, base: int, off: int, tmp: int) -> List[str]:
    if off == 0:
        return ["mov " + xreg(reg) + ", " + xreg(base)]
    if 0 < off < 4096:
        return ["add " + xreg(reg) + ", " + xreg(base) + ", #" + str(off)]
    lines = mov_imm64(tmp, off)
    lines.append("add " + xreg(reg) + ", " + xreg(base) + ", " + xreg(tmp))
    return lines

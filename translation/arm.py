from __future__ import annotations

import os
import struct
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
import capstone.arm64 as a64


class TranslationError(Exception):
    pass


class AssembleError(TranslationError):
    pass


class UnsupportedInstruction(TranslationError):
    def __init__(self, mnemonic: str, address: int, detail: str = ""):
        self.mnemonic = mnemonic
        self.address = address
        self.detail = detail
        msg = "unsupported instruction '" + str(mnemonic) + "' at 0x" + format(address, "x")
        if detail:
            msg += ": " + detail
        super().__init__(msg)


class UnrecognizedStructure(TranslationError):
    pass


@dataclass
class Operand:
    kind: str
    reg: Optional[str] = None
    ri: Optional[int] = None
    imm: Optional[int] = None
    shift_val: int = 0
    base: Optional[str] = None
    index: Optional[str] = None
    disp: int = 0


@dataclass
class Insn:
    idx: int
    addr: int
    mnem: str
    op_str: str
    cc: int
    writeback: bool
    operands: List[Operand] = field(default_factory=list)

    def mem(self) -> Optional[Operand]:
        for o in self.operands:
            if o.kind == "mem":
                return o
        return None


@dataclass
class Symbol:
    name: str
    addr: int
    shndx: int
    kind: int


@dataclass
class ElfImage:
    data: bytes
    text_bytes: bytes
    text_addr: int
    text_shndx: int
    symbols: List[Symbol]
    bss_addr: int
    bss_size: int


def reg_index(name: Optional[str]) -> Optional[int]:
    if name is None:
        return None
    n = name.lower()
    if n in ("xzr", "wzr"):
        return 31
    if n in ("sp", "wsp"):
        return -1
    if n == "lr":
        return 30
    if n == "fp":
        return 29
    if n and n[0] in ("x", "w"):
        try:
            return int(n[1:])
        except ValueError:
            return None
    return None


def _find_tools() -> Tuple[str, str]:
    for asm, ld in (("aarch64-linux-gnu-as", "aarch64-linux-gnu-ld"), ("as", "ld")):
        try:
            subprocess.run([asm, "--version"], capture_output=True, check=True)
            return asm, ld
        except (OSError, subprocess.CalledProcessError):
            continue
    raise AssembleError("no aarch64 assembler available")


def assemble_link(src_path: str) -> bytes:
    asm, ld = _find_tools()
    workdir = tempfile.mkdtemp(prefix="seqir_asm_")
    obj = os.path.join(workdir, "a.o")
    elf = os.path.join(workdir, "a.elf")
    try:
        r = subprocess.run([asm, "-o", obj, src_path], capture_output=True)
        if r.returncode != 0:
            raise AssembleError("assembler failed: " + r.stderr.decode(errors="replace"))
        r = subprocess.run([ld, "-static", "-nostdlib", "-o", elf, obj], capture_output=True)
        if r.returncode != 0:
            raise AssembleError("linker failed: " + r.stderr.decode(errors="replace"))
        with open(elf, "rb") as fh:
            return fh.read()
    finally:
        for p in (obj, elf):
            try:
                os.remove(p)
            except OSError:
                pass
        try:
            os.rmdir(workdir)
        except OSError:
            pass


def parse_elf(data: bytes) -> ElfImage:
    if data[:4] != b"\x7fELF":
        raise AssembleError("not an ELF image")
    e_shoff = struct.unpack_from("<Q", data, 0x28)[0]
    e_shentsize = struct.unpack_from("<H", data, 0x3A)[0]
    e_shnum = struct.unpack_from("<H", data, 0x3C)[0]
    e_shstrndx = struct.unpack_from("<H", data, 0x3E)[0]
    secs = []
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        f = struct.unpack_from("<IIQQQQIIQQ", data, off)
        secs.append(
            dict(name=f[0], typ=f[1], addr=f[3], offset=f[4], size=f[5], link=f[6], entsize=f[9])
        )
    shstr_off = secs[e_shstrndx]["offset"]

    def cstr(base: int, rel: int) -> str:
        end = data.index(b"\x00", base + rel)
        return data[base + rel:end].decode(errors="replace")

    for s in secs:
        s["nm"] = cstr(shstr_off, s["name"])

    text = None
    text_shndx = -1
    bss = None
    for i, s in enumerate(secs):
        if s["nm"] == ".text":
            text = s
            text_shndx = i
        elif s["nm"] == ".bss":
            bss = s
    if text is None:
        raise AssembleError("no .text section")
    text_bytes = data[text["offset"]:text["offset"] + text["size"]]

    symbols: List[Symbol] = []
    symtab = None
    for s in secs:
        if s["nm"] == ".symtab":
            symtab = s
            break
    if symtab is not None:
        strt = secs[symtab["link"]]
        nsym = symtab["size"] // 24
        for i in range(nsym):
            off = symtab["offset"] + i * 24
            st_name, st_info, st_other, st_shndx, st_value, st_size = struct.unpack_from(
                "<IBBHQQ", data, off
            )
            nm = cstr(strt["offset"], st_name)
            if not nm:
                continue
            symbols.append(Symbol(name=nm, addr=st_value, shndx=st_shndx, kind=st_info & 0xF))

    bss_addr = bss["addr"] if bss is not None else 0
    bss_size = bss["size"] if bss is not None else 0
    return ElfImage(
        data=data,
        text_bytes=text_bytes,
        text_addr=text["addr"],
        text_shndx=text_shndx,
        symbols=symbols,
        bss_addr=bss_addr,
        bss_size=bss_size,
    )


_MD = None


def _md() -> Cs:
    global _MD
    if _MD is None:
        md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
        md.detail = True
        _MD = md
    return _MD


def disassemble(text_bytes: bytes, text_addr: int) -> List[Insn]:
    md = _md()
    out: List[Insn] = []
    cursor = text_addr
    produced = []
    for ins in md.disasm(text_bytes, text_addr):
        produced.append(ins)
    consumed = sum(len(i.bytes) for i in produced)
    if consumed != len(text_bytes):
        bad = text_addr + consumed
        raise UnsupportedInstruction("undecodable", bad, "capstone could not decode .text byte")
    for idx, ins in enumerate(produced):
        ops: List[Operand] = []
        for op in ins.operands:
            if op.type == a64.ARM64_OP_REG:
                name = ins.reg_name(op.reg)
                sh = getattr(op, "shift", None)
                ops.append(
                    Operand(kind="reg", reg=name, ri=reg_index(name), shift_val=sh.value if sh else 0)
                )
            elif op.type == a64.ARM64_OP_IMM:
                sh = getattr(op, "shift", None)
                ops.append(Operand(kind="imm", imm=op.imm, shift_val=sh.value if sh else 0))
            elif op.type == a64.ARM64_OP_MEM:
                base = ins.reg_name(op.mem.base) if op.mem.base else None
                index = ins.reg_name(op.mem.index) if op.mem.index else None
                ops.append(
                    Operand(
                        kind="mem",
                        base=base,
                        index=index,
                        disp=op.mem.disp,
                        ri=reg_index(base),
                    )
                )
            else:
                ops.append(Operand(kind="other"))
        out.append(
            Insn(
                idx=idx,
                addr=ins.address,
                mnem=ins.mnemonic,
                op_str=ins.op_str,
                cc=ins.cc,
                writeback=bool(ins.writeback),
                operands=ops,
            )
        )
    return out


def load_seed(src_path: str) -> Tuple[List[Insn], ElfImage]:
    elf = parse_elf(assemble_link(src_path))
    insns = disassemble(elf.text_bytes, elf.text_addr)
    return insns, elf

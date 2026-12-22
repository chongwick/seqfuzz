from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, FrozenSet, Optional, Tuple

from .model import (
    AnyOp,
    ControlOp,
    DataOp,
    NodeKind,
    StructOp,
    ValueType,
)


@dataclass(frozen=True)
class OpSpec:
    op: AnyOp
    name: str
    kind: NodeKind
    operand_types: Tuple[ValueType, ...]
    defines_types: Tuple[ValueType, ...]
    sets_flags: bool
    mnemonic: str
    has_body: bool
    variadic_operands: Optional[ValueType]
    variadic_defines: Optional[ValueType]
    struct_dep_target: Optional[AnyOp]
    swap_set: FrozenSet
    attr_keys: Tuple[str, ...]


SWAP_ARITH = frozenset({DataOp.ADD, DataOp.SUB, DataOp.AND, DataOp.ORR, DataOp.EOR})
SWAP_SHIFT = frozenset({DataOp.LSL, DataOp.LSR})
SWAP_FLAGS = frozenset({DataOp.CMP, DataOp.SUBS, DataOp.ADDS})
SWAP_UNARY = frozenset({DataOp.MOV, DataOp.NEG, DataOp.MVN})

_SWAP_SETS = (SWAP_ARITH, SWAP_SHIFT, SWAP_FLAGS, SWAP_UNARY)

_I = ValueType.INT64
_F = ValueType.NZCV


def _swap_of(op: AnyOp) -> FrozenSet:
    for s in _SWAP_SETS:
        if op in s:
            return s
    return frozenset({op})


def _spec(
    op,
    kind,
    operand_types=(),
    defines_types=(),
    sets_flags=False,
    mnemonic="",
    has_body=False,
    variadic_operands=None,
    variadic_defines=None,
    struct_dep_target=None,
    attr_keys=(),
):
    return OpSpec(
        op=op,
        name=op.name,
        kind=kind,
        operand_types=tuple(operand_types),
        defines_types=tuple(defines_types),
        sets_flags=sets_flags,
        mnemonic=mnemonic,
        has_body=has_body,
        variadic_operands=variadic_operands,
        variadic_defines=variadic_defines,
        struct_dep_target=struct_dep_target,
        swap_set=_swap_of(op),
        attr_keys=tuple(attr_keys),
    )


_SPECS = [
    _spec(DataOp.CONST, NodeKind.DATA, (), (_I,), mnemonic="MOVZ/MOVK seq", attr_keys=("imm",)),
    _spec(DataOp.ADD, NodeKind.DATA, (_I, _I), (_I,), mnemonic="ADD Xd,Xa,Xb"),
    _spec(DataOp.SUB, NodeKind.DATA, (_I, _I), (_I,), mnemonic="SUB Xd,Xa,Xb"),
    _spec(DataOp.AND, NodeKind.DATA, (_I, _I), (_I,), mnemonic="AND Xd,Xa,Xb"),
    _spec(DataOp.ORR, NodeKind.DATA, (_I, _I), (_I,), mnemonic="ORR Xd,Xa,Xb"),
    _spec(DataOp.EOR, NodeKind.DATA, (_I, _I), (_I,), mnemonic="EOR Xd,Xa,Xb"),
    _spec(DataOp.MUL, NodeKind.DATA, (_I, _I), (_I,), mnemonic="MUL Xd,Xa,Xb"),
    _spec(DataOp.LSL, NodeKind.DATA, (_I, _I), (_I,), mnemonic="LSLV Xd,Xa,Xb"),
    _spec(DataOp.LSR, NodeKind.DATA, (_I, _I), (_I,), mnemonic="LSRV Xd,Xa,Xb"),
    _spec(DataOp.MOV, NodeKind.DATA, (_I,), (_I,), mnemonic="MOV Xd,Xa"),
    _spec(DataOp.NEG, NodeKind.DATA, (_I,), (_I,), mnemonic="NEG Xd,Xa"),
    _spec(DataOp.MVN, NodeKind.DATA, (_I,), (_I,), mnemonic="MVN Xd,Xa"),
    _spec(DataOp.CMP, NodeKind.DATA, (_I, _I), (_F,), sets_flags=True, mnemonic="CMP Xa,Xb"),
    _spec(DataOp.SUBS, NodeKind.DATA, (_I, _I), (_I, _F), sets_flags=True, mnemonic="SUBS Xd,Xa,Xb"),
    _spec(DataOp.ADDS, NodeKind.DATA, (_I, _I), (_I, _F), sets_flags=True, mnemonic="ADDS Xd,Xa,Xb"),
    _spec(DataOp.LOAD, NodeKind.DATA, (_I,), (_I,), mnemonic="LDR Xd,[base, elem]", struct_dep_target=StructOp.MEMREGION),
    _spec(DataOp.STORE, NodeKind.DATA, (_I, _I), (), mnemonic="STR Xv,[base, elem]", struct_dep_target=StructOp.MEMREGION),
    _spec(StructOp.MEMREGION, NodeKind.STRUCT, (), (), mnemonic="reserved buffer", attr_keys=("size", "init")),
    _spec(ControlOp.IF, NodeKind.CONTROL, (_F,), (), mnemonic="B.cond skeleton", has_body=True, attr_keys=("cond_code",)),
    _spec(ControlOp.ELSE, NodeKind.CONTROL, (), (), mnemonic="paired branch", has_body=True, struct_dep_target=ControlOp.IF),
    _spec(ControlOp.COUNTED_LOOP, NodeKind.CONTROL, (), (), mnemonic="counter-reg loop", has_body=True, attr_keys=("trips",)),
    _spec(ControlOp.FUNC, NodeKind.CONTROL, (), (), mnemonic="isolated proc", has_body=True, variadic_defines=_I, attr_keys=("params", "returns")),
    _spec(ControlOp.CALL, NodeKind.CONTROL, (), (), mnemonic="BL + ABI", variadic_operands=_I, variadic_defines=_I, struct_dep_target=ControlOp.FUNC),
    _spec(ControlOp.RETURN, NodeKind.CONTROL, (), (), mnemonic="epilogue + RET", variadic_operands=_I),
]


OPTABLE: Dict[AnyOp, OpSpec] = {s.op: s for s in _SPECS}

STAGE1_OPS = tuple(OPTABLE.keys())


def spec(op: AnyOp) -> OpSpec:
    return OPTABLE[op]


def kind_of(op: AnyOp) -> NodeKind:
    return OPTABLE[op].kind


def arity(op: AnyOp) -> Optional[int]:
    s = OPTABLE[op]
    if s.variadic_operands is not None:
        return None
    return len(s.operand_types)


def defines_arity(op: AnyOp) -> Optional[int]:
    s = OPTABLE[op]
    if s.variadic_defines is not None:
        return None
    return len(s.defines_types)


def operand_types(op: AnyOp) -> Tuple[ValueType, ...]:
    return OPTABLE[op].operand_types


def defines_types(op: AnyOp) -> Tuple[ValueType, ...]:
    return OPTABLE[op].defines_types


def sets_flags(op: AnyOp) -> bool:
    return OPTABLE[op].sets_flags


def mnemonic(op: AnyOp) -> str:
    return OPTABLE[op].mnemonic


def has_body(op: AnyOp) -> bool:
    return OPTABLE[op].has_body


def swap_set(op: AnyOp) -> FrozenSet:
    return OPTABLE[op].swap_set


def struct_dep_target(op: AnyOp) -> Optional[AnyOp]:
    return OPTABLE[op].struct_dep_target


def is_data(op: AnyOp) -> bool:
    return OPTABLE[op].kind is NodeKind.DATA


def is_control(op: AnyOp) -> bool:
    return OPTABLE[op].kind is NodeKind.CONTROL


def is_struct(op: AnyOp) -> bool:
    return OPTABLE[op].kind is NodeKind.STRUCT


def all_ops() -> Tuple[AnyOp, ...]:
    return STAGE1_OPS


def ops_by_kind(kind: NodeKind) -> Tuple[AnyOp, ...]:
    return tuple(op for op, s in OPTABLE.items() if s.kind is kind)

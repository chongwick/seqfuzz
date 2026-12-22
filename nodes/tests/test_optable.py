from __future__ import annotations

from nodes import optable
from nodes.model import ControlOp, DataOp, NodeKind, StructOp, ValueType


def test_all_stage1_ops_present():
    expected = set(DataOp) | set(StructOp) | set(ControlOp)
    assert set(optable.OPTABLE.keys()) == expected


def test_const_shape():
    s = optable.spec(DataOp.CONST)
    assert s.operand_types == ()
    assert s.defines_types == (ValueType.INT64,)
    assert "imm" in s.attr_keys
    assert s.sets_flags is False


def test_binary_arith_arity_and_types():
    for op in (DataOp.ADD, DataOp.SUB, DataOp.AND, DataOp.ORR, DataOp.EOR, DataOp.MUL):
        assert optable.arity(op) == 2
        assert optable.operand_types(op) == (ValueType.INT64, ValueType.INT64)
        assert optable.defines_types(op) == (ValueType.INT64,)
        assert optable.sets_flags(op) is False


def test_flag_setters():
    assert optable.defines_types(DataOp.CMP) == (ValueType.NZCV,)
    assert optable.defines_types(DataOp.SUBS) == (ValueType.INT64, ValueType.NZCV)
    assert optable.defines_types(DataOp.ADDS) == (ValueType.INT64, ValueType.NZCV)
    for op in (DataOp.CMP, DataOp.SUBS, DataOp.ADDS):
        assert optable.sets_flags(op) is True


def test_if_takes_nzcv_only():
    assert optable.operand_types(ControlOp.IF) == (ValueType.NZCV,)
    assert optable.kind_of(ControlOp.IF) is NodeKind.CONTROL


def test_memregion_is_struct():
    assert optable.kind_of(StructOp.MEMREGION) is NodeKind.STRUCT
    assert optable.is_struct(StructOp.MEMREGION)


def test_swap_sets():
    assert optable.swap_set(DataOp.ADD) == {DataOp.ADD, DataOp.SUB, DataOp.AND, DataOp.ORR, DataOp.EOR}
    assert optable.swap_set(DataOp.LSL) == {DataOp.LSL, DataOp.LSR}
    assert optable.swap_set(DataOp.CMP) == {DataOp.CMP, DataOp.SUBS, DataOp.ADDS}
    assert optable.swap_set(DataOp.MOV) == {DataOp.MOV, DataOp.NEG, DataOp.MVN}
    assert optable.swap_set(DataOp.MUL) == {DataOp.MUL}


def test_struct_dep_targets():
    assert optable.struct_dep_target(DataOp.LOAD) is StructOp.MEMREGION
    assert optable.struct_dep_target(DataOp.STORE) is StructOp.MEMREGION
    assert optable.struct_dep_target(ControlOp.CALL) is ControlOp.FUNC
    assert optable.struct_dep_target(ControlOp.ELSE) is ControlOp.IF


def test_has_body():
    for op in (ControlOp.IF, ControlOp.ELSE, ControlOp.COUNTED_LOOP, ControlOp.FUNC):
        assert optable.has_body(op) is True
    for op in (ControlOp.CALL, ControlOp.RETURN, DataOp.ADD, StructOp.MEMREGION):
        assert optable.has_body(op) is False


def test_variadic_ops():
    assert optable.arity(ControlOp.CALL) is None
    assert optable.arity(ControlOp.RETURN) is None
    assert optable.defines_arity(ControlOp.FUNC) is None
    assert optable.defines_arity(ControlOp.CALL) is None

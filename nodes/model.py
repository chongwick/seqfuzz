from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Union


MAX_TRIPS = 4096
MAX_FUNC_PARAMS = 8
MAX_FUNC_RETURNS = 1
DEFAULT_INSTR_BUDGET = 1 << 16
INT64_MIN = -(1 << 63)
INT64_MAX = (1 << 63) - 1


class ValueType(enum.Enum):
    INT64 = enum.auto()
    NZCV = enum.auto()


class NodeKind(enum.Enum):
    DATA = "data"
    CONTROL = "control"
    STRUCT = "struct"


class DataOp(enum.Enum):
    CONST = enum.auto()
    ADD = enum.auto()
    SUB = enum.auto()
    AND = enum.auto()
    ORR = enum.auto()
    EOR = enum.auto()
    MUL = enum.auto()
    LSL = enum.auto()
    LSR = enum.auto()
    MOV = enum.auto()
    NEG = enum.auto()
    MVN = enum.auto()
    CMP = enum.auto()
    SUBS = enum.auto()
    ADDS = enum.auto()
    LOAD = enum.auto()
    STORE = enum.auto()


class StructOp(enum.Enum):
    MEMREGION = enum.auto()


class ControlOp(enum.Enum):
    IF = enum.auto()
    ELSE = enum.auto()
    COUNTED_LOOP = enum.auto()
    FUNC = enum.auto()
    CALL = enum.auto()
    RETURN = enum.auto()


class CondCode(enum.Enum):
    EQ = enum.auto()
    NE = enum.auto()
    LT = enum.auto()
    GT = enum.auto()
    GE = enum.auto()
    LE = enum.auto()


AnyOp = Union[DataOp, StructOp, ControlOp]


@dataclass
class Provenance:
    seed_id: Optional[int] = None
    origin_node_id: Optional[int] = None


@dataclass
class Value:
    vid: int
    type: ValueType
    def_node: int
    version: int = 0


@dataclass
class Node:
    nid: int
    kind: NodeKind
    op: AnyOp
    data_deps: List[int] = field(default_factory=list)
    struct_deps: List[int] = field(default_factory=list)
    defines: List[Value] = field(default_factory=list)
    attrs: Dict[str, Any] = field(default_factory=dict)
    prov: Provenance = field(default_factory=Provenance)


@dataclass
class Subsequence:
    head: Node
    body: List[Any] = field(default_factory=list)


@dataclass
class Program:
    main: List[Any] = field(default_factory=list)
    memregions: List[Node] = field(default_factory=list)
    funcs: List[Subsequence] = field(default_factory=list)
    budget: int = DEFAULT_INSTR_BUDGET
    entry_meta: Dict[str, Any] = field(default_factory=dict)


Item = Union[Node, Subsequence]
Sequence = List[Item]

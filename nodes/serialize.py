from __future__ import annotations

import enum
import json
import pickle
from typing import Any

from .model import (
    CondCode,
    ControlOp,
    DataOp,
    Node,
    NodeKind,
    Program,
    Provenance,
    StructOp,
    Subsequence,
    Value,
    ValueType,
)


_ENUMS = {
    c.__name__: c
    for c in (ValueType, NodeKind, DataOp, StructOp, ControlOp, CondCode)
}


def to_jsonable(o: Any) -> Any:
    if isinstance(o, bool) or o is None or isinstance(o, (int, float, str)):
        return o
    if isinstance(o, enum.Enum):
        return {"__e__": type(o).__name__, "n": o.name}
    if isinstance(o, Provenance):
        return {"__t__": "Provenance", "seed_id": o.seed_id, "origin_node_id": o.origin_node_id}
    if isinstance(o, Value):
        return {
            "__t__": "Value",
            "vid": o.vid,
            "type": to_jsonable(o.type),
            "def_node": o.def_node,
            "version": o.version,
        }
    if isinstance(o, Node):
        return {
            "__t__": "Node",
            "nid": o.nid,
            "kind": to_jsonable(o.kind),
            "op": to_jsonable(o.op),
            "data_deps": [to_jsonable(x) for x in o.data_deps],
            "struct_deps": [to_jsonable(x) for x in o.struct_deps],
            "defines": [to_jsonable(x) for x in o.defines],
            "attrs": to_jsonable(o.attrs),
            "prov": to_jsonable(o.prov),
        }
    if isinstance(o, Subsequence):
        return {
            "__t__": "Subsequence",
            "head": to_jsonable(o.head),
            "body": [to_jsonable(x) for x in o.body],
        }
    if isinstance(o, Program):
        return {
            "__t__": "Program",
            "main": [to_jsonable(x) for x in o.main],
            "memregions": [to_jsonable(x) for x in o.memregions],
            "funcs": [to_jsonable(x) for x in o.funcs],
            "budget": o.budget,
            "entry_meta": to_jsonable(o.entry_meta),
        }
    if isinstance(o, tuple):
        return {"__tuple__": [to_jsonable(x) for x in o]}
    if isinstance(o, list):
        return [to_jsonable(x) for x in o]
    if isinstance(o, dict):
        return {"__m__": {k: to_jsonable(v) for k, v in o.items()}}
    raise TypeError("unserializable object: " + repr(type(o)))


def from_jsonable(o: Any) -> Any:
    if isinstance(o, list):
        return [from_jsonable(x) for x in o]
    if not isinstance(o, dict):
        return o
    if "__e__" in o:
        return _ENUMS[o["__e__"]][o["n"]]
    if "__tuple__" in o:
        return tuple(from_jsonable(x) for x in o["__tuple__"])
    if "__m__" in o:
        return {k: from_jsonable(v) for k, v in o["__m__"].items()}
    tag = o.get("__t__")
    if tag == "Provenance":
        return Provenance(seed_id=o["seed_id"], origin_node_id=o["origin_node_id"])
    if tag == "Value":
        return Value(
            vid=o["vid"],
            type=from_jsonable(o["type"]),
            def_node=o["def_node"],
            version=o["version"],
        )
    if tag == "Node":
        return Node(
            nid=o["nid"],
            kind=from_jsonable(o["kind"]),
            op=from_jsonable(o["op"]),
            data_deps=[from_jsonable(x) for x in o["data_deps"]],
            struct_deps=[from_jsonable(x) for x in o["struct_deps"]],
            defines=[from_jsonable(x) for x in o["defines"]],
            attrs=from_jsonable(o["attrs"]),
            prov=from_jsonable(o["prov"]),
        )
    if tag == "Subsequence":
        return Subsequence(
            head=from_jsonable(o["head"]),
            body=[from_jsonable(x) for x in o["body"]],
        )
    if tag == "Program":
        return Program(
            main=[from_jsonable(x) for x in o["main"]],
            memregions=[from_jsonable(x) for x in o["memregions"]],
            funcs=[from_jsonable(x) for x in o["funcs"]],
            budget=o["budget"],
            entry_meta=from_jsonable(o["entry_meta"]),
        )
    return {k: from_jsonable(v) for k, v in o.items()}


def serialize(program: Program) -> bytes:
    return pickle.dumps(program, protocol=pickle.HIGHEST_PROTOCOL)


def deserialize(blob: bytes) -> Program:
    return pickle.loads(blob)


def serialize_json(program: Program, indent=None) -> str:
    return json.dumps(to_jsonable(program), indent=indent, sort_keys=True)


def deserialize_json(text: str) -> Program:
    return from_jsonable(json.loads(text))


def to_dict(program: Program) -> Any:
    return to_jsonable(program)


def from_dict(obj: Any) -> Program:
    return from_jsonable(obj)

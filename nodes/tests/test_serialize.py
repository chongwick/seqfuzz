from __future__ import annotations

from nodes import (
    deserialize,
    deserialize_json,
    serialize,
    serialize_json,
    validate,
)
from nodes.serialize import from_jsonable, to_jsonable
from nodes.tests.common import full_program


def test_program_is_valid():
    assert validate(full_program()).ok


def test_pickle_round_trip_lossless():
    p = full_program()
    blob = serialize(p)
    q = deserialize(blob)
    assert q == p
    assert validate(q).ok


def test_json_round_trip_lossless():
    p = full_program()
    text = serialize_json(p)
    q = deserialize_json(text)
    assert q == p
    assert validate(q).ok


def test_json_is_text_and_stable():
    p = full_program()
    t1 = serialize_json(p)
    t2 = serialize_json(deserialize_json(t1))
    assert isinstance(t1, str)
    assert t1 == t2


def test_provenance_preserved():
    p = full_program()
    first = p.main[0]
    assert first.prov.seed_id == 7
    assert first.prov.origin_node_id == first.nid
    q = deserialize_json(serialize_json(p))
    assert q.main[0].prov.seed_id == 7
    assert q.main[0].prov.origin_node_id == first.nid
    r = deserialize(serialize(p))
    assert r.main[0].prov == first.prov


def test_jsonable_dict_bridge():
    p = full_program()
    assert from_jsonable(to_jsonable(p)) == p

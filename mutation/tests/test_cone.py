from __future__ import annotations

import copy

import pytest

from nodes import Builder, ControlOp, StructOp, Subsequence, collect_nodes, out

from mutation.cone import cone
from mutation.ids import IdCounter
from mutation.tree import index, subtree

from .common import assert_valid, nids, rich_program, snapshot, vids


def _all_copied(result):
    items = result.memregions + result.funcs + result.items
    return [n for item in items for n in subtree(item)]


def _attach(program, result):
    grown = copy.deepcopy(program)
    grown.memregions.extend(result.memregions)
    grown.funcs.extend(result.funcs)
    grown.main.extend(result.items)
    return grown


def _main_roots(program):
    slots = index(program)
    return [s.node.nid for s in slots.values() if s.func is None and s.node.op is not ControlOp.FUNC]


@pytest.mark.parametrize("root", _main_roots(rich_program()))
def test_cone_of_every_main_node_is_fresh_closed_and_valid(root):
    program = rich_program()
    before = snapshot(program)
    result = cone(program, root)
    assert snapshot(program) == before

    copied = _all_copied(result)
    new_nids = [n.nid for n in copied]
    new_vids = [v.vid for n in copied for v in n.defines]
    assert len(new_nids) == len(set(new_nids))
    assert len(new_vids) == len(set(new_vids))
    assert min(new_nids) > max(nids(program))
    assert not set(new_vids) & vids(program)
    assert not result.external
    for node in copied:
        assert set(node.data_deps) <= set(new_vids)
        assert set(node.struct_deps) <= set(new_nids)
        assert all(v.def_node == node.nid and v.version == 0 for v in node.defines)
    assert result.nid_map[root] in new_nids
    assert_valid(_attach(program, result))


def test_cone_contains_data_and_struct_union():
    program = rich_program()
    tail = program.main[-1]
    result = cone(program, tail.nid)
    ops = {n.op for n in _all_copied(result)}
    assert {ControlOp.CALL, ControlOp.FUNC, StructOp.MEMREGION} <= ops
    assert len(result.funcs) == 2
    assert len(result.memregions) == 1


def test_cone_provenance():
    program = rich_program()
    originals = {n.nid: n for n in collect_nodes(program)}
    result = cone(program, program.main[-1].nid)
    reverse = {new: old for old, new in result.nid_map.items()}
    for node in _all_copied(result):
        assert node.prov.origin_node_id == reverse[node.nid]
        assert node.prov.seed_id == originals[reverse[node.nid]].prov.seed_id == 11
        assert node.op is originals[reverse[node.nid]].op


def test_cone_of_else_pulls_paired_if():
    program = rich_program()
    else_sub = next(i for i in program.main if isinstance(i, Subsequence) and i.head.op is ControlOp.ELSE)
    result = cone(program, else_sub.head.nid)
    heads = [i.head.op for i in result.items if isinstance(i, Subsequence)]
    assert heads == [ControlOp.IF, ControlOp.ELSE]
    assert result.items[-1].head.struct_deps == [result.items[-2].head.nid]
    assert_valid(_attach(program, result))


def test_cone_of_node_inside_func_keeps_params_external():
    program = rich_program()
    inner = program.funcs[0]
    target = inner.body[2]
    params = {v.vid for v in inner.head.defines}
    result = cone(program, target.nid)
    assert result.external == params
    assert not result.funcs
    grown = copy.deepcopy(program)
    grown.memregions.extend(result.memregions)
    grown.funcs[0].body[3:3] = result.items
    assert_valid(grown)


def test_shared_counter_never_collides():
    program = rich_program()
    counter = IdCounter.from_program(program)
    first = cone(program, program.main[-1].nid, counter)
    second = cone(program, program.main[-1].nid, counter)
    assert not set(first.nid_map.values()) & set(second.nid_map.values())
    assert not set(first.vid_map.values()) & set(second.vid_map.values())
    assert_valid(_attach(_attach(program, first), second))


def test_cone_of_subsequence_with_internal_root_listed_twice():
    b = Builder()
    a = b.const(1)
    body = b.add(out(a), out(a))
    loop = b.loop(2, [body])
    program = b.program(main=[a, loop])
    result = cone(program, [body.nid, loop.head.nid])
    assert len(_all_copied(result)) == 3
    assert_valid(_attach(program, result))

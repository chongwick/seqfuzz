from __future__ import annotations

import random

from nodes import Builder, serialize

from mutation import MUTATIONS, apply, mutate

from .common import assert_valid, changed_nids, rich_program, snapshot


def test_every_returned_mutant_validates():
    kinds = set()
    for seed in range(400):
        rng = random.Random(seed)
        program = rich_program()
        for _ in range(8):
            before = snapshot(program)
            result = apply(program, rng)
            assert result is not None
            mutant, lineage = result
            assert_valid(mutant)
            assert snapshot(program) == before
            assert changed_nids(program, mutant)
            kinds.add(lineage.kind)
            program = mutant
    assert kinds == set(MUTATIONS)


def test_same_seed_same_mutant():
    first = mutate(rich_program(), random.Random(5))
    second = mutate(rich_program(), random.Random(5))
    assert serialize(first[0]) == serialize(second[0])
    assert first[1] == second[1]


def test_empty_program_yields_none():
    assert mutate(Builder().program(main=[]), random.Random(0)) is None

from __future__ import annotations

from typing import Iterable, Optional

from nodes import Program

from .dataflow import CONST, OPERAND, OPERATOR, replace_const, replace_operand, replace_operator
from .lineage import Mutant
from .splice import SPLICE, splice

MUTATIONS = {
    SPLICE: splice,
    OPERATOR: replace_operator,
    OPERAND: replace_operand,
    CONST: replace_const,
}


def mutate(
    program: Program,
    rng,
    kinds: Optional[Iterable[str]] = None,
    max_attempts: int = 16,
) -> Optional[Mutant]:
    names = list(MUTATIONS if kinds is None else kinds)
    for _ in range(max_attempts if names else 0):
        result = MUTATIONS[rng.choice(names)](program, rng)
        if result is not None:
            return result
    return None


apply = mutate

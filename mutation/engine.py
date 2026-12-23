from dataclasses import dataclass, field

from mutation import controlflow, dataflow, values
from mutation.dataflow import Source
from nodes.base import LANGUAGES
from nodes.program import Program
from nodes.validate import validate

OPERATORS = {
    "splice_dataflow": dataflow.splice_dataflow,
    "replace_operator": dataflow.replace_operator,
    "swap_operands": dataflow.swap_operands,
    "replace_operand": values.replace_operand,
    "splice_controlflow": controlflow.splice_controlflow,
    "replace_condition": controlflow.replace_condition,
    "replace_body": controlflow.replace_body,
    "wrap_in_loop": controlflow.wrap_in_loop,
    "duplicate_statement": controlflow.duplicate_statement,
    "delete_statement": controlflow.delete_statement,
}
USES_SOURCE = ("splice_dataflow", "splice_controlflow", "replace_condition", "replace_body",
               "wrap_in_loop")
GROWS = USES_SOURCE + ("duplicate_statement",)


class MutationError(Exception):
    pass


def default_weights():
    return {
        "splice_dataflow": 5.0,
        "replace_operator": 2.0,
        "swap_operands": 1.0,
        "replace_operand": 4.0,
        "splice_controlflow": 4.0,
        "replace_condition": 1.5,
        "replace_body": 1.5,
        "wrap_in_loop": 1.0,
        "duplicate_statement": 1.0,
        "delete_statement": 1.0,
    }


@dataclass
class MutationConfig:
    min_operators: int = 1
    max_operators: int = 4
    weights: dict = field(default_factory=default_weights)
    max_nodes: int = 2000
    cross_language_bias: float = 0.7
    self_splice_probability: float = 0.2
    rewire_probability: float = 0.4
    guard_loops: bool = True
    loop_bound: int = 1000
    attempts: int = 12


def pick_source(program, donors, rng, config):
    everyone = [Source(i, d) for i, d in enumerate(donors)]
    if not everyone or rng.random() < config.self_splice_probability:
        return Source(None, program)
    foreign = [s for s in everyone if s.program.origin != program.origin]
    if foreign and rng.random() < config.cross_language_bias:
        return rng.choice(foreign)
    return rng.choice(everyone)


def attempt(program, name, source, rng, config, profiles):
    candidate = program.clone()
    local = source.index is None
    target = OPERATORS[name](candidate, Source(None, candidate) if local else source, rng, config)
    if target is None:
        return None
    candidate.prune()
    if config.guard_loops:
        target["guards"] = controlflow.guard_loops(candidate, profiles, config.loop_bound,
                                                   bool(target.get("rewired")))
        candidate.prune()
    if len(candidate.nodes) > max(config.max_nodes, len(program.nodes)) or validate(candidate):
        return None
    entry = {
        "name": name,
        "target": target,
        "donor_index": source.index,
        "donor_origin": None if local else source.program.origin,
    }
    return candidate, entry


def step(program, donors, rng, config):
    full = len(program.nodes) >= config.max_nodes
    names = [n for n in OPERATORS if config.weights.get(n, 0) > 0 and not (full and n in GROWS)]
    if not names:
        return None
    weights = [config.weights[n] for n in names]
    profiles = controlflow.loop_profiles(program, config.loop_bound) if config.guard_loops else {}
    own = Source(None, program)
    for _ in range(config.attempts):
        name = rng.choices(names, weights)[0]
        source = pick_source(program, donors, rng, config) if name in USES_SOURCE else own
        result = attempt(program, name, source, rng, config, profiles)
        if result is not None:
            return result
    for name in names:
        sources = [own]
        if name in USES_SOURCE:
            sources += [Source(i, d) for i, d in enumerate(donors)]
        for source in sources:
            result = attempt(program, name, source, rng, config, profiles)
            if result is not None:
                return result
    return None


def count_origins(program):
    counts = {language: 0 for language in LANGUAGES}
    for node in program.nodes.values():
        counts[node.origin] += 1
    return counts


def mutate(program, donors, rng, config=None):
    config = config or MutationConfig()
    current = Program.from_json(program.to_json())
    current.prune()
    entries = []
    for _ in range(rng.randint(config.min_operators, config.max_operators)):
        result = step(current, donors, rng, config)
        if result is None:
            break
        current, entry = result
        entries.append(entry)
    if not entries:
        raise MutationError("no mutation operator applies to this program")
    return current, {"operators": entries, "origins": count_origins(current)}

import json
import random
import time
from pathlib import Path

import pytest

from lifting.base import lift
from mutation import controlflow, engine
from mutation.dataflow import Source
from mutation.engine import OPERATORS, MutationConfig, MutationError, mutate
from nodes.program import Program
from nodes.validate import validate
from testing.tests.debug_emitter import DebugEmitter
from translation.builder import Builder

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "ir"
FIXTURES = {p.stem: Program.load(p) for p in sorted(ROOT.glob("*.json"))}
PROGRAMS = list(FIXTURES.values())
LANGUAGES = ("php", "js", "ruby")
CONTROL_OPERATORS = ("splice_controlflow", "replace_condition", "replace_body", "wrap_in_loop",
                     "duplicate_statement", "delete_statement")
PARENTS = {"ElseIf": "If", "Else": "If", "Catch": "Try", "Finally": "Try"}


def only(*names, **options):
    options.setdefault("min_operators", 1)
    options.setdefault("max_operators", 1)
    return MutationConfig(weights={n: 1.0 for n in names}, **options)


def pruned(program):
    twin = Program.from_json(program.to_json())
    twin.prune()
    return twin.dumps()


def check_chains(program):
    checked = 0
    bodies = {}
    for place in program.sequences(library=True):
        if place.seq.role == "body":
            bodies[place.seq.head] = place
    for head, place in bodies.items():
        node = program.nodes[head]
        if node.KIND in PARENTS:
            first = bodies[node.structural[0]]
            assert program.nodes[first.seq.head].KIND == PARENTS[node.KIND]
            assert first.parent is place.parent
            checked += 1
        elif node.KIND in ("Case", "Default", "Method"):
            assert place.parent is bodies[node.structural[0]].seq
            checked += 1
    return checked


def lift_any(program, seed):
    target = LANGUAGES[seed % 3]
    assert lift(program, target, DebugEmitter(target))


@pytest.mark.parametrize("name", OPERATORS)
def test_each_operator(name):
    before = [p.dumps() for p in PROGRAMS]
    applied = 0
    for index, program in enumerate(PROGRAMS):
        for seed in range(5):
            try:
                result, record = mutate(program, PROGRAMS, random.Random(seed), only(name))
            except MutationError:
                continue
            applied += 1
            assert validate(result) == []
            assert result.dumps() != pruned(program)
            assert [o["name"] for o in record["operators"]] == [name]
            assert json.loads(json.dumps(record)) == record
            assert sum(record["origins"].values()) == len(result.nodes)
            check_chains(result)
            lift_any(result, index + seed)
    assert applied >= 5
    assert [p.dumps() for p in PROGRAMS] == before


def test_determinism():
    different = 0
    for program in PROGRAMS:
        reloaded = Program.loads(program.dumps())
        first = mutate(program, PROGRAMS, random.Random(7))
        second = mutate(reloaded, PROGRAMS, random.Random(7))
        other = mutate(program, PROGRAMS, random.Random(8))
        assert first[0].dumps() == second[0].dumps()
        assert first[1] == second[1]
        different += first[0].dumps() != other[0].dumps()
    assert different >= len(PROGRAMS) - 1


@pytest.mark.parametrize("name", ["splice_dataflow", "splice_controlflow"])
def test_cross_language(name):
    donors = [p for p in PROGRAMS
              if {n.origin for n in p.nodes.values()} in ({"php"}, {"ruby"})]
    config = only(name, self_splice_probability=0.0)
    for program in (p for p in PROGRAMS if p.origin == "js" and set(
            n.origin for n in p.nodes.values()) == {"js"}):
        for seed in range(10):
            result, record = mutate(program, donors, random.Random(seed), config)
            assert sum(count > 0 for count in record["origins"].values()) > 1
            entry = record["operators"][0]
            assert entry["donor_origin"] == donors[entry["donor_index"]].origin
            assert validate(result) == []


def test_all_languages_mix():
    program = FIXTURES["for_loop"]
    donors = [p for p in PROGRAMS if p.origin != "js"]
    config = only("splice_dataflow", "splice_controlflow", min_operators=8, max_operators=8,
                  self_splice_probability=0.0)
    mixed = [mutate(program, donors, random.Random(s), config)[1]["origins"] for s in range(20)]
    assert any(all(m[lang] for lang in LANGUAGES) for m in mixed)


def test_chains_survive():
    rng = random.Random(11)
    config = only(*CONTROL_OPERATORS)
    checked = 0
    for _ in range(2000):
        result, _ = mutate(rng.choice(PROGRAMS), rng.sample(PROGRAMS, 4), rng, config)
        assert validate(result) == []
        checked += check_chains(result)
    assert checked > 1000


def test_bulk(capsys):
    rng = random.Random(1234)
    before = [p.dumps() for p in PROGRAMS]
    spent = 0.0
    steps = 0
    nodes = 0
    for seed in range(10000):
        program = rng.choice(PROGRAMS)
        donors = rng.sample(PROGRAMS, 5)
        start = time.perf_counter()
        result, record = mutate(program, donors, random.Random(seed))
        spent += time.perf_counter() - start
        steps += len(record["operators"])
        nodes += len(result.nodes)
        assert validate(result) == []
        lift_any(result, seed)
    assert [p.dumps() for p in PROGRAMS] == before
    with capsys.disabled():
        print(f"\nbulk: 10000 mutate calls, {steps} operators, mean {nodes / 10000:.0f} nodes, "
              f"{10000 / spent:.0f} calls/s, {steps / spent:.0f} operators/s")


def test_lineages(capsys):
    config = MutationConfig(max_nodes=300)
    largest = max(len(p.nodes) for p in PROGRAMS)
    assert largest <= config.max_nodes
    sizes = []
    spent = 0.0
    pool = list(PROGRAMS)
    for lineage in range(100):
        rng = random.Random(lineage)
        program = rng.choice(PROGRAMS)
        for generation in range(20):
            donors = rng.sample(pool, 5)
            start = time.perf_counter()
            program, _ = mutate(program, donors, rng, config)
            spent += time.perf_counter() - start
            assert validate(program) == []
            assert len(program.nodes) <= config.max_nodes
            check_chains(program)
            lift_any(program, generation)
        sizes.append(len(program.nodes))
        pool.append(program)
    with capsys.disabled():
        print(f"\nlineages: 2000 mutate calls, final nodes mean {sum(sizes) / 100:.0f} "
              f"max {max(sizes)}, {2000 / spent:.0f} calls/s")


def while_loop(endless):
    b = Builder("php")
    b.bind("i", b.literal(0))
    loop = b.control("While")
    with b.body(loop):
        with b.body(loop, role="cond"):
            test = b.data("BinaryOp", (b.lookup("i"), b.literal(5)), op="lt")
        b.set_operands(loop, (test,))
        b.emit(b.data("Print", (b.lookup("i"),)))
        if not endless:
            b.emit(b.data("UpdateOp", (b.lookup("i"),), op="post_inc"))
    return b.finish()


def guards(program):
    return [g for _, _, g in controlflow.loop_profiles(program, 1000).values()]


def test_guard_on_endless_loop():
    program = while_loop(True)
    assert controlflow.guard_loops(program, {}, 1000) == 1
    assert validate(program) == []
    assert guards(program) == [True]
    assert [k for k in ("UpdateOp", "If", "Break")
            if any(n.KIND == k for n in program.nodes.values())] == ["UpdateOp", "If", "Break"]
    text = lift(program, "php", DebugEmitter("php"))
    assert "= 1000" in text and "break" in text
    assert controlflow.guard_loops(program, {}, 1000) == 0


def test_guard_leaves_progressing_loops_alone():
    program = while_loop(False)
    before = program.dumps()
    assert controlflow.guard_loops(program, {}, 1000) == 0
    assert program.dumps() == before


@pytest.mark.parametrize("enabled", [True, False])
def test_guard_through_engine(enabled):
    host = Builder("js")
    host.emit(host.data("Print", (host.literal("host"),)))
    config = only("splice_controlflow", guard_loops=enabled, self_splice_probability=0.0)
    result, record = mutate(host.finish(), [while_loop(True)], random.Random(0), config)
    assert validate(result) == []
    assert guards(result) == [enabled]
    assert record["operators"][0]["target"].get("guards", 0) == int(enabled)


def test_guard_when_progress_is_deleted():
    program = while_loop(False)
    profiles = controlflow.loop_profiles(program, 1000)
    loop = next(p.seq for p in program.sequences() if p.seq.role == "body")
    update = next(i for i in loop.items if not hasattr(i, "items")
                  and program.nodes[i].KIND == "UpdateOp")
    loop.items.remove(update)
    assert controlflow.guard_loops(program, profiles, 1000) == 1
    program.prune()
    assert validate(program) == []


def test_spliced_loop_keeps_its_counter_outside():
    b = Builder("js")
    b.emit(b.data("Print", (b.literal("host"),)))
    config = only("splice_controlflow", self_splice_probability=0.0, rewire_probability=0.0)
    result, _ = mutate(b.finish(), [while_loop(False)], random.Random(3), config)
    loop = next(p for p in result.sequences() if p.seq.role == "body")
    at = next(i for i, item in enumerate(loop.parent.items) if item is loop.seq)
    counter = result.nodes[loop.parent.items[at - 1]]
    assert counter.KIND == "Literal" and counter.attrs["value"] == 0


def test_invalid_steps_are_discarded(monkeypatch):
    def broken(program, source, rng, config):
        program.root.items.append(10 ** 9)
        node = program.new_node("UnaryOp", attrs={"op": "neg"})
        program.root.items[-1] = node.nid
        return {}

    monkeypatch.setitem(engine.OPERATORS, "replace_operator", broken)
    config = only("replace_operator", "replace_operand", min_operators=3, max_operators=3)
    result, record = mutate(PROGRAMS[0], [], random.Random(1), config)
    assert validate(result) == []
    assert {o["name"] for o in record["operators"]} == {"replace_operand"}


def test_nothing_applicable():
    with pytest.raises(MutationError):
        mutate(Program("php"), [], random.Random(0))


def test_node_cap_stops_growth():
    program = FIXTURES["operators"]
    config = MutationConfig(max_nodes=10)
    for seed in range(50):
        result, _ = mutate(program, PROGRAMS, random.Random(seed), config)
        assert len(result.nodes) <= len(program.nodes)


def test_own_source_without_donors():
    for name in ("splice_controlflow", "replace_body", "replace_condition", "wrap_in_loop"):
        source = FIXTURES["nested_control"]
        candidate = source.clone()
        for seed in range(20):
            trial = candidate.clone()
            target = OPERATORS[name](trial, Source(None, trial), random.Random(seed),
                                     MutationConfig())
            if target is not None:
                trial.prune()
                assert validate(trial) == []
                check_chains(trial)

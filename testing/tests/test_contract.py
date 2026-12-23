import re
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from lifting.base import LiftError, adapt, lift, missing_emitters
from nodes import registry
from nodes.base import INT_BOUND, KINDS, LANGUAGES, Node
from nodes.ops import BINARY, COMPOUND, OPS, same_arity
from nodes.program import Program, Seq
from nodes.validate import validate
from testing.runners.base import Runner
from testing.runners.registry import WORK_ROOT, get_runner
from testing.tests import make_fixtures
from testing.tests.debug_emitter import DebugEmitter
from translation.builder import Builder
from testing.triage import classify
from translation.errors import TranslationError

ROOT = Path(__file__).resolve().parents[2]
PATHS = sorted(Path(make_fixtures.FIXTURES).glob("*.json"))
NAMES = [p.stem for p in PATHS]


def load(name):
    return Program.load(Path(make_fixtures.FIXTURES) / f"{name}.json")


def text_of(program, target="js", **options):
    return lift(program, target, DebugEmitter(target, **options))


def test_fixtures_match_their_generator():
    built = make_fixtures.build_all()
    assert sorted(built) == NAMES
    for name, program in built.items():
        assert load(name) == program


@pytest.mark.parametrize("name", NAMES)
def test_round_trip_and_validity(name):
    program = load(name)
    assert validate(program) == []
    again = Program.loads(program.dumps())
    assert again == program
    assert again.dumps() == program.dumps()
    assert program.clone() == program


def test_every_kind_has_a_fixture():
    seen = {n.KIND for name in NAMES for n in load(name).nodes.values()}
    assert seen == set(registry.REGISTRY)


def find(program, kind):
    return next(program.nodes[n] for n in sorted(program.nodes) if program.nodes[n].KIND == kind)


def break_headless(p):
    p.root.items.append(Seq(None, role="body"))


def break_data_head(p):
    p.control_seqs()[0].head = find(p, "Literal").nid


def break_slot_range(p):
    find(p, "BinaryOp").operands[0] = len(p.slots) + 5


def break_slot_target(p):
    p.slots[0] = 99999


def break_link(p):
    find(p, "Param").structural[0] = 99999


def break_link_kind(p):
    find(p, "Param").structural[0] = find(p, "Literal").nid


def break_operand_count(p):
    find(p, "BinaryOp").operands.pop()


def break_missing_attr(p):
    del find(p, "BinaryOp").attrs["op"]


def break_unknown_attr(p):
    find(p, "BinaryOp").attrs["extra"] = 1


def break_choice(p):
    find(p, "BinaryOp").attrs["op"] = "+"


def break_json(p):
    find(p, "Literal").attrs["value"] = float("nan")


def break_double_item(p):
    p.root.items.append(find(p, "Return").nid)


def break_control_item(p):
    p.root.items.append(find(p, "Func").nid)


def break_cycle(p):
    node = find(p, "BinaryOp")
    p.slots[node.operands[0]] = node.nid


def break_jump_operand(p):
    p.slots[find(p, "BinaryOp").operands[0]] = find(p, "Return").nid


def break_role(p):
    p.control_seqs()[0].items.append(Seq(p.control_seqs()[0].head, role="step"))


def break_missing_body(p):
    p.root.items = [i for i in p.root.items if not isinstance(i, Seq)]


BREAKERS = {
    break_headless: "without a head",
    break_data_head: "not a control node",
    break_slot_range: "is not a slot",
    break_slot_target: "missing node",
    break_link: "does not resolve",
    break_link_kind: "expected Func",
    break_operand_count: "bad operand count",
    break_missing_attr: "missing attr op",
    break_unknown_attr: "unknown attr extra",
    break_choice: "bad value",
    break_json: "not JSON-clean",
    break_double_item: "two places",
    break_control_item: "listed as an item",
    break_cycle: "operand cycle",
    break_jump_operand: "has no value",
    break_role: "no sequence role",
    break_missing_body: "without a body sequence",
}


@pytest.mark.parametrize("breaker", BREAKERS, ids=lambda f: f.__name__)
def test_validate_catches(breaker):
    program = load("function_call")
    breaker(program)
    assert any(BREAKERS[breaker] in p for p in validate(program))


@pytest.mark.parametrize("name", NAMES)
def test_absorb_remaps(name):
    target = load("class_and_object")
    donor = load(name)
    before = donor.dumps()
    old_nodes, old_slots = set(target.nodes), len(target.slots)
    old_vars = {n.var for n in target.nodes.values()}
    remap = target.absorb(donor)
    assert donor.dumps() == before
    assert validate(target) == []
    assert not old_nodes & set(remap["nodes"].values())
    assert not old_vars & set(remap["vars"].values())
    assert len(target.slots) == old_slots + len(donor.slots)
    for old, node in donor.nodes.items():
        new = target.nodes[remap["nodes"][old]]
        assert new.attrs == node.attrs and new.KIND == node.KIND
        assert target.operand_nids(new) == [remap["nodes"][n] for n in donor.operand_nids(node)]
        assert new.var == remap["vars"][node.var]
    target.attach(remap["root"], target.root, 0)
    assert validate(target) == []
    assert len(target.library) == len(donor.library)
    target.prune()
    assert validate(target) == []


@pytest.mark.parametrize("target", LANGUAGES)
@pytest.mark.parametrize("name", NAMES)
def test_lift_is_repeatable_and_pure(name, target):
    program = load(name)
    before = program.dumps()
    first = text_of(program, target)
    assert text_of(program, target) == first
    assert program.dumps() == before
    text_of(program, target, inline_literals=True, toplevel_kinds=frozenset(("Func", "Class")))


def undefined_names(text):
    defined = set()
    problems = []
    for line in text.split("\n"):
        head = re.match(r"\s*(?:let )?(v\d+) = ", line)
        body = line[head.end():] if head else line
        params = re.search(r"(?:function|closure|constructor|method|catch|proc| do | as )[^(]*"
                           r"\(([^)]*)\)", line)
        if params:
            defined.update(re.findall(r"v\d+", params.group(1)))
        uses = re.findall(r"\bv\d+\b", body)
        problems.extend(u for u in uses if u not in defined)
        if head:
            defined.add(head.group(1))
    return problems


@pytest.mark.parametrize("target", LANGUAGES)
@pytest.mark.parametrize("name", NAMES)
def test_names_are_defined_before_use(name, target):
    assert undefined_names(text_of(load(name), target)) == []


def carrier(kind):
    names = [n for n in NAMES if any(x.KIND == kind for x in load(n).nodes.values())]
    return [(load(n), x) for n in names for x in sorted(load(n).nodes)
            if load(n).nodes[x].KIND == kind]


@pytest.mark.parametrize("kind", registry.all_dialect_kinds())
def test_degrade_yields_core_or_none(kind):
    for program, nid in carrier(kind):
        for target in LANGUAGES:
            work = program.clone()
            node = work.nodes[nid]
            parts = node.degrade(target, work)
            if node.is_native(target):
                assert parts is None
                continue
            if parts is None:
                continue
            assert sum(isinstance(p, Node) and p.nid == nid for p in parts) == 1
            for part in parts:
                if isinstance(part, Node):
                    assert part.is_core()
                else:
                    for place in part.walk():
                        assert work.nodes[place.seq.head].is_core()
                        assert all(isinstance(i, Seq) or work.nodes[i].is_core()
                                   for i in place.seq.items)
            work.replace(nid, parts)
            assert validate(work) == []


@pytest.mark.parametrize("target", LANGUAGES)
@pytest.mark.parametrize("name", NAMES)
def test_adapt_leaves_only_native_nodes(name, target):
    work = adapt(load(name), target)
    assert all(n.is_native(target) for n in work.nodes.values())


def test_debug_emitter_is_complete():
    for lang in LANGUAGES:
        assert missing_emitters(DebugEmitter(lang)) == []

    class Partial(DebugEmitter):
        expr_BinaryOp = None
        close_While = None
        emit_Retry = None

    assert missing_emitters(Partial("js")) == ["expr_BinaryOp", "close_While"]
    assert "emit_Retry" in missing_emitters(Partial("ruby"))


def test_resolver_runs_before_degrade():
    seen = []

    def resolver(node, target, program, pool):
        seen.append((node.KIND, target, pool))
        return [KINDS["Literal"](node.nid, node.origin, node.var,
                                 attrs={"type": "str", "value": "swap"})] \
            if node.KIND == "Symbol" else None

    text = lift(load("ruby_dialect"), "php", DebugEmitter("php"), pool="P", resolver=resolver)
    assert "'swap'" in text and ":ok?" not in text
    assert ("Symbol", "php", "P") in seen


def test_loop_condition_is_reevaluated():
    text = text_of(load("reassign_in_loop"))
    assert re.search(r"while \(v\d+ lt 10\)", text)
    text = text_of(load("loop_statement_condition"), "ruby")
    assert "while TRUE" in text
    assert text.index("shift") > text.index("while TRUE")


def test_versions_share_one_name():
    text = text_of(load("reassign_straight"), "php")
    names = re.findall(r"(?:let )?(v\d+) = ", text)
    assert len([n for n in names if n == names[0]]) == 3


def test_break_level_gets_a_label():
    text = text_of(load("labeled_jumps"))
    label = re.search(r"continue (L\d+)", text).group(1)
    assert f"{label}: while" in text
    assert re.search(r"break L\d+", text)


def test_forward_function_with_capture_is_hoisted():
    text = text_of(load("forward_and_nested_functions"), isolated_kinds=frozenset())
    assert text.index("function late") < text.index("late(1)" if "late(1)" in text else "print")


def test_out_of_scope_capture_is_rebuilt_locally():
    text = text_of(load("spliced_out_of_scope"), "php")
    function = text[text.index("function fact"):text.index("\nend")]
    assert "closure" in function


def test_orphans_are_inlined():
    program = load("reassign_in_branch")
    head = next(s for s in program.control_seqs() if program.nodes[s.head].KIND == "If")
    program.detach(head)
    program.library.append(head)
    assert validate(program) == []
    text = text_of(program)
    assert "else" not in text


def test_mutual_nesting_does_not_recurse_forever():
    b = Builder("js")
    head = b.control("Closure")
    with b.body(head):
        value = b.data("Call", (b.literal(1),), dynamic=True)
        b.emit(value)
    b.bind("f", head)
    program = b.finish()
    program.slots[program.nodes[value].operands[0]] = head
    assert validate(program) == []
    assert "closure" in text_of(program)


def test_illegal_jumps_are_dropped():
    b = Builder("ruby")
    b.jump("Break")
    b.jump("Retry")
    b.jump("Return", (b.literal(3),))
    assert text_of(b.finish(), "ruby") == "program\nend program\n"


def test_deep_expressions_lift():
    b = Builder("php")
    value = b.literal(0)
    for _ in range(3000):
        value = b.data("BinaryOp", (value, b.literal(1)), op="add")
    b.bind("x", value)
    assert text_of(b.finish()).count("add") == 3000


def test_wrong_target_is_rejected():
    with pytest.raises(LiftError):
        lift(load("literals"), "php", DebugEmitter("js"))


def test_visible_data():
    program = load("for_loop")
    loop = next(s for s in program.control_seqs() if program.nodes[s.head].KIND == "For")
    shown = {program.nodes[n.nid].var for n in program.visible_data(loop)}
    assert len(shown) >= 2
    program = load("function_call")
    func = next(s for s in program.control_seqs() if program.nodes[s.head].KIND == "Func")
    inside = program.visible_data(func)
    assert inside and all(program.locate(n.nid)[0] is func for n in inside)


def test_would_cycle():
    program = load("reassign_straight")
    node = find(program, "Assign")
    assert program.would_cycle(node.operands[0], node.nid)
    assert not program.would_cycle(node.operands[0], find(program, "Literal").nid)


def test_builder_scopes():
    b = Builder("js")
    b.bind("x", b.literal(1))
    outer = b.lookup("x")
    with b.body(b.control("If", (outer,))):
        b.bind("x", b.literal(2), local=True)
        assert b.node(b.lookup("x")).var != b.node(outer).var
    assert b.lookup("x") == outer
    func = b.control("Func", name="f")
    with b.body(func):
        assert b.lookup("x") is None
        assert b.lookup_outer("x") == outer
    closure = b.control("Closure")
    with b.body(closure):
        b.bind("x", b.literal(3))
        assert b.node(b.lookup("x")).var == b.node(outer).var
    assert b.lookup("x") == outer
    b.finish()


def test_builder_reports_problems():
    b = Builder("js")
    b.emit(b.data("BinaryOp", (b.literal(1),), op="add"))
    with pytest.raises(TranslationError) as caught:
        b.finish()
    assert caught.value.problems
    with pytest.raises(TranslationError):
        b.data("Nope")


def test_ops():
    assert set(COMPOUND) <= set(BINARY)
    for op in OPS:
        assert same_arity(op)
        assert all(OPS[o].arity == OPS[op].arity for o in same_arity(op))


def test_readme_table_is_current():
    readme = (ROOT / "nodes" / "README.md").read_text(encoding="utf-8")
    assert registry.markdown() in readme


def declarations(text, name):
    return re.findall(rf"let {name} = ", text)


def variable(program, kind="Literal"):
    return f"v{find(program, kind).var}"


def test_compound_assignment_in_a_for_step_is_kept():
    program = load("for_compound_step")
    name = variable(program)
    for target in LANGUAGES:
        text = text_of(program, target)
        after = text[text.index("\nstep\n"):]
        assert f"{name} = ({name} add " in after


def test_step_item_used_by_another_runs_once():
    b = Builder("js")
    b.bind("i", b.literal(0))
    head = b.control("For")
    with b.body(head):
        with b.body(head, role="step"):
            first = b.emit(b.data("UpdateOp", (b.lookup("i"),), op="post_inc"))
            b.emit(b.data("Print", (first,)))
            b.emit(b.data("UnaryOp", (first,), op="neg"))
        with b.body(b.control("If", (b.lookup("i"),))):
            b.jump("Break")
    assert text_of(b.finish()).count("post_inc") == 1


@pytest.mark.parametrize("inline", (False, True))
@pytest.mark.parametrize("name,target", [
    ("closure_capture", "js"), ("closure_capture", "php"), ("closure_capture", "ruby"),
    ("function_updates_captured", "js"), ("block_updates_captured", "ruby"),
    ("block_updates_captured", "js"), ("block_updates_captured", "php"),
])
def test_captured_variables_are_declared_once(name, target, inline):
    program = getattr(make_fixtures, name)()
    text = text_of(program, target, isolated_kinds=frozenset(), inline_literals=inline)
    shared = variable(program)
    assert len(declarations(text, shared)) == 1
    assert f"\nlet {shared} = " in text
    assert len(re.findall(rf"\b{shared} = ", text)) == 2


def spread_of(b, value):
    return b.data("Spread", (value,))


@pytest.mark.parametrize("kind", ("Call", "New"))
def test_spread_callee_prints_its_operand(kind):
    b = Builder("js")
    b.bind("f", b.literal("f"))
    b.bind("a", b.data("ArrayLit"))
    b.emit(b.data(kind, (spread_of(b, b.lookup("f")), spread_of(b, b.lookup("a"))), dynamic=True))
    text = text_of(b.finish())
    assert text.count("...") == 1 and re.search(r"v\d+\(\.\.\.v\d+\)", text)


def test_mutated_spread_is_a_variable():
    b = Builder("js")
    b.emit(b.data("UpdateOp", (spread_of(b, b.literal(None)),), op="post_inc"))
    b.emit(b.data("IndexStore", (spread_of(b, b.special("EMPTY_ARRAY")), b.literal(1)),
                  append=True))
    text = text_of(b.finish(), inline_literals=True)
    assert re.search(r"post_inc\(v\d+\)", text)
    assert re.search(r"\(v\d+\[\] = 1\)", text)


def test_class_items_follow_the_class():
    b = Builder("ruby")
    base = b.control("Class", name="Base")
    child = b.control("Class", (), (base,), name="Child", parent="Base")
    b.declare_class("Base", base)
    b.declare_class("Child", child)
    with b.body(base):
        b.emit(b.new("Base"))
        b.emit(b.new("Child"))
    with b.body(child):
        pass
    program = b.finish()
    for hoisted in (False, True):
        if hoisted:
            outer = Builder("ruby")
            with outer.body(outer.control("If", (outer.literal(True),))):
                outer.emit(outer.literal(1))
            holder = outer.finish()
            remap = holder.absorb(program)
            holder.attach(remap["root"], holder.control_seqs()[0])
            program = holder
        text = text_of(program, "ruby", toplevel_kinds=frozenset(("Class",)))
        assert text.index("class Base") < text.index("new Base")
        assert text.index("class Base") < text.index("class Child") < text.index("new Child")


@pytest.mark.parametrize("kind", ("int", "bigint"))
@pytest.mark.parametrize("sign", (1, -1))
def test_huge_literals_are_clamped(kind, sign):
    b = Builder("ruby")
    nid = b.emit(b.data("Literal", type=kind, value=sign * 10 ** 5000))
    program = b.finish()
    assert program.nodes[nid].attrs["value"] == sign * INT_BOUND
    assert Program.loads(program.dumps()) == program


@pytest.mark.parametrize("damage", [
    lambda p, huge: find(p, "Literal").attrs.update(value=huge),
    lambda p, huge: find(p, "Destructure").attrs["keys"].__setitem__(0, huge),
    lambda p, huge: find(p, "Destructure").operands.__setitem__(0, huge),
    lambda p, huge: p.slots.__setitem__(0, huge),
    lambda p, huge: p.root.items.append(huge),
    lambda p, huge: setattr(find(p, "Literal"), "var", huge),
    lambda p, huge: setattr(p, "origin", huge),
    lambda p, huge: setattr(p, "version", huge),
    lambda p, huge: p.nodes.__setitem__(huge, find(p, "Literal")),
    lambda p, huge: setattr(find(p, "Literal"), "operands", None),
], ids=["value", "key", "operand", "slot", "item", "var", "origin", "version", "nid", "none"])
def test_validate_rejects_without_crashing(damage):
    program = load("destructure")
    damage(program, 10 ** 5000)
    assert validate(program)


def test_class_interfaces():
    b = Builder("php")
    with b.body(b.control("Class", name="Bag", interfaces=["Countable", "ArrayAccess"])):
        pass
    program = b.finish()
    assert find(Program.loads(program.dumps()), "Class").attrs["interfaces"] == [
        "Countable", "ArrayAccess"]
    find(program, "Class").attrs["interfaces"] = [1]
    assert any("interfaces" in p for p in validate(program))
    old = load("class_and_object").to_json()
    for node in old["nodes"]:
        node["attrs"].pop("interfaces", None)
    assert Program.from_json(old) == load("class_and_object")


def test_copies_do_not_share_attrs():
    program = load("class_and_object")
    before = program.dumps()
    for twin in (program.clone(), Program.from_json(program.to_json())):
        assert twin == program
        nested = next(n for n in twin.nodes.values() if n.KIND == "Class" and n.attrs["props"])
        nested.attrs["props"][0]["name"] = "changed"
        nested.operands.clear()
        assert program.dumps() == before
        assert twin != program


def block_with_switch(level, kind="Break"):
    b = Builder("ruby")
    block = b.control("Block")
    with b.body(block):
        b.param(block, "x")
        head = b.control("Switch", (b.lookup("x"),))
        with b.body(head):
            with b.body(b.control("Case", (b.literal(1),), (head,))):
                b.jump(kind, level=level)
        b.emit(b.literal("after"))
    b.emit(b.data("MethodCall", (b.literal(3), block), name="times", block=True))
    return b.finish()


@pytest.mark.parametrize("kind,level,expected", [
    ("Break", 1, "Switch"), ("Break", 2, "Block"), ("Break", 9, "Block"),
    ("Continue", 1, "Block"), ("Continue", 2, "Block"),
])
def test_block_is_a_jump_target(kind, level, expected):
    seen = []

    class Spy(DebugEmitter):
        def jump(self, word, ctx):
            seen.append(ctx.target_kind)
            return super().jump(word, ctx)

    program = block_with_switch(level, kind)
    lift(program, "ruby", Spy("ruby"))
    assert seen == [expected]
    text = text_of(program, "js")
    assert ("return" in text) == (expected == "Block")


class PythonRunner(Runner):
    language = "js"
    extension = ".py"
    binary_env_var = "SEQFUZZ_TEST_PYTHON"
    default_binary = sys.executable

    def command(self, path):
        return [self.binary(), str(path)]

    def syntax_check(self, path):
        return True


@pytest.mark.parametrize("source,status,signal", [
    ("print('hi')", "ok", None),
    ("raise SystemExit(3)", "error", None),
    ("import time\nprint('x', flush=True)\ntime.sleep(60)", "timeout", "SIGKILL"),
    ("import subprocess, time\nsubprocess.Popen(['sleep', '60'])\ntime.sleep(60)", "timeout",
     "SIGKILL"),
    ("import os, signal\nos.kill(os.getpid(), signal.SIGSEGV)", "crash", "SIGSEGV"),
    ("import os, signal\nos.kill(os.getpid(), signal.SIGTERM)", "error", "SIGTERM"),
    ("import sys\nsys.stderr.write('==1==ERROR: AddressSanitizer: x\\n' + 'y' * 99999)",
     "sanitizer", None),
    ("while True: print('z' * 1000)", "timeout", "SIGKILL"),
    ("import os, sys\nprint('harmless', file=sys.stderr, flush=True)\nos.abort()", "error",
     "SIGABRT"),
    *(("import os, sys\nprint('harmless', file=sys.stderr, flush=True)\n"
       f"os.kill(os.getpid(), {int(getattr(signal, name))})", "crash", name)
      for name in ("SIGSEGV", "SIGBUS", "SIGFPE")),
])
def test_runner(tmp_path, source, status, signal, monkeypatch):
    monkeypatch.setattr(PythonRunner, "benign_aborts", ("harmless",))
    path = tmp_path / "case.py"
    path.write_text(source)
    result = PythonRunner().run(path, timeout=1.0)
    assert (result.status, result.signal) == (status, signal)
    assert len(result.stdout_tail) <= Runner.tail_bytes
    assert result.duration < 10


def test_runner_cwd(tmp_path):
    path = tmp_path / "case.py"
    path.write_text("import os\nprint(os.getcwd())")
    assert PythonRunner().run(path, cwd=tmp_path).stdout_tail.strip() == str(tmp_path)
    assert PythonRunner().run(path).stdout_tail.strip() == str(Path.cwd())
    script = tmp_path / "case.js"
    script.write_text("console.log(process.cwd())")
    assert get_runner("js").run(str(script), cwd=tmp_path).stdout_tail.strip() == str(tmp_path)


def test_benign_text_does_not_hide_a_segfault(tmp_path):
    script = tmp_path / "case.js"
    script.write_text("try{(function f(){f()})()}catch(e){console.error(e.message)} "
                      "process.kill(process.pid,'SIGSEGV'); setTimeout(() => {}, 1000)")
    result = get_runner("js").run(str(script))
    assert "Maximum call stack" in result.stderr_tail
    assert (result.status, result.signal) == ("crash", "SIGSEGV")
    assert classify(result, "js") is not None


def test_generated_programs_run_outside_the_repository():
    assert ROOT not in WORK_ROOT.parents


def test_read_only_mode_is_wired():
    script = (ROOT / "testing/docker/run.sh").read_text(encoding="utf-8")
    start = script.index('if [ "${SEQFUZZ_READONLY:-}" = "1" ]')
    mode = script[start:script.index("\nelse\n", start)]
    assert '"$repo_root:/work' not in mode
    assert 'mount_read_only "$repo_root" /work\n' in mode
    assert 'mount_read_only "$repo_root/testing" /work/testing\n' in mode
    assert '"$repo_root/testing/data:/work/testing/data"' in mode
    assert subprocess.run(["bash", "-n", str(ROOT / "testing/docker/run.sh")]).returncode == 0

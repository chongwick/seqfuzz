import json
import random
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from lifting import js
from lifting.base import missing_emitters
from nodes.base import KINDS
from nodes.ops import BINARY, COMPOUND, SPECIALS, UNARY, UPDATE
from nodes.program import Program, Seq
from nodes.validate import validate
from translation.builder import Builder

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = sorted((ROOT / "testing" / "fixtures" / "ir").glob("*.json"))
WORK = ROOT / "testing" / "data" / "work" / "lift_js"
STRESS_PROGRAMS = 300
STRESS_SEED = 20240607

CHECKER = """
const fs = require("fs");
const vm = require("vm");
const { Module } = require("module");
const bad = [];
for (const path of fs.readFileSync(0, "utf8").split("\\n").filter(Boolean)) {
    const text = fs.readFileSync(path, "utf8");
    for (const source of [Module.wrap(text), text]) {
        try {
            new vm.Script(source, { filename: path });
        } catch (error) {
            bad.push([path, String(error.stack).split("\\n").slice(0, 5).join("\\n")]);
            break;
        }
    }
}
console.log(JSON.stringify(bad));
"""


def write(name, text):
    WORK.mkdir(parents=True, exist_ok=True)
    path = WORK / f"{name}.js"
    path.write_text(text, encoding="utf-8")
    return path


def node_check(path):
    done = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True, timeout=60)
    return done.returncode == 0, done.stderr


def check_many(paths):
    done = subprocess.run(["node", "-e", CHECKER], input="\n".join(map(str, paths)),
                          capture_output=True, text=True, timeout=600, check=True)
    return json.loads(done.stdout)


def run(path):
    return subprocess.run(["node", str(path)], capture_output=True, text=True,
                          errors="replace", timeout=10)


def outcome(builder, name):
    program = builder.finish() if isinstance(builder, Builder) else builder
    path = write(name, js.lift_program(program))
    good, problem = node_check(path)
    assert good, problem
    done = run(path)
    assert done.returncode == 0, done.stderr
    return done.stdout


def show(b, *nids):
    b.emit(b.data("Print", nids, newline=True))


def shown_json(b, nid):
    encoder = b.data("VarRef", scope="global", name="JSON")
    show(b, b.data("MethodCall", (encoder, nid), name="stringify"))


def test_nothing_is_missing():
    assert missing_emitters(js.Emitter()) == []


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_fixture_is_valid_and_deterministic(path):
    program = Program.load(path)
    before = program.dumps()
    text = js.lift_program(program)
    assert text == js.lift_program(Program.load(path))
    assert program.dumps() == before
    good, problem = node_check(write(path.stem, text))
    assert good, problem


def test_fixtures_execute():
    statuses = {}
    for path in FIXTURES:
        done = run(write(path.stem, js.lift_program(Program.load(path))))
        assert "SyntaxError" not in done.stderr, f"{path.stem}\n{done.stderr}"
        assert done.returncode in (0, 1), f"{path.stem}: {done.returncode}"
        statuses[path.stem] = done.returncode
    passed = [name for name, code in statuses.items() if code == 0]
    print(f"{len(passed)}/{len(statuses)} fixtures exit 0; others: "
          f"{sorted(set(statuses) - set(passed))}")
    assert len(passed) >= len(statuses) - 2


@pytest.mark.parametrize("name, expected", (
    ("reassign_straight", "now a string 1\n"),
    ("reassign_in_branch", "2 only here\n"),
    ("reassign_in_loop", "45 45\n"),
    ("for_loop", "90\n"),
    ("loop_statement_condition", "1\n2\n"),
    ("do_while", "0\n"),
    ("foreach_nested", "b 4\n"),
    ("switch_case", "b\n"),
    ("closure_capture", "6\n6\n"),
    ("destructure", "2 1 [ 3, 4 ]\n"),
    ("interpolation", "hello world x3\n"),
    ("generators", "1\nundefined\n2\n"),
    ("labeled_jumps", "4 0\n"),
))
def test_fixture_output(name, expected):
    program = Program.load(ROOT / "testing" / "fixtures" / "ir" / f"{name}.json")
    actual = outcome(program, name)
    if name == "generators":
        assert actual.splitlines()[0] == "1" and actual.splitlines()[-1] == "2"
    else:
        assert actual == expected


def test_string_escapes_round_trip():
    texts = ["it's \"quoted\" `tick` ${x} $", "back\\slash \\n \\", "line\nfeed\r\t\0\b\f\v",
             "\u2028\u2029\ue000", "caf\u00e9 \U0001f600 \ud800", "*/ // <!-- -->", "1\x002"]
    b = Builder("js")
    for text in texts:
        shown_json(b, b.literal(text))
        shown_json(b, b.data("StrInterp", (b.literal("$"), b.literal(1)),
                             parts=[text, None, text, "$", None, "{x}"]))
    raw = bytes(range(256))
    shown_json(b, b.literal(raw))
    lines = [json.loads(line) for line in outcome(b, "escapes").split("\n")[:-1]]
    expected = []
    for text in texts:
        expected += [text, f"{text}${text}$1{{x}}"]
    assert lines == expected + [raw.decode("latin-1")]


def test_numbers():
    b = Builder("js")
    values = [0, -7, 1.5, -2.5, 1e300, 1e-7, 2 ** 31]
    shown_json(b, b.data("ArrayLit", [b.literal(v) for v in values]))
    show(b, b.data("BinaryOp", (b.literal(-2), b.literal(2)), op="pow"),
         b.data("MethodCall", (b.literal(5),), name="toFixed"),
         b.data("Literal", type="bigint", value=-2 ** 70),
         b.data("Literal", type="int", value=10 ** 50))
    first, second = outcome(b, "numbers").splitlines()
    assert json.loads(first) == values
    assert second == "4 5 -1180591620717411303424n 1e+50"


@pytest.mark.parametrize("op, expected", (
    ("add", 17), ("sub", 7), ("mul", 60), ("div", 2.4), ("mod", 2), ("pow", 248832),
    ("concat", "125"), ("eq", False), ("ne", True), ("strict_eq", False), ("strict_ne", True),
    ("lt", False), ("le", False), ("gt", True), ("ge", True), ("cmp", 1), ("and", 5), ("or", 12),
    ("xor", False), ("bit_and", 4), ("bit_or", 13), ("bit_xor", 9), ("shl", 384), ("shr", 0),
    ("ushr", 0), ("coalesce", 12)))
def test_binary_operator(op, expected):
    b = Builder("js")
    b.bind("a", b.literal(12))
    b.bind("b", b.literal(5))
    results = [b.data("BinaryOp", (b.lookup("a"), b.lookup("b")), op=op)]
    if op in COMPOUND:
        b.bind("c", b.lookup("a"))
        b.bind("c", b.data("Assign", (b.lookup("b"), b.lookup("c")), op=op))
        b.bind("other", b.data("Assign", (b.lookup("b"), b.lookup("a")), op=op))
        b.bind("items", b.data("ArrayLit", (b.lookup("a"),)))
        results += [b.lookup("c"), b.lookup("other"),
                    b.data("IndexStore", (b.lookup("items"), b.lookup("b"), b.literal(0)), op=op)]
        b.bind("holder", b.data("MapLit", (b.literal("p"), b.lookup("a"))))
        results.append(b.data("PropSet", (b.lookup("holder"), b.lookup("b")),
                              name="p", op=op))
    shown_json(b, b.data("ArrayLit", results))
    assert json.loads(outcome(b, f"op_{op}")) == [expected] * len(results)


def test_every_operator_and_token_is_covered():
    emitter = js.Emitter()
    assert all(emitter.spell_op(op) for op in BINARY + UNARY + UPDATE + COMPOUND)
    assert all(emitter.spell_special(token) for token in SPECIALS)
    assert BINARY == tuple(m[0] for m in test_binary_operator.pytestmark[0].args[1])


def test_unary_update_and_convert():
    b = Builder("js")
    b.bind("a", b.literal(12))
    unary = [b.data("UnaryOp", (b.lookup("a"),), op=op) for op in UNARY]
    shown_json(b, b.data("ArrayLit", unary))
    updates = [b.data("UpdateOp", (b.lookup("a"),), op=op) for op in UPDATE]
    shown_json(b, b.data("ArrayLit", updates))
    text = b.literal("3.9")
    converted = [b.data("Convert", (text,), to=to)
                 for to in ("int", "float", "str", "bool", "array", "object")]
    shown_json(b, b.data("ArrayLit", converted))
    lines = [json.loads(line) for line in outcome(b, "unary").splitlines()]
    order = dict(zip(UNARY, lines[0]))
    assert order == {"not": False, "bit_not": -13, "neg": -12, "pos": 12}
    assert dict(zip(UPDATE, lines[1])) == {"pre_inc": 13, "pre_dec": 12, "post_inc": 12,
                                           "post_dec": 13}
    assert lines[2] == [3, 3.9, "3.9", True, ["3.9"], "3.9"]


def test_special_tokens():
    expected = {
        "INT_MAX": "2147483647", "INT_MIN": "-2147483648", "FLOAT_MAX": "1.7976931348623157e+308",
        "FLOAT_EPSILON": "2.220446049250313e-16", "NAN": "NaN", "INF": "Infinity",
        "NEG_INF": "-Infinity", "NEG_ZERO": "-0", "EMPTY_STR": "", "NULL": "null",
        "TRUE": "true", "FALSE": "false", "EMPTY_ARRAY": "[]"}
    b = Builder("js")
    for token in expected:
        show(b, b.special(token))
    show(b, b.data("PropGet", (b.special("HUGE_STR"),), name="length"))
    assert outcome(b, "specials").split("\n")[:-1] == list(expected.values()) + ["65536"]
    assert set(expected) | {"HUGE_STR"} == set(SPECIALS)


FOREIGN_NAMES = ("empty?", "save!", "$x", "\\Foo\\Bar", "class", "delete", "v12", "9lives", "",
                 "arguments", "eval", "await", "Object", "__assert", "caf\u00e9", "constructor",
                 "prototype", "__proto__", "[]=", "+", "static", "undefined", "module")


@pytest.mark.parametrize("origin", ("js", "php", "ruby"))
def test_names_are_legal(origin):
    b = Builder(origin)
    counts = b.data("ArrayLit")
    b.bind("counts", counts)
    for position, name in enumerate(FOREIGN_NAMES):
        head = b.control("Func", name=name)
        b.declare_func(f"f{position}", head)
        with b.body(head):
            b.param(head, "x")
            b.jump("Return", (b.lookup("x"),))
        klass = b.control("Class", (b.literal(1), b.literal(2)), name=name, props=[
            {"name": name, "member": "instance", "visibility": "public", "default": 0},
            {"name": name, "member": "static", "visibility": "public", "default": 1}])
        b.declare_class(f"c{position}", klass)
        with b.body(klass):
            for static in (False, True):
                method = b.control("Method", (), (klass,), name=name, static=static)
                with b.body(method):
                    b.jump("Return", (b.literal(3),))
        thing = b.data("New", (), (klass,), cls=name)
        b.bind("thing", thing)
        b.emit(b.data("PropSet", (b.lookup("thing"), b.literal(4)), name=name))
        b.emit(b.data("PropGet", (b.lookup("thing"),), name=name, safe=True))
        b.emit(b.data("Unset", (b.lookup("thing"),), name=name))
        show(b, b.data("Call", (b.literal(position),), (head,), name=name))
    never = b.control("If", (b.special("FALSE"),))
    with b.body(never):
        for name in FOREIGN_NAMES:
            b.emit(b.data("Call", (), name=name))
            b.emit(b.data("Call", (b.literal(1),), name="f", arg_names=[name]))
            b.emit(b.data("New", (), cls=name))
            b.emit(b.data("StaticCall", (), cls=name, name=name))
            b.emit(b.data("MethodCall", (b.literal(1),), name=name))
            for scope in ("global", "constant", "self", "local"):
                b.emit(b.data("VarRef", scope=scope, name=name))
    lines = outcome(b, f"names_{origin}").splitlines()
    assert lines == [str(i) for i in range(len(FOREIGN_NAMES))]


def test_definitions_never_look_like_variables():
    emitter = js.Emitter()
    for name in ("v12", "__e3", "Object", "module", "__cmp", "let"):
        node = KINDS["Func"](1, "js", attrs={"name": name})
        spelled = emitter.def_name(node)
        assert spelled != name
        assert not js.INTERNAL.match(spelled)
        assert js.IDENTIFIER.match(spelled)


def call_function(b, head, *args, **attrs):
    return b.data("Call", args, (head,), name=b.node(head).attrs["name"], **attrs)


def test_parameters():
    b = Builder("ruby")
    head = b.control("Func", name="f")
    b.declare_func("f", head)
    with b.body(head):
        b.param(head, "a", default=b.literal(1))
        b.param(head, "more", role="rest")
        b.param(head, "last")
        b.param(head, "class", role="keyword", default=b.literal(7))
        b.param(head, "extra", role="keyword_rest")
        b.param(head, "callback", role="block")
        found = [b.lookup(n) for n in ("a", "more", "last", "class", "extra")]
        b.jump("Return", (b.data("ArrayLit", found),))
    block = b.control("Closure")
    with b.body(block):
        pass
    shown_json(b, call_function(b, head, *(b.literal(i) for i in (1, 2, 3, 4)), b.literal(5),
                                b.literal(6), block, block=True,
                                arg_names=[None] * 4 + ["class", "z", None]))
    shown_json(b, call_function(b, head, b.literal(1), b.literal(2)))
    lines = [json.loads(line) for line in outcome(b, "parameters").splitlines()]
    assert lines == [[1, [2, 3], 4, 5, {"z": 6}], [1, [], 2, 7, {}]]


def test_repeated_parameters_in_strict_forms():
    b = Builder("js")
    head = b.control("Closure", arrow=True)
    with b.body(head):
        first = b.param(head, "x")
        second = b.param(head, "y")
        b.node(second).var = b.node(first).var
        b.jump("Return", (first,))
    show(b, b.data("Call", (head, b.literal(1), b.literal(2)), dynamic=True))
    assert outcome(b, "repeated_parameters") == "1\n"


def test_class_features():
    b = Builder("js")
    base = b.control("Class", name="Base")
    b.declare_class("Base", base)
    with b.body(base, isolated=False):
        init = b.control("Method", (), (base,), name="__constructor", role="constructor")
        with b.body(init, isolated=False):
            b.param(init, "n")
            me = b.data("VarRef", scope="self", name="this")
            b.emit(b.data("PropSet", (me, b.lookup("n")), name="n"))
        hello = b.control("Method", (), (base,), name="hello")
        with b.body(hello, isolated=False):
            b.jump("Return", (b.literal("base"),))
    head = b.control("Class", (), (base,), name="Derived", parent="Base")
    b.declare_class("Derived", head)
    with b.body(head, isolated=False):
        for _ in range(2):
            init = b.control("Method", (), (head,), name="__constructor", role="constructor")
            with b.body(init, isolated=False):
                b.emit(b.static_call("__super", "__constructor", (b.literal(41),)))
        hello = b.control("Method", (), (head,), name="hello")
        with b.body(hello, isolated=False):
            for arrow in (True, False):
                inner = b.control("Closure", arrow=arrow)
                with b.body(inner):
                    b.jump("Return", (b.static_call("__super", "hello", ()),))
                b.bind(f"inner{arrow}", inner)
            b.jump("Return", (b.data("Call", (b.lookup("innerTrue"),), dynamic=True),))
        for role in ("getter", "setter"):
            for generator in (False, True):
                access = b.control("Method", (), (head,), name="size", role=role,
                                   generator=generator)
                with b.body(access, isolated=False):
                    b.param(access, "p")
                    b.param(access, "q", default=b.literal(9))
                    if generator:
                        b.emit(b.data("GenYield", (b.lookup("q"),)))
                    b.jump("Return", (b.lookup("q"),))
    b.bind("d", b.new("Derived", ()))
    show(b, b.data("PropGet", (b.lookup("d"),), name="n"),
         b.data("MethodCall", (b.lookup("d"),), name="hello"))
    show(b, b.call("__instanceof", (b.lookup("d"), base)),
         b.call("__instanceof", (b.lookup("d"), b.special("NULL"))),
         b.call("__instanceof", (b.lookup("d"), b.literal(3))))
    assert outcome(b, "classes") == "41 base\ntrue false false\n"


@pytest.mark.parametrize("origin", ("js", "php", "ruby"))
def test_undefined_parent(origin):
    b = Builder(origin)
    head = b.control("Class", name="Orphan", parent="Missing\\Thing" if origin == "php"
                     else "Missing")
    b.declare_class("Orphan", head)
    with b.body(head):
        init = b.control("Method", (), (head,), name="__constructor", role="constructor")
        with b.body(init):
            if origin == "js":
                b.emit(b.static_call("__super", "__constructor", ()))
            me = b.data("VarRef", scope="self", name="this")
            b.emit(b.data("PropSet", (me, b.literal(5)), name="n"))
    show(b, b.data("PropGet", (b.new("Orphan", ()),), name="n"))
    assert outcome(b, f"orphan_{origin}") == "5\n"


def test_super_outside_methods():
    b = Builder("php")
    b.emit(b.static_call("__super", "__constructor", (b.literal(1),)))
    b.emit(b.static_call("__super", "thing", ()))
    head = b.control("Func", name="f")
    b.declare_func("f", head)
    with b.body(head):
        b.emit(b.static_call("__super", "__constructor", ()))
        b.emit(b.data("VarRef", scope="global", name="new.target"))
    b.emit(b.call("f", ()))
    show(b, b.literal("done"))
    assert outcome(b, "super_outside") == "done\n"


def test_catch_chain():
    b = Builder("js")
    runner = b.control("Func", name="attempt")
    b.declare_func("attempt", runner)
    with b.body(runner, isolated=False):
        b.param(runner, "error")
        head = b.control("Try")
        with b.body(head):
            b.jump("Throw", (b.lookup("error"),))
        for types in (["NoSuchClass", "TypeError"], ["RangeError"], []):
            caught = b.control("Catch", (), (head,), types=types)
            with b.body(caught):
                b.param(caught, "e", role="exception")
                show(b, b.literal(",".join(types)), b.lookup("e"))
        with b.body(b.control("Finally", (), (head,))):
            show(b, b.literal("finally"))
    b.emit(b.call("attempt", (b.special("NULL"),)))
    make = b.data("New", (), cls="RangeError")
    b.emit(b.call("attempt", (make,)))
    assert outcome(b, "catch_chain").startswith(" null\nfinally\nRangeError RangeError")


def test_unmatched_catch_rethrows():
    b = Builder("js")
    outer = b.control("Try")
    with b.body(outer):
        inner = b.control("Try")
        with b.body(inner):
            b.jump("Throw", (b.literal("up"),))
        with b.body(b.control("Catch", (), (inner,), types=["TypeError"])):
            show(b, b.literal("wrong"))
    caught = b.control("Catch", (), (outer,))
    with b.body(caught):
        b.param(caught, "e", role="exception")
        show(b, b.lookup("e"))
    assert outcome(b, "rethrow") == "up\n"


def test_switch_falls_through():
    b = Builder("js")
    head = b.control("Switch", (b.literal(1),))
    with b.body(head):
        for value in (0, 1, 2, 3):
            with b.body(b.control("Case", (b.literal(value),), (head,))):
                show(b, b.literal(value))
                if value == 2:
                    b.jump("Break")
    assert outcome(b, "fall_through") == "1\n2\n"


@pytest.mark.parametrize("kind", ("While", "DoWhile", "For"))
def test_statement_conditions_and_steps(kind):
    b = Builder("js")
    b.bind("i", b.literal(0))
    b.bind("log", b.data("ArrayLit"))
    head = b.control(kind)

    def branchy(value):
        b.bind("i", b.data("Assign", (b.literal(1), b.lookup("i")), op="add"))
        with b.body(b.control("If", (b.special("TRUE"),))):
            b.emit(b.data("IndexStore", (b.lookup("log"), b.literal(value)), append=True))

    with b.body(head):
        with b.body(head, role="cond"):
            if kind != "For":
                branchy("cond")
            else:
                with b.body(b.control("If", (b.special("TRUE"),))):
                    b.emit(b.data("IndexStore", (b.lookup("log"), b.literal("cond")), append=True))
            test = b.data("BinaryOp", (b.lookup("i"), b.literal(3)), op="lt")
        b.set_operands(head, (test,))
        if kind == "For":
            with b.body(head, role="step"):
                branchy("step")
        b.emit(b.data("IndexStore", (b.lookup("log"), b.lookup("i")), append=True))
        with b.body(b.control("If", (b.data("BinaryOp", (b.lookup("i"), b.literal(1)), op="eq"),))):
            b.jump("Continue")
        b.emit(b.data("IndexStore", (b.lookup("log"), b.literal("end")), append=True))
    shown_json(b, b.lookup("log"))
    expected = {
        "While": ["cond", 1, "cond", 2, "end", "cond"],
        "DoWhile": [0, "end", "cond", 1, "cond", 2, "end", "cond"],
        "For": ["cond", 0, "end", "step", "cond", 1, "step", "cond", 2, "end", "step", "cond"],
    }[kind]
    assert json.loads(outcome(b, f"cond_{kind}")) == expected


@pytest.mark.parametrize("jump", ("break", "continue"))
def test_labelled_jumps_cross_switches(jump):
    b = Builder("js")
    b.bind("n", b.literal(0))
    outer = b.control("ForEach", (b.data("ArrayLit", [b.literal(i) for i in range(3)]),))
    with b.body(outer):
        b.param(outer, "x", role="value")
        inner = b.control("ForEach", (b.data("ArrayLit", [b.literal(i) for i in range(3)]),))
        with b.body(inner):
            b.param(inner, "y", role="value")
            b.emit(b.data("UpdateOp", (b.lookup("n"),), op="post_inc"))
            choice = b.control("Switch", (b.lookup("y"),))
            with b.body(choice):
                with b.body(b.control("Case", (b.literal(1),), (choice,))):
                    b.jump("LabeledJump", jump=jump, level=3)
    show(b, b.lookup("n"), b.lookup("x"), b.lookup("y"))
    assert outcome(b, f"labels_{jump}") == {"break": "2 0 1\n", "continue": "6 2 1\n"}[jump]


def test_loop_variable_captured_by_closure_stays_shared():
    b = Builder("js")
    b.declare("x")
    head = b.control("Closure", arrow=True)
    with b.body(head):
        loop = b.control("ForEach", (b.data("ArrayLit", (b.literal(1), b.literal(8))),))
        with b.body(loop):
            value = b.param(loop, "inner", role="value")
            b.bind("x", value)
    b.emit(b.data("Call", (head,), dynamic=True))
    show(b, b.lookup("x"))
    assert outcome(b, "shared_loop_variable") == "8\n"


def test_foreach_shapes():
    b = Builder("php")
    pairs = b.data("MapLit", [b.literal(v) for v in ("a", 1, "b", 2)])
    for index, roles in enumerate((("key", "value"), ("value",), ("key",), ())):
        loop = b.control("ForEach", (pairs,))
        with b.body(loop):
            names = [f"{role}{index}" for role in roles]
            for role, name in zip(roles, names):
                b.param(loop, name, role=role)
            show(b, b.literal("|"), *(b.lookup(n) for n in names))
    lines = outcome(b, "foreach_shapes").splitlines()
    assert lines == ["| a 1", "| b 2", "| 1", "| 2", "| a", "| b", "|", "|"]


def test_async_and_generators():
    b = Builder("js")
    gen = b.control("Func", name="gen", generator=True, **{"async": True})
    b.declare_func("gen", gen)
    with b.body(gen, isolated=False):
        b.emit(b.data("GenYield", ()))
        b.emit(b.data("GenYield", (), delegate=True))
        b.emit(b.data("GenYield", (b.data("Await", (b.literal(3),)),)))
    b.emit(b.data("Await", (b.literal(1),)))
    b.emit(b.data("GenYield", (b.literal(1),)))
    plain = b.control("Closure", arrow=True)
    with b.body(plain):
        b.emit(b.data("Await", (b.literal(1),)))
        b.emit(b.data("GenYield", (b.literal(1),)))
        b.jump("Return", (b.call("gen", ()),))
    b.emit(b.data("Call", (plain,), dynamic=True))
    show(b, b.literal("ok"))
    assert outcome(b, "async") == "ok\n"


def test_print_without_newline():
    b = Builder("php")
    b.bind("r", b.data("Print", (b.literal("a"), b.literal(1))))
    b.emit(b.data("Print", (b.literal("b"),)))
    show(b, b.lookup("r"))
    assert outcome(b, "printing") == "a1bnull\n"


def test_destructure_with_names_and_gaps():
    b = Builder("js")
    for name in "xyz":
        b.declare(name)
    source = b.data("MapLit", [b.literal(v) for v in ("a b", 1, "c", 2, "d", 3)])
    b.emit(b.data("Destructure", (source, b.lookup("x"), b.lookup("z")), keys=["a b"], rest=True))
    items = b.data("ArrayLit", [b.literal(i) for i in range(5)])
    b.emit(b.data("Destructure", (items, b.lookup("y")), keys=[3]))
    shown_json(b, b.data("ArrayLit", [b.lookup(n) for n in "xyz"]))
    assert json.loads(outcome(b, "destructure_gaps")) == [1, 3, {"c": 2, "d": 3}]


@pytest.mark.parametrize("static", (False, True))
@pytest.mark.parametrize("name", ("constructor", "#constructor", "prototype", "#prototype",
                                  "__proto__", "get", "static", "async"))
def test_special_member_names(name, static):
    b = Builder("js")
    member = "static" if static else "instance"
    head = b.control("Class", (b.literal(1),), name="C", props=[
        {"name": name, "member": member, "visibility": "public", "default": default}
        for default in (0, None)])
    b.declare_class("C", head)
    with b.body(head, isolated=False):
        for _ in range(2):
            init = b.control("Method", (), (head,), name="__constructor", role="constructor")
            with b.body(init, isolated=False):
                pass
        for role in ("method", "getter", "setter", "constructor"):
            for flags in ({}, {"async": True}, {"generator": True},
                          {"async": True, "generator": True}):
                method = b.control("Method", (), (head,), name=name, role=role, static=static,
                                   **flags)
                with b.body(method, isolated=False):
                    pass
    b.emit(b.new("C", ()))
    show(b, b.literal("ok"))
    assert outcome(b, "special_members") == "ok\n"


def test_constructor_fields_keep_their_name():
    b = Builder("js")
    names = ("constructor", "#constructor")
    head = b.control("Class", (b.literal(1), b.literal(2)), name="C", props=[
        {"name": name, "member": "instance", "visibility": "public", "default": index}
        for index, name in enumerate(names)])
    b.declare_class("C", head)
    with b.body(head, isolated=False):
        pass
    b.bind("c", b.new("C", ()))
    show(b, *(b.data("PropGet", (b.lookup("c"),), name=name) for name in names))
    assert outcome(b, "constructor_fields") == "1 2\n"


def tolerant_program(origin):
    b = Builder(origin)
    b.bind("text", b.literal("abc"))
    b.bind("nothing", b.special("NULL"))
    b.bind("number", b.literal(3))
    plain = b.control("Closure", arrow=True)
    with b.body(plain):
        b.jump("Return", (b.literal(7),))
    b.bind("plain", plain)
    klass = b.control("Class", name="K")
    b.declare_class("K", klass)
    with b.body(klass):
        pass
    result = [b.data("MethodCall", (b.lookup("text"),), name="toUpperCase"),
              b.data("Call", (b.lookup("plain"),), dynamic=True)]
    failing = [
        b.data("MethodCall", (b.lookup("text"), b.literal(1)), name="should"),
        b.data("MethodCall", (b.lookup("nothing"),), name="each?"),
        b.data("MethodCall", (b.literal(3),), name="times"),
        b.data("MethodCall", (b.literal("x"),), name="length"),
        b.data("StaticCall", (), (klass,), cls="K", name="missing"),
        b.data("Call", (b.lookup("number"), b.literal(1)), dynamic=True),
        b.data("Call", (b.lookup("nothing"),), dynamic=True),
        b.data("Call", (b.special("NULL"),), dynamic=True),
        b.data("PropGet", (b.lookup("nothing"),), name="size"),
        b.data("Index", (b.lookup("nothing"), b.literal(0))),
        b.data("VarRef", scope="global", name="nowhere"),
        b.data("VarRef", scope="constant", name="NO_SUCH"),
    ]
    made = [b.data("New", (b.lookup(n),), dynamic=True) for n in ("number", "plain", "nothing")]
    made.append(b.new("NoSuchClass", ()))
    return b, result, failing, made


@pytest.mark.parametrize("origin", ("php", "ruby"))
def test_foreign_nodes_tolerate_missing_things(origin):
    b, result, failing, made = tolerant_program(origin)
    encoder = b.data("VarRef", scope="global", name="JSON")
    shown = b.data("ArrayLit", result + failing)
    show(b, b.data("MethodCall", (encoder, shown), name="stringify"))
    show(b, *(b.data("TypeOf", (m,)) for m in made))
    b.emit(b.data("Call", (b.data("Spread", (b.lookup("nothing"),)),), name="f"))
    first, second = outcome(b, f"tolerant_{origin}").splitlines()
    assert json.loads(first) == ["ABC", 7] + [None] * len(failing)
    assert second == "object object object object"


def test_js_nodes_stay_native():
    b, result, failing, made = tolerant_program("js")
    for nid in result + failing + made:
        b.emit(nid)
    text = js.lift_program(b.finish())
    for line in ("v1.should(1);", "v3(1);", "v2.size;", "v2[0];", "(new (v3)());", "= nowhere;"):
        assert line in text
    assert not any(name in text for name in ("__method", "__callable", "__constructible"))


@pytest.mark.parametrize("keyed", (False, True))
def test_foreach_by_reference_writes_back(keyed):
    b = Builder("php")
    b.bind("list", b.data("ArrayLit", [b.literal(i) for i in (1, 2, 3, 4)]))
    b.bind("map", b.data("MapLit", [b.literal(v) for v in ("a", 1, "b", 2)]))
    for source in ("list", "map"):
        loop = b.control("ForEach", (b.lookup(source),), by_ref=True)
        with b.body(loop):
            if keyed:
                b.param(loop, "k", role="key")
            b.param(loop, "v", role="value", by_ref=True)
            b.bind("v", b.data("Assign", (b.literal(10), b.lookup("v")), op="mul"))
            for value, jump in ((20, "Continue"), (30, "Break")):
                test = b.data("BinaryOp", (b.lookup("v"), b.literal(value)), op="eq")
                with b.body(b.control("If", (test,))):
                    b.jump(jump)
        encoder = b.data("VarRef", scope="global", name="JSON")
        show(b, b.data("MethodCall", (encoder, b.lookup(source)), name="stringify"))
    assert outcome(b, f"by_ref_{keyed}") == '[10,20,30,4]\n{"a":10,"b":20}\n'


def test_opaque_copies_back_when_it_throws():
    b = Builder("js")
    b.bind("x", b.literal(1))
    b.bind("y", b.literal(1))
    for text, is_expr in (("x = 5; throw y;", False), ("(y++, x += 1, nope())", True)):
        head = b.control("Try")
        with b.body(head):
            b.emit(b.data("Opaque", (b.lookup("x"), b.lookup("y")), lang="js", text=text,
                          names=["x", "y"], is_expr=is_expr))
        with b.body(b.control("Catch", (), (head,))):
            show(b, b.lookup("x"), b.lookup("y"))
    assert outcome(b, "opaque_throws") == "5 1\n6 2\n"


def test_opaque_multiline_templates_keep_their_text():
    b = Builder("js")
    b.bind("x", b.literal(1))
    with b.body(b.control("If", (b.special("TRUE"),))):
        b.opaque("x = `a\n  b\nc`;", uses=("x",))
    shown_json(b, b.lookup("x"))
    assert json.loads(outcome(b, "opaque_template")) == "a\n  b\nc"


def test_opaque_that_only_reads_has_no_copy_back():
    b = Builder("js")
    b.bind("x", b.literal(1))
    b.opaque("Math.max(x, x === 2);", uses=("x",))
    text = js.lift_program(b.finish())
    assert "var x = v1;" in text and "v1 = x;" not in text and "finally" not in text


def test_compound_steps_stay_in_the_header():
    b = Builder("js")
    b.bind("i", b.literal(0))
    b.bind("j", b.literal(9))
    head = b.control("For")
    with b.body(head):
        with b.body(head, role="cond"):
            test = b.data("BinaryOp", (b.lookup("i"), b.lookup("j")), op="lt")
        b.set_operands(head, (test,))
        with b.body(head, role="step"):
            b.bind("i", b.data("Assign", (b.literal(2), b.lookup("i")), op="add"))
            b.emit(b.data("UpdateOp", (b.lookup("j"),), op="post_dec"))
        with b.body(b.control("If", (b.data("BinaryOp", (b.lookup("i"), b.literal(2)), op="eq"),))):
            b.jump("Continue")
        show(b, b.lookup("i"), b.lookup("j"))
    program = b.finish()
    text = js.lift_program(program)
    line = next(item for item in text.splitlines() if item.startswith("for (") and "v1 <" in item)
    assert "v1 += 2, " in line and "__again" not in text
    assert outcome(program, "compound_step") == "0 9\n4 7\n"


def test_native_hints_run_with_and_without_natives():
    path = ROOT / "testing" / "fixtures" / "ir" / "js_dialect.json"
    target = write("native_hints", js.lift_program(Program.load(path)))
    for flags in ((), ("--allow-natives-syntax",)):
        done = subprocess.run(["node", *flags, str(target)], capture_output=True, text=True,
                              timeout=10)
        assert done.returncode == 0, done.stderr
        assert "2.5" in done.stdout


@pytest.mark.parametrize("pattern, flags, origin", (
    ("a/b+", "gi", "js"), ("(", "", "js"), ("", "", "js"), ("[/]", "gg", "js"), ("\n", "zq", "js"),
    ("\\", "", "js"), ("a**", "u", "js"), ("(?<n>a)\\A\\h", "mix", "ruby"), ("*", "uv", "js"),
    ("[b-a]", "", "js"), ("\\bfoo\\.[a-z]*$", "g", "js")))
def test_regex_literals_never_break_the_program(pattern, flags, origin):
    b = Builder(origin)
    b.bind("r", b.data("RegexLit", pattern=pattern, flags=flags))
    show(b, b.literal("ok"))
    assert outcome(b, "regex") == "ok\n"


OPAQUE_STATEMENTS = (
    "let x = 1; const y = 2; class P { #z = 1; get() { return this.#z; } }",
    "use(); function use() { return 1; } function* more() { yield 1; }",
    "async function later() { await 1; }",
    "return 5;", "yield 1;", "await 1;", "break;", "continue;", "break missing;", "super.x();",
    "super();", "new.target;", "import x from 'y';", "export default 1;", "this.#secret;",
    "with (Math) { max(1, 2); }", "for (;;) { break; }", "a: { break a; }", "((", "}", "'open",
    "`open ${1", "`a ${`b ${1}`} c`;", "var re = /[/'\"]/g;", "1 // trailing", "/* c */",
    "", ";", "'use strict'", "let a = 1\nlet b = a\nclass C {}\nfunction d() {}", "$a <=> [1]",
    "class later {} class more {}", "let f = function () {}, g = () => { return 1; };",
    "x = 010;", "delete gone;", "if (1) { function P() {} }", "function gen() {} let gen2 = gen;",
    "foo bar", "let {a, b: [c]} = {a: 1, b: [2]};", "var undefinedName = typeof nope;")


@pytest.mark.parametrize("where", ("top", "function", "generator", "async", "method", "block"))
def test_opaque_text_is_always_contained(where):
    paths = []
    for index, text in enumerate(OPAQUE_STATEMENTS):
        for is_expr in (False, True):
            b = Builder("js")
            for name in ("x", "P", "f"):
                b.bind(name, b.literal(1))
            named = b.control("Func", name="use")
            b.declare_func("use", named)
            with b.body(named, isolated=False):
                pass

            def place():
                nested = b.control("If", (b.special("TRUE"),))
                with b.body(nested):
                    for name in ("gen", "d", "more"):
                        inner = b.control("Func", name=name)
                        with b.body(inner, isolated=False):
                            pass
                    for _ in range(2):
                        nid = b.data("Opaque", (b.lookup("x"), b.lookup("P"), named), lang="js",
                                     text=text, names=["x", "P", "use"], is_expr=is_expr)
                        b.emit(nid)
                        b.bind(b.temp(), nid)
                    loop = b.control("While")
                    with b.body(loop):
                        with b.body(loop, role="cond"):
                            test = b.data("Opaque", (b.lookup("x"),), lang="js", text=text,
                                          names=["x"], is_expr=is_expr)
                        b.set_operands(loop, (test,))
                        b.jump("Break")

            if where in ("top", "block"):
                place()
            elif where == "method":
                klass = b.control("Class", name="K", parent="Array")
                b.declare_class("K", klass)
                with b.body(klass, isolated=False):
                    for role, name in (("constructor", "__constructor"), ("method", "go")):
                        head = b.control("Method", (), (klass,), name=name, role=role)
                        with b.body(head, isolated=False):
                            place()
            else:
                head = b.control("Func", name="host", generator=where == "generator",
                                 **{"async": where == "async"})
                b.declare_func("host", head)
                with b.body(head, isolated=False):
                    place()
            paths.append(write(f"opaque_{where}_{index}_{int(is_expr)}",
                               js.lift_program(b.finish())))
    assert check_many(paths) == []


def test_opaque_reads_and_writes_variables():
    b = Builder("js")
    b.bind("x", b.literal(1))
    total = b.opaque("x += 4, x * 2;", uses=("x",), is_expr=True)
    show(b, total, b.lookup("x"))
    b.opaque("let y = x + 1; x = y", uses=("x",))
    show(b, b.lookup("x"), b.data("VarRef", scope="local", name="y"),
         b.data("VarRef", scope="local", name="nowhere"))
    assert outcome(b, "opaque_state") == "10 5\n6 6 undefined\n"


def test_spreads_outside_arguments():
    b = Builder("js")
    items = b.data("ArrayLit", (b.literal(1),))
    spread = b.data("Spread", (b.literal(1),))
    head = b.control("If", (b.special("FALSE"),))
    with b.body(head):
        b.emit(b.data("Call", (b.data("Spread", (items,)),), dynamic=True))
        b.emit(b.data("New", (b.data("Spread", (items,)),), dynamic=True))
        b.emit(b.data("IndexStore", (spread, b.literal(1), b.literal(0))))
        b.emit(b.data("UpdateOp", (spread,), op="pre_inc"))
        b.emit(b.data("Unset", (spread,)))
        b.emit(b.data("Destructure", (items, spread), keys=[0]))
        b.emit(b.data("Opaque", (spread,), lang="js", text="x", names=["x"], is_expr=True))
    show(b, b.literal("ok"))
    assert outcome(b, "spreads") == "ok\n"


def test_command_line():
    path = ROOT / "testing" / "fixtures" / "ir" / "for_loop.json"
    done = subprocess.run(["python3", "-m", "lifting.js", str(path)], capture_output=True,
                          text=True, cwd=ROOT, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout == js.lift_program(Program.load(path))


def donated(rng, program, sources):
    remap = program.absorb(rng.choice(sources))
    if rng.random() < 0.6:
        program.attach(remap["root"], rng.choice(open_sequences(program)))


def open_sequences(program):
    return [p.seq for p in program.sequences() if p.seq.head is None or p.seq.role == "body"]


def rewire(rng, program):
    if not program.slots:
        return
    slot = rng.randrange(len(program.slots))
    nid = rng.choice(sorted(program.nodes))
    if program.nodes[nid].VALUE and not program.would_cycle(slot, nid):
        program.slots[slot] = nid


def relocate(rng, program):
    bodies = [p.seq for p in program.sequences(library=True) if p.seq.role == "body"]
    if not bodies:
        return
    seq = rng.choice(bodies)
    inside = {id(p.seq) for p in seq.walk()}
    parents = [s for s in open_sequences(program) if id(s) not in inside]
    if parents:
        parent = rng.choice(parents)
        program.attach(seq, parent)
        moved = parent.items.pop()
        parent.items.insert(rng.randint(0, len(parent.items)), moved)


def retype(rng, program):
    node = program.nodes[rng.choice(sorted(program.nodes))]
    for name, spec in node.ATTRS.items():
        if spec.type == "bool" and name in ("async", "generator", "arrow", "static", "newline",
                                            "safe", "delegate"):
            node.attrs[name] = rng.random() < 0.5
        elif name in ("op", "role", "to", "member") and spec.choices \
                and node.attrs[name] is not None and node.KIND != "Param":
            node.attrs[name] = rng.choice(spec.choices)
    if node.KIND == "Literal":
        node.attrs = {"type": "special", "value": rng.choice(SPECIALS)}
    elif node.KIND == "Opaque":
        node.attrs.update(lang="js", text=rng.choice(OPAQUE_STATEMENTS), is_expr=rng.random() < 0.5)
    elif node.KIND in ("Break", "Continue", "LabeledJump"):
        node.attrs["level"] = rng.randint(1, 4)
    elif node.KIND in ("Func", "Class", "Method", "MethodCall", "PropSet") \
            and node.attrs["name"] is not None:
        node.attrs["name"] = rng.choice(FOREIGN_NAMES)


def reorigin(rng, program):
    node = program.nodes[rng.choice(sorted(program.nodes))]
    node.origin = rng.choice(("php", "js", "ruby"))


def merge_variables(rng, program):
    chosen = [program.nodes[n] for n in rng.sample(sorted(program.nodes), 2)]
    chosen[0].var = chosen[1].var


def random_program(rng, sources, depth=2):
    program = rng.choice(sources).clone()
    for _ in range(rng.randint(1, depth)):
        donated(rng, program, sources)
    for _ in range(rng.randint(5, 40)):
        action = rng.choices((rewire, relocate, retype, reorigin, merge_variables),
                             (10, 6, 6, 2, 1))[0]
        action(rng, program)
    if rng.random() < 0.5:
        program.prune()
    return program


def test_random_programs_always_parse():
    sources = [Program.load(p) for p in FIXTURES]
    sources.append(kitchen_sink())
    rng = random.Random(STRESS_SEED)
    paths = []
    invalid = Counter()
    attempts = 0
    while len(paths) < STRESS_PROGRAMS:
        attempts += 1
        assert attempts < STRESS_PROGRAMS * 5, invalid
        program = random_program(rng, sources)
        problems = validate(program)
        if problems:
            invalid[problems[0].split(": ", 1)[-1]] += 1
            continue
        paths.append(write(f"stress_{len(paths)}", js.lift_program(program)))
    failures = check_many(paths)
    sampled = [node_check(p)[0] for p in paths[:10]]
    print(f"stress: {len(paths) - len(failures)}/{len(paths)} pass, {attempts - len(paths)} "
          f"invalid programs discarded")
    assert all(sampled)
    assert not failures, "\n\n".join(text for _, text in failures[:5])


def kitchen_sink():
    b = Builder("js")
    base = b.control("Class", name="Base")
    b.declare_class("Base", base)
    with b.body(base, isolated=False):
        pass
    head = b.control("Class", (b.literal(1),), (base,), name="Sink", parent="Base", props=[
        {"name": "constructor", "member": "instance", "visibility": "public", "default": 0}])
    b.declare_class("Sink", head)
    with b.body(head, isolated=False):
        for role, name in (("constructor", "__constructor"), ("getter", "a"), ("setter", "a"),
                           ("method", "constructor")):
            method = b.control("Method", (), (head,), name=name, role=role)
            with b.body(method, isolated=False):
                b.param(method, "p", default=b.literal(1))
                b.param(method, "r", role="rest")
                b.param(method, "k", role="keyword")
                b.emit(b.static_call("__super", name, (b.lookup("p"),)))
                b.opaque("super.x = p; let q = new.target;", uses=("p",))
                b.opaque("super(p)", uses=("p",), is_expr=True)
    work = b.control("Func", name="work", generator=True, **{"async": True})
    b.declare_func("work", work)
    with b.body(work, isolated=False):
        b.param(work, "p")
        b.bind("got", b.data("GenYield", (b.data("Await", (b.lookup("p"),)),)))
        b.opaque("yield p; await p; return p;", uses=("p",))
        head = b.control("Switch", (b.lookup("got"),))
        with b.body(head):
            with b.body(b.control("Case", (b.literal(1),), (head,))):
                b.jump("Break")
    b.opaque("let work = 1; class Sink {} function Base() {}")
    b.emit(b.new("Sink", ()))
    return b.finish()


def test_scoped_sequences_are_lifted_from_the_library():
    donor = kitchen_sink()
    program = Program("js")
    program.absorb(donor)
    program.root = Seq()
    good, problem = node_check(write("library", js.lift_program(program)))
    assert good, problem

import json
import random
import subprocess
from pathlib import Path

import pytest

from lifting.base import missing_emitters
from lifting.ruby import (PARTS, SHARED_METHODS, Emitter, lift_program, needed_prelude, quote,
                          quote_bytes)
from nodes.ops import BINARY, COMPOUND, OPS, SPECIALS, UPDATE, same_arity
from nodes.program import Program, Seq
from nodes.validate import validate
from translation.builder import Builder

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = sorted((ROOT / "testing" / "fixtures" / "ir").glob("*.json"))
WORK = ROOT / "testing" / "data" / "work" / "lift_ruby"
STRESS = 300
SEED = 20240611

CHECKER = """
bad = 0
ARGV.each do |path|
  begin
    RubyVM::InstructionSequence.compile_file(path)
  rescue SyntaxError => error
    bad += 1
    puts "#{path}: #{error.message}"
  end
end
puts "checked #{ARGV.size} bad #{bad}"
"""


@pytest.fixture(scope="module", autouse=True)
def work():
    WORK.mkdir(parents=True, exist_ok=True)


def store(name, text):
    path = WORK / f"{name}.rb"
    path.write_text(text, encoding="ascii")
    return path


def ruby(*args, timeout=10):
    return subprocess.run(["ruby", "-W0", *map(str, args)], capture_output=True, timeout=timeout,
                          stdin=subprocess.DEVNULL)


def execute(name, program):
    assert validate(program) == []
    path = store(name, lift_program(program))
    checked = ruby("-c", path)
    assert checked.returncode == 0, checked.stderr.decode()
    return ruby(path)


def output(name, program):
    result = execute(name, program)
    assert result.returncode == 0, result.stderr.decode()
    return result.stdout.decode().splitlines()


def body_text(program):
    text = lift_program(program)
    for part, _ in PARTS.values():
        text = text.replace(part + "\n", "")
    return text.strip()


def show(b, *nids):
    return b.emit(b.data("Print", nids, newline=True))


def binary(b, op, left, right):
    return b.data("BinaryOp", (left, right), op=op)


def branch(b, op, name, value, fill):
    with b.body(b.control("If", (binary(b, op, b.lookup(name), b.literal(value)),))):
        fill()


def counted_for(b, name, limit, fill):
    head = b.control("For")
    with b.body(head):
        with b.body(head, role="init"):
            b.bind(name, b.literal(0))
        with b.body(head, role="cond"):
            cond = binary(b, "lt", b.lookup(name), b.literal(limit))
        b.set_operands(head, (cond,))
        with b.body(head, role="step"):
            b.emit(b.data("UpdateOp", (b.lookup(name),), op="post_inc"))
        fill()
    return head


def test_every_kind_has_an_emitter():
    assert missing_emitters(Emitter()) == []


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_fixture_is_valid_ruby_and_stable(path):
    program = Program.load(path)
    text = lift_program(program)
    assert text == lift_program(Program.load(path))
    result = ruby("-c", store(path.stem, text))
    assert result.returncode == 0, result.stderr.decode()


def test_one_emitter_serves_many_programs():
    from lifting.base import lift
    emitter = Emitter()
    for path in FIXTURES:
        program = Program.load(path)
        assert lift(program, "ruby", emitter) == lift_program(program)


def test_fixtures_execute():
    clean = []
    for path in FIXTURES:
        result = ruby(store(path.stem, lift_program(Program.load(path))))
        assert b"SyntaxError" not in result.stderr, path.stem
        if result.returncode == 0:
            clean.append(path.stem)
    failed = sorted({p.stem for p in FIXTURES} - set(clean))
    print(f"exit 0: {len(clean)}/{len(FIXTURES)}, others: {failed}")
    assert len(clean) >= len(FIXTURES) - 4


TEXTS = ("", "plain", "\"q\" 'q'", "back\\slash \\n", "#{1 + 1} #$x #@y #", "a\nb\r\n\tc\0d\x1b\x7f",
         "caf\u00e9 \u2603 \U0001f600", "\\#{x}", "\u2028\u0085")


def test_string_escaping_round_trips():
    b = Builder("ruby")
    for text in TEXTS:
        show(b, b.data("MethodCall", (b.literal(text),), name="bytes"))
        show(b, b.literal("|"))
    found = " ".join(output("strings", b.finish())).split("|")
    assert [bytes(map(int, part.split())) for part in found[:-1]] == [t.encode() for t in TEXTS]


def test_interpolated_parts_are_escaped():
    b = Builder("ruby")
    b.bind("x", b.literal(7))
    show(b, b.data("StrInterp", (b.lookup("x"), b.literal('"in"')),
                   parts=['"#{x}\\', None, "#", None, ""]))
    assert output("interpolated", b.finish()) == ['"#{x}\\7#"in"']


def test_bytes_and_surrogates():
    raw = "".join(map(chr, range(256)))
    script = f"p({quote_bytes(raw)}.bytes == (0..255).to_a)\np({quote(chr(0xD800) + 'z')}.bytes)\n"
    result = ruby(store("bytes", script))
    assert result.stdout.decode().splitlines() == ["true", "[237, 160, 128, 122]"], result.stderr


def test_huge_and_negative_numbers():
    b = Builder("js")
    big = 7 ** 3000
    show(b, binary(b, "eq", b.data("Literal", type="bigint", value=big),
                   binary(b, "pow", b.literal(7), b.literal(3000))))
    show(b, binary(b, "pow", b.literal(-3), b.literal(2)))
    for value in (1e300, 1e-7, -2.5, 1e16):
        show(b, b.literal(value))
    assert output("numbers", b.finish()) == \
        ["true", "9", "1.0e+300", "1.0e-07", "-2.5", "1.0e+16"]


EXPECTED = {
    "INT_MAX": "9223372036854775807", "INT_MIN": "-9223372036854775808",
    "FLOAT_MAX": "1.7976931348623157e+308", "FLOAT_EPSILON": "2.220446049250313e-16",
    "NAN": "NaN", "INF": "Infinity", "NEG_INF": "-Infinity", "NEG_ZERO": "-0.0",
    "EMPTY_STR": '""', "NULL": "nil", "TRUE": "true", "FALSE": "false", "EMPTY_ARRAY": "[]",
}


@pytest.mark.parametrize("token", SPECIALS)
def test_special_token(token):
    b = Builder("ruby")
    show(b, b.data("MethodCall", (b.special(token),), name="inspect"))
    found = output(f"special_{token}", b.finish())
    assert found == [EXPECTED.get(token, '"' + "A" * 65536 + '"')]


ANSWERS = {
    "add": "17", "sub": "7", "mul": "60", "div": "2", "mod": "2", "pow": "248832",
    "concat": "125", "eq": "false", "ne": "true", "strict_eq": "false", "strict_ne": "true",
    "lt": "false", "le": "false", "gt": "true", "ge": "true", "cmp": "1", "and": "5",
    "or": "12", "xor": "false", "bit_and": "4", "bit_or": "13", "bit_xor": "9", "shl": "384",
    "shr": "0", "ushr": "0", "coalesce": "12",
}


@pytest.mark.parametrize("origin", ("ruby", "js", "php"))
def test_binary_operators(origin):
    b = Builder(origin)
    b.bind("a", b.literal(12))
    b.bind("b", b.literal(5))
    for op in BINARY:
        show(b, binary(b, op, b.lookup("a"), b.lookup("b")))
    wanted = dict(ANSWERS)
    if origin == "php":
        wanted.update({"and": "true", "or": "true"})
    assert output(f"binary_{origin}", b.finish()) == [wanted[op] for op in BINARY]


@pytest.mark.parametrize("origin", ("ruby", "js", "php"))
def test_unary_update_and_compound_operators(origin):
    b = Builder(origin)
    b.bind("a", b.literal(12))
    for op in ("not", "bit_not", "neg", "pos"):
        show(b, b.data("UnaryOp", (b.lookup("a"),), op=op))
    for op in UPDATE:
        show(b, b.data("UpdateOp", (b.lookup("a"),), op=op))
    wanted = ["false", "-13", "-12", "12", "13", "12", "12", "13"]
    for op in COMPOUND:
        b.bind("n", b.literal(12))
        b.bind("n", b.data("Assign", (b.literal(5), b.lookup("n")), op=op))
        b.bind("list", b.data("ArrayLit", (b.literal(12),)))
        b.emit(b.data("IndexStore", (b.lookup("list"), b.literal(5), b.literal(0)), op=op))
        b.bind("map", b.data("MapLit", (b.literal("k"), b.literal(12))))
        b.emit(b.data("PropSet", (b.lookup("map"), b.literal(5)), name="k", op=op))
        show(b, b.lookup("n"), b.data("Index", (b.lookup("list"), b.literal(0))),
             b.data("PropGet", (b.lookup("map"),), name="k"))
        answer = "true" if origin == "php" and op in ("and", "or") else ANSWERS[op]
        wanted += [answer] * 3
    assert output(f"compound_{origin}", b.finish()) == wanted


def test_every_operator_is_spelled():
    assert all(Emitter().spell_op(op) for op in OPS)


def test_foreign_truthiness():
    for origin, wanted in (("ruby", "11111"), ("js", "00110"), ("php", "00000")):
        b = Builder(origin)
        for value in (b.literal(0), b.literal(""), b.literal("0"), b.data("ArrayLit"),
                      b.special("NEG_ZERO")):
            b.bind("x", value)
            show(b, b.data("Ternary", (b.lookup("x"), b.literal(1), b.literal(0))))
        assert "".join(output(f"truth_{origin}", b.finish())) == wanted


NAMES = ("ok?", "x=", "end", "a$b", "Foo\\bar", "3d", "\u00e9", "Cap", "self", "p", "nil", "",
         "_1", "_9", "_10", "it", "__method__", "__FILE__", "__dir__", "BEGIN", "defined?", "class")


@pytest.mark.parametrize("origin", ("ruby", "js", "php"))
def test_names_are_mangled(origin):
    b = Builder(origin)
    for index, name in enumerate(NAMES * 2):
        func = b.control("Func", name=name)
        with b.body(func):
            b.jump("Return", (b.literal(index),))
        show(b, b.data("Call", (), (func,), name=name))
        show(b, b.data("Call", (func,), dynamic=True))
        klass = b.control("Class", name=name, props=[
            {"name": name, "member": member, "visibility": "public", "default": None}
            for member in ("instance", "static", "const")])
        with b.body(klass):
            for static in (False, True):
                method = b.control("Method", (), (klass,), name=name, static=static)
                with b.body(method):
                    b.param(method, "x", default=b.literal(1))
                    b.jump("Return", (b.lookup("x"),))
        made = b.data("New", (), (klass,), cls=name)
        for member in ("instance", "static", "const"):
            for owner in (made, klass, b.data("VarRef", scope="self", name="self")):
                b.emit(b.data("PropSet", (owner, b.literal(1)), name=name, member=member))
                b.emit(b.data("PropGet", (owner,), name=name, member=member))
        for args in ((), (b.literal(1),), (b.literal(1), b.literal(2))):
            b.emit(b.data("MethodCall", (made,) + args, name=name, safe=True))
            b.emit(b.data("StaticCall", args, (klass,), cls=name, name=name))
            b.emit(b.data("StaticCall", args, cls=name, name=name))
            b.emit(b.data("New", args, cls=name))
            b.emit(b.data("Call", args, name=name, arg_names=[name] * len(args)))
        for scope in ("global", "constant", "local"):
            b.emit(b.data("VarRef", scope=scope, name=name))
    program = b.finish()
    assert validate(program) == []
    result = ruby("-c", store(f"names_{origin}", lift_program(program)))
    assert result.returncode == 0, result.stderr.decode()


def test_operator_and_setter_methods():
    b = Builder("ruby")
    klass = b.control("Class", name="Box")
    b.declare_class("Box", klass)
    with b.body(klass):
        for name in ("+", "[]", "-@", "==", "!", "<=>", "value=", "full?"):
            method = b.control("Method", (), (klass,), name=name)
            with b.body(method):
                b.param(method, "x", default=b.literal(name))
                b.jump("Return", (b.lookup("x"),))
    b.bind("box", b.new("Box", ()))
    for name in ("+", "[]", "==", "<=>", "value="):
        show(b, b.data("MethodCall", (b.lookup("box"), b.literal(4)), name=name))
    for name in ("-@", "!", "full?"):
        show(b, b.data("MethodCall", (b.lookup("box"),), name=name))
    assert output("operator_methods", b.finish()) == ["4"] * 5 + ["-@", "!", "full?"]


def test_closures_capture_and_are_called():
    b = Builder("ruby")
    b.bind("total", b.literal(1))
    head = b.control("Closure")
    with b.body(head):
        b.param(head, "x")
        b.bind("total", b.data("Assign", (b.lookup("x"), b.lookup("total")), op="add"))
        b.jump("Return", (b.literal("called"),))
    b.bind("f", head)
    show(b, b.data("Call", (b.lookup("f"), b.literal(4)), dynamic=True), b.lookup("total"))
    program = b.finish()
    assert ".call(4)" in body_text(program)
    assert output("closure", program) == ["called", "5"]


def test_closure_reads_its_own_write_to_a_captured_variable():
    program = Program.load(ROOT / "testing/fixtures/ir/closure_capture.json")
    assert output("closure_capture", program) == ["6", "6"]


def test_js_functions_close_over_outer_variables():
    program = Program.load(ROOT / "testing/fixtures/ir/forward_and_nested_functions.json")
    text = body_text(program)
    assert "Object.define_method(:late_1) do |v7 = nil, *v8|" in text
    assert ".map(&method(:late_1))" in text


def test_yield_in_a_capturing_function():
    b = Builder("ruby")
    b.bind("base", b.literal(10))
    func = b.control("Func", name="apply")
    b.declare_func("apply", func)
    with b.body(func, isolated=False):
        b.jump("Return", (b.data("BlockYield", (b.lookup("base"),)),))
    block = b.control("Block")
    with b.body(block):
        b.param(block, "x")
        b.jump("Continue", (binary(b, "mul", b.lookup("x"), b.literal(3)),))
    show(b, b.call("apply", (block,), block=True))
    assert output("yield_capture", b.finish()) == ["30"]


def test_closure_passed_as_a_block():
    b = Builder("ruby")
    head = b.control("Closure")
    with b.body(head):
        b.param(head, "x")
        b.jump("Return", (binary(b, "mul", b.lookup("x"), b.literal(2)),))
    b.bind("f", head)
    items = b.data("ArrayLit", (b.literal(1), b.literal(2)))
    show(b, b.data("MethodCall", (items, b.lookup("f")), name="map", block=True))
    program = b.finish()
    assert ".map(&v" in body_text(program)
    assert output("closure_block", program) == ["2", "4"]


def test_loop_condition_with_statements():
    program = Program.load(ROOT / "testing/fixtures/ir/loop_statement_condition.json")
    assert "break unless" in body_text(program)
    assert output("loop_condition", program) == ["1", "2"]


def test_for_step_runs_after_next():
    b = Builder("js")

    def fill():
        branch(b, "eq", "i", 1, lambda: b.jump("Continue"))
        branch(b, "eq", "i", 3, lambda: b.jump("Break"))
        show(b, b.lookup("i"))

    counted_for(b, "i", 9, fill)
    show(b, b.literal("end"), b.lookup("i"))
    assert output("for_next", b.finish()) == ["0", "2", "end", "3"]


def test_do_while_continue_checks_the_condition():
    b = Builder("js")
    b.bind("n", b.literal(0))
    head = b.control("DoWhile")
    with b.body(head):
        b.emit(b.data("UpdateOp", (b.lookup("n"),), op="pre_inc"))
        branch(b, "eq", "n", 2, lambda: b.jump("Continue"))
        show(b, b.lookup("n"))
        with b.body(head, role="cond"):
            cond = binary(b, "lt", b.lookup("n"), b.literal(3))
        b.set_operands(head, (cond,))
    assert output("do_while_next", b.finish()) == ["1", "3"]


@pytest.mark.parametrize("kind,wanted", (
    ("Break", ["0 0", "1 0", "end 1 1"]),
    ("Continue", ["0 0", "1 0", "2 0", "end 3 1"]),
))
def test_nested_jump_levels(kind, wanted):
    b = Builder("js")

    def line(first):
        show(b, b.data("StrInterp", (b.lookup("i"), b.lookup("j")), parts=[first, None, " ", None]))

    def inner():
        def leave():
            if kind == "Continue":
                b.jump("Continue", level=2)
            else:
                branch(b, "eq", "i", 1, lambda: b.jump("Break", level=2))
                b.jump("Break")

        branch(b, "eq", "j", 1, leave)
        line("")

    counted_for(b, "i", 3, lambda: counted_for(b, "j", 3, inner))
    line("end ")
    assert output(f"levels_{kind}", b.finish()) == wanted


def switch(b, subject, cases):
    head = b.control("Switch", (subject,))
    with b.body(head):
        for test, fill in cases:
            if test is None:
                case = b.control("Default", (), (head,))
            else:
                case = b.control("Case", (b.literal(test),), (head,))
            with b.body(case):
                fill()


def looped_switch(b, cases):
    b.bind("list", b.data("ArrayLit", [b.literal(v) for v in (1, 2, 3, 4)]))
    head = b.control("ForEach", (b.lookup("list"),))
    with b.body(head):
        b.param(head, "x", role="value")
        switch(b, b.lookup("x"), cases)
        show(b, b.literal("after"))


def test_switch_falls_through():
    b = Builder("js")
    looped_switch(b, (
        (1, lambda: show(b, b.literal("one"))),
        (None, lambda: show(b, b.literal("other"))),
        (2, lambda: (show(b, b.literal("two")), b.jump("Break"))),
        (3, lambda: (branch(b, "eq", "x", 3, lambda: b.jump("Continue", level=2)),
                     show(b, b.literal("never")))),
    ))
    assert output("switch_fall", b.finish()) == \
        ["one", "other", "two", "after", "two", "after", "other", "two", "after"]


def test_tidy_switch_becomes_case_when():
    b = Builder("ruby")
    looped_switch(b, (
        (1, lambda: None),
        (2, lambda: (show(b, b.literal("low")), b.jump("Break"))),
        (3, lambda: b.jump("Break")),
        (None, lambda: show(b, b.literal("other"))),
    ))
    program = b.finish()
    assert "when 1, 2\n" in body_text(program)
    assert "while" not in body_text(program)
    assert output("switch_tidy", program) == \
        ["low", "after", "low", "after", "after", "other", "after"]


def test_early_break_leaves_only_the_switch():
    b = Builder("php")
    looped_switch(b, (
        (1, lambda: (branch(b, "eq", "x", 1, lambda: b.jump("Break")),
                     show(b, b.literal("never")))),
        (2, lambda: (show(b, b.literal("two")), b.jump("Break", level=2))),
    ))
    assert output("switch_early", b.finish()) == ["after", "two"]


def test_mutated_operand_fed_by_a_spread():
    b = Builder("js")
    spread = b.data("Spread", (b.special("NULL"),))
    b.emit(b.data("UpdateOp", (spread,), op="post_inc"))
    b.emit(b.data("IndexStore", (spread, b.literal(1)), append=True))
    b.emit(b.data("Unset", (spread,)))
    b.emit(b.data("Destructure", (b.literal(1), spread), keys=[0]))
    b.opaque("x", uses=(), is_expr=True)
    result = ruby("-c", store("spread_target", lift_program(b.finish())))
    assert result.returncode == 0, result.stderr.decode()


def test_chain_order_and_foreign_throw():
    b = Builder("js")
    head = b.control("Try")
    with b.body(head):
        b.jump("Throw", (b.literal("text"),))
    caught = b.control("Catch", (), (head,))
    with b.body(caught):
        b.param(caught, "e", role="exception")
        show(b, b.lookup("e"))
    with b.body(b.control("Finally", (), (head,))):
        show(b, b.literal("last"))
    assert output("throw", b.finish()) == ["text", "last"]


def test_unknown_exception_type_and_parent():
    b = Builder("php")
    klass = b.control("Class", name="Oops", parent="Missing\\Base")
    b.declare_class("Oops", klass)
    with b.body(klass):
        pass
    head = b.control("Try")
    with b.body(head):
        b.emit(b.data("MethodCall", (b.literal(1), b.literal(2)), name="nope"))
        b.emit(binary(b, "div", b.literal(1), b.literal(0)))
    caught = b.control("Catch", (), (head,), types=["Not\\Defined"])
    with b.body(caught):
        b.param(caught, "e", role="exception")
        show(b, b.literal("caught"))
    show(b, b.call("__instanceof", (b.new("Oops", ()), klass)))
    assert output("unknown_types", b.finish()) == ["caught", "true"]


def test_parameters_in_any_order():
    roles = ("rest", "positional", "keyword_rest", "keyword", "block", "positional", "rest",
             "keyword", "block", "positional", "keyword_rest", "key")
    rng = random.Random(3)
    b = Builder("ruby")
    for index in range(60):
        kind = ("Func", "Closure", "Block")[index % 3]
        attrs = {"name": "f"} if kind == "Func" else {}
        head = b.control(kind, **attrs)
        b.program.nodes[head].origin = rng.choice(("ruby", "js", "php"))
        with b.body(head):
            for position, role in enumerate(rng.sample(roles, 6)):
                name = rng.choice(("a", "if", "Up", "v1", "_1", f"p{position}"))
                default = b.literal(1) if rng.random() < 0.4 else None
                b.param(head, name, default=default, role=role)
            b.jump("Return")
    program = b.finish()
    assert validate(program) == []
    result = ruby("-c", store("parameters", lift_program(program)))
    assert result.returncode == 0, result.stderr.decode()


def test_keyword_arguments_follow_positional_ones():
    b = Builder("ruby")
    area = b.control("Func", name="area")
    b.declare_func("area", area)
    with b.body(area):
        b.param(area, "x")
        b.param(area, "if", role="keyword")
        b.jump("Return", (binary(b, "sub", b.lookup("x"), b.lookup("if")),))
    show(b, b.call("area", (b.literal(3), b.literal(10)), arg_names=["if", None]))
    assert output("keywords", b.finish()) == ["7"]


def test_opaque_text_is_contained():
    b = Builder("ruby")
    b.bind("x", b.literal(4))
    b.opaque("x += 1\ny = \"#{x}!\"\n", uses=("x",))
    show(b, b.lookup("x"), b.data("VarRef", scope="local", name="y"))
    func = b.control("Func", name="broken")
    with b.body(func):
        b.opaque("class (((")
        b.opaque("X = 1; break; retry")
        b.jump("Return", (b.literal("fine"),))
    show(b, b.data("Call", (), (func,), name="broken"))
    assert output("opaque", b.finish()) == ["5", "5!", "fine"]


def test_invalid_regular_expressions_stay_valid_ruby():
    b = Builder("js")
    for pattern in ("(", "[z-a]", "a/b", "#{x}", "^[a-z]+\\d*$", "(?<n>a)", "[^]", "*", "\n"):
        b.emit(b.data("RegexLit", pattern=pattern, flags="gimsuy"))
    assert execute("regex", b.finish()).returncode == 0


def test_constructor_defaults_and_super():
    b = Builder("php")
    parent = b.control("Class", (b.literal(5),), name="Base", props=[
        {"name": "n", "member": "instance", "visibility": "protected", "default": 0}])
    b.declare_class("Base", parent)
    with b.body(parent):
        pass
    child = b.control("Class", (), (parent,), name="Child", parent="Base")
    b.declare_class("Child", child)
    with b.body(child):
        init = b.control("Method", (), (child,), name="__constructor", role="constructor")
        with b.body(init):
            b.emit(b.data("StaticCall", (), cls="__super", name="__constructor"))
            me = b.data("VarRef", scope="self", name="self")
            b.emit(b.data("PropSet", (me, b.literal(2)), name="n", op="add"))
    show(b, b.data("PropGet", (b.new("Child", ()),), name="n"))
    assert output("super", b.finish()) == ["7"]


RESERVED_NAMES = ("_1", "_8", "_9", "it", "__method__", "__FILE__", "__LINE__", "BEGIN", "end",
                  "class", "self", "nil", "defined?")


@pytest.mark.parametrize("origin", ("ruby", "js", "php"))
def test_reserved_names_work_as_methods_parameters_and_locals(origin):
    b = Builder(origin)
    klass = b.control("Class", name="Holder")
    b.declare_class("Holder", klass)
    with b.body(klass):
        for index, name in enumerate(RESERVED_NAMES):
            method = b.control("Method", (), (klass,), name=name)
            with b.body(method):
                b.param(method, name, default=b.literal(index), role="keyword")
                b.jump("Return", (b.lookup(name),))
    b.bind("made", b.new("Holder", ()))
    for name in RESERVED_NAMES:
        show(b, b.data("MethodCall", (b.lookup("made"),), name=name))
        func = b.control("Func", name=name)
        with b.body(func):
            b.param(func, name)
            b.jump("Return", (b.lookup(name),))
        show(b, b.data("Call", (b.literal("own"),), (func,), name=name))
        if origin == "ruby":
            b.opaque("1", uses=())
            b.emit(b.data("VarRef", scope="local", name=name))
    wanted = [text for index in range(len(RESERVED_NAMES)) for text in (str(index), "own")]
    assert output(f"reserved_{origin}", b.finish()) == wanted


DANGEROUS = ("abort", "at_exit", "autoload", "binding", "catch", "class_eval", "eval", "exec",
             "exit", "exit!", "fork", "gets", "instance_eval", "instance_exec", "load", "loop",
             "module_eval", "open", "popen", "public_send", "raise", "readline", "readlines",
             "select", "send", "__send__", "spawn", "syscall", "system", "test", "throw", "trap",
             "unlink", "delete", "write", "kill", "`")


@pytest.mark.parametrize("origin", ("js", "php"))
def test_foreign_code_cannot_reach_processes_files_or_eval(origin, tmp_path):
    marker = tmp_path / "marker"
    marker.write_text("kept")
    b = Builder(origin)
    text = b.literal(f"rm {marker}")
    path = b.literal(str(marker))
    system = b.literal("system")
    owners = [b.literal("rm"), b.literal(None), b.literal(1), b.data("ArrayLit", (path,)),
              b.data("VarRef", scope="self", name="self")]
    owners += [b.data("VarRef", scope="constant", name=name)
               for name in ("Kernel", "Process", "File", "IO", "Object", "Object::File")]
    calls = []
    for name in DANGEROUS:
        for args in ((), (path,), (text,), (system, text), (b.literal("TERM"), b.literal(1))):
            calls.append(lambda name=name, args=args: b.data("Call", args, name=name))
            for owner in owners:
                calls.append(lambda name=name, args=args, owner=owner: b.data(
                    "MethodCall", (owner,) + args, name=name))
            for cls in ("Kernel", "Process", "File", "IO", "Dir", "Object", "Object\\File"):
                calls.append(lambda name=name, args=args, cls=cls: b.data(
                    "StaticCall", args, cls=cls, name=name))
    for library in ("open3", str(marker)):
        calls.append(lambda library=library: b.data("Call", (b.literal(library),), name="require"))
    b.emit(b.data("New", (path, b.literal("w")), cls="File"))
    for call in calls:
        head = b.control("Try")
        with b.body(head):
            b.emit(call())
        with b.body(b.control("Catch", (), (head,))):
            b.emit(b.literal(0))
    show(b, b.literal("end"))
    path = store(f"dangerous_{origin}", lift_program(b.finish()))
    result = subprocess.run(["ruby", "-W0", str(path)], capture_output=True, timeout=30,
                            stdin=subprocess.DEVNULL, cwd=tmp_path)
    assert result.returncode == 0, result.stderr.decode()
    assert result.stdout.decode().splitlines()[-1] == "end"
    assert marker.read_text() == "kept"
    assert [p.name for p in tmp_path.iterdir()] == ["marker"]


@pytest.mark.parametrize("origin", ("js", "php"))
def test_shared_names_reach_only_methods_of_the_program(origin):
    names = sorted(n for n in SHARED_METHODS if n.isidentifier() and n not in (
        "class", "dup", "freeze", "inspect", "instance_variables", "itself", "methods",
        "object_id", "respond_to", "tap", "to_s"))
    b = Builder(origin)
    for name in sorted(set(names) - {"test"}):
        show(b, binary(b, "eq", b.data("MethodCall", (b.literal("x"), b.literal("y")), name=name),
                       b.literal(None)))
    assert set(output(f"shared_{origin}", b.finish())) == {"true"}
    b = Builder(origin)
    klass = b.control("Class", name="Holder")
    b.declare_class("Holder", klass)
    with b.body(klass):
        for name in names:
            method = b.control("Method", (), (klass,), name=name)
            with b.body(method):
                b.jump("Return", (b.literal(name),))
    b.bind("made", b.new("Holder", ()))
    for name in ("method", "send", "test", "open", "display", "format", "select", "hash"):
        show(b, b.data("MethodCall", (b.lookup("made"),), name=name))
    assert output(f"shared_own_{origin}", b.finish()) == \
        ["method", "send", "test", "open", "display", "format", "select", "hash"]


VALUES = ("nil", "true", "int", "float", "str", "list", "map", "object")


def sample_values(b):
    return dict(zip(VALUES, (
        b.literal(None), b.literal(True), b.literal(3), b.literal(1.5), b.literal("text"),
        b.data("ArrayLit", (b.literal(1),)), b.data("MapLit", (b.literal("k"), b.literal(1))),
        b.data("New", (), cls="Unknown"))))


@pytest.mark.parametrize("origin", ("js", "php"))
def test_foreign_operations_tolerate_any_types(origin):
    b = Builder(origin)
    for name, nid in sample_values(b).items():
        b.bind(name, nid)
    pairs = [(b.lookup(x), b.lookup(y)) for x in VALUES for y in VALUES]
    for left, right in pairs:
        for op in BINARY:
            if op not in ("div", "mod"):
                b.emit(binary(b, op, left, right))
        b.emit(b.data("Index", (left, right)))
        b.emit(b.data("MethodCall", (left, right), name="missing"))
        b.emit(b.data("MethodCall", (left, right, right, right), name="slice"))
        b.emit(b.data("PropGet", (left, right)))
        b.emit(b.data("Call", (left, right), dynamic=True))
        b.emit(b.data("New", (left, right), dynamic=True))
        for op in (None, "add", "concat", "coalesce"):
            b.emit(b.data("PropSet", (left, right, b.literal("field")), op=op))
    for name in VALUES:
        for op in ("neg", "pos", "bit_not", "not"):
            b.emit(b.data("UnaryOp", (b.lookup(name),), op=op))
    for left in VALUES:
        for right in VALUES:
            b.bind("box", b.lookup(left))
            for op in (None, "add", "mul"):
                b.emit(b.data("IndexStore", (b.lookup("box"), b.lookup(right), b.lookup(right)),
                              op=op))
            b.emit(b.data("Unset", (b.lookup("box"), b.lookup(right))))
        b.bind("box", b.lookup(left))
        b.emit(b.data("UpdateOp", (b.lookup("box"),), op="post_inc"))
    show(b, b.literal("end"))
    assert output(f"tolerant_{origin}", b.finish())[-1] == "end"


def test_retry_inside_a_foreach_leaves_the_loop_first():
    b = Builder("ruby")
    b.bind("tries", b.literal(0))
    head = b.control("Try")
    with b.body(head):
        b.emit(b.data("UpdateOp", (b.lookup("tries"),), op="pre_inc"))
        b.jump("Throw", (b.new("StandardError", (b.literal("again"),)),))
    with b.body(b.control("Catch", (), (head,))):
        items = b.data("ArrayLit", (b.literal(1), b.literal(2)))
        outer = b.control("ForEach", (items,))
        with b.body(outer):
            b.param(outer, "x", role="value")
            loop = b.control("While", (b.literal(True),))
            with b.body(loop):
                branch(b, "lt", "tries", 3, lambda: b.jump("Retry"))
                b.jump("Break")
            show(b, b.lookup("x"))
    show(b, b.lookup("tries"))
    assert output("retry_foreach", b.finish()) == ["1", "2", "3"]


def test_an_undefined_bound_ends_a_foreign_loop():
    b = Builder("js")
    b.declare("bound")
    b.bind("i", b.literal(0))
    head = b.control("While")
    with b.body(head):
        with b.body(head, role="cond"):
            cond = binary(b, "le", b.lookup("i"), b.lookup("bound"))
        b.set_operands(head, (cond,))
        b.emit(b.data("UpdateOp", (b.lookup("i"),), op="post_inc"))
    show(b, b.lookup("i"))
    assert output("undefined_bound", b.finish()) == ["0"]


def test_foreign_calls_do_not_swallow_exceptions_of_the_program():
    b = Builder("js")
    head = b.control("Closure")
    with b.body(head):
        b.jump("Throw", (b.new("TypeError", (b.literal("own"),)),))
    b.bind("f", head)
    items = b.data("ArrayLit", (b.literal(1),))
    for call in (lambda: b.data("Call", (b.lookup("f"),), dynamic=True),
                 lambda: b.data("MethodCall", (b.lookup("f"),), name="call"),
                 lambda: b.data("MethodCall", (items, b.lookup("f")), name="forEach")):
        attempt = b.control("Try")
        with b.body(attempt):
            b.emit(call())
        caught = b.control("Catch", (), (attempt,))
        with b.body(caught):
            b.param(caught, "e", role="exception")
            show(b, b.data("PropGet", (b.lookup("e"),), name="message"))
    assert output("own_errors", b.finish()) == ["own"] * 3


def test_ruby_operations_stay_native():
    b = Builder("ruby")
    b.declare("x")
    b.emit(binary(b, "add", b.lookup("x"), b.literal(1)))
    b.emit(b.data("Index", (b.lookup("x"), b.literal(1))))
    b.emit(b.data("MethodCall", (b.lookup("x"),), name="length"))
    b.emit(b.data("Call", (b.lookup("x"),), dynamic=True))
    text = lift_program(b.finish())
    assert "rescue" not in text and "__" not in text
    assert ["(v1 + 1)", "v1[1]", "v1.length()", "v1.call()"] == \
        [line.partition(" = ")[2] for line in text.splitlines()[1:]]


@pytest.mark.parametrize("origin", ("js", "php"))
def test_foreign_closures_accept_any_argument_count(origin):
    b = Builder(origin)
    head = b.control("Closure")
    with b.body(head):
        b.param(head, "x")
        b.param(head, "y")
        b.jump("Return", (b.lookup("x"),))
    b.bind("f", head)
    for args in ((), (b.literal(1),), [b.literal(v) for v in (1, 2, 3)]):
        b.emit(b.data("Call", (b.lookup("f"), *args), dynamic=True))
    items = b.data("ArrayLit", (b.literal(5), b.literal(6)))
    for name in ("each_with_index", "map", "each"):
        b.emit(b.data("MethodCall", (items, b.lookup("f")), name=name, block=True))
    show(b, b.data("MethodCall", (items, b.lookup("f")), name="map", block=True))
    assert output(f"arity_{origin}", b.finish()) == ["5", "6"]


def test_ruby_lambdas_keep_their_arity():
    b = Builder("ruby")
    head = b.control("Closure")
    with b.body(head):
        b.param(head, "x")
    b.bind("f", head)
    b.emit(b.data("Call", (b.lookup("f"),), dynamic=True))
    result = execute("strict_arity", b.finish())
    assert b"wrong number of arguments (given 0, expected 1)" in result.stderr


def test_only_needed_helpers_are_printed():
    b = Builder("ruby")
    show(b, b.literal(1))
    assert lift_program(b.finish()) == "puts(1)\n"
    b = Builder("js")
    b.bind("x", b.literal(1))
    show(b, b.data("Ternary", (b.lookup("x"), b.literal(1), b.literal(2))))
    text = lift_program(b.finish())
    assert text.startswith("def __js_true(value)\n") and text.count("def __") == 1


def test_every_helper_group_compiles_alone():
    for name in PARTS:
        path = store("helper", needed_prelude([name]))
        assert ruby("-c", path).returncode == 0, name


def test_command_line():
    result = subprocess.run(["python3", "-m", "lifting.ruby", str(FIXTURES[0])], cwd=ROOT,
                            capture_output=True, timeout=30)
    assert result.returncode == 0
    assert result.stdout.decode() == lift_program(Program.load(FIXTURES[0]))


CONTROL_JUMPS = ("Break", "Continue", "Redo", "Retry", "Return")


def random_program(rng, sources):
    program = rng.choice(sources).clone()
    program.absorb(rng.choice([s for s in sources if s.control_seqs()]))
    for _ in range(rng.randint(0, 2)):
        program.absorb(rng.choice(sources))
    donors = [p.seq for p in program.sequences(library=True) if p.seq.role == "body"]
    for _ in range(rng.randint(2, 10)):
        seq = rng.choice(donors)
        places = [p.seq for p in program.sequences()
                  if p.seq.role != "init" and not any(q.seq is p.seq for q in seq.walk())]
        if places:
            parent = rng.choice(places)
            headers = sum(isinstance(i, Seq) and i.is_header() for i in parent.items)
            program.attach(seq, parent, rng.randint(min(headers, len(parent.items)),
                                                    len(parent.items)))
    values = [n.nid for n in program.value_nodes()]
    for _ in range(rng.randint(5, 40)):
        slot = rng.randrange(len(program.slots))
        nid = rng.choice(values)
        if not program.would_cycle(slot, nid):
            program.slots[slot] = nid
    for _ in range(rng.randint(0, 6)):
        kind = rng.choice(CONTROL_JUMPS)
        attrs = {"level": rng.randint(1, 4)} if kind in ("Break", "Continue") else {}
        node = program.new_node(kind, origin="ruby", attrs=attrs)
        parent = rng.choice([p.seq for p in program.sequences()])
        parent.items.insert(rng.randint(0, len(parent.items)), node.nid)
    for node in program.nodes.values():
        node.origin = rng.choice(("ruby", "js", "php")) if rng.random() < 0.2 else node.origin
        if node.KIND == "Param" and rng.random() < 0.1:
            role = rng.choice(("rest", "block", "keyword_rest", "positional", "key"))
            node.attrs["role"] = role
        op = node.attrs.get("op")
        if op is not None and rng.random() < 0.2:
            compound = node.KIND in ("Assign", "IndexStore", "PropSet")
            node.attrs["op"] = rng.choice(same_arity(op, compound))
        if node.KIND == "Literal" and rng.random() < 0.1:
            node.attrs.update(type="special", value=rng.choice(SPECIALS))
    program.prune()
    return program


def check_batch(paths, *options):
    checker = store("checker", CHECKER)
    result = subprocess.run(["ruby", "-W0", *options, str(checker), *map(str, paths)],
                            capture_output=True, timeout=300)
    lines = result.stdout.decode().splitlines()
    assert lines and lines[-1].startswith(f"checked {len(paths)} "), result.stderr.decode()
    return [line for line in lines if line.startswith(str(WORK)) and ".rb: " in line], lines


@pytest.mark.parametrize("parser", ("prism", "parse.y"))
def test_random_programs_are_valid_ruby(parser):
    rng = random.Random(SEED)
    sources = [Program.load(p) for p in FIXTURES]
    paths = []
    for index in range(STRESS):
        program = random_program(rng, sources)
        assert validate(program) == [], index
        (WORK / f"stress_{index:03}.json").write_text(json.dumps(program.to_json()))
        paths.append(store(f"stress_{index:03}", lift_program(program)))
    bad, lines = check_batch(paths, f"--parser={parser}")
    print(f"{parser}: {STRESS - len(bad)}/{STRESS} stress programs compile")
    assert not bad, "\n".join(lines[:60])

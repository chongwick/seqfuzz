import json
import random
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from lifting.base import missing_emitters
from lifting.php import BUILTIN_CLASSES, RIGID_METHODS, Emitter, lift_program, skeleton
from nodes.base import LANGUAGES
from nodes.ops import BINARY, COMPOUND, SPECIALS, UNARY, UPDATE, same_arity
from nodes.program import Program, Seq
from nodes.validate import validate
from translation.builder import Builder

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "testing" / "data" / "work" / "lift_php"
FIXTURES = sorted((ROOT / "testing" / "fixtures" / "ir").glob("*.json"))
STRESS_SEED = 20260
STRESS_COUNT = 300
HOSTILE_NAMES = ("each_with_index?", "push!", "a=", "[]", "+", "$jq", "class", "list", "print", "exit",
                 "function", "self", "static", "parent", "int", "Foo\\Bar", "Foo::Bar", "caf\u00e9", "",
                 "9lives", "__construct", "__get", "__toString", "__callStatic", "strlen", "Exception",
                 "__halt_compiler", "a b", "a'b", "isset", "array", "enum", "readonly", "match",
                 "__autoload", "__assert", "__clone", "#private", "null", "true")


def write(name, text):
    WORK.mkdir(parents=True, exist_ok=True)
    path = WORK / f"{name}.php"
    path.write_bytes(text.encode("utf-8"))
    return path


def lint(path):
    done = subprocess.run(["php", "-l", str(path)], capture_output=True, timeout=60)
    return done.returncode == 0, (done.stdout + done.stderr).decode("utf-8", "replace")


def execute(path, timeout=10):
    try:
        done = subprocess.run(["php", "-d", "memory_limit=256M", str(path)], capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=timeout, cwd=WORK)
    except subprocess.TimeoutExpired as expired:
        return None, (expired.stdout or b"").decode("utf-8", "replace")
    return done.returncode, (done.stdout + done.stderr).decode("utf-8", "replace")


def accepted(name, text):
    path = write(name, text)
    good, report = lint(path)
    assert good, f"{path}: {report}"
    return path


def output(name, program):
    assert validate(program) == []
    code, text = execute(accepted(name, lift_program(program)))
    assert code == 0, text
    return text


def program_text(program):
    assert validate(program) == []
    return lift_program(program).rpartition("return $value;\n}\n")[2]


def dump(b, nid):
    return b.emit(b.call("var_dump", (nid,)))


def show(b, nid):
    return b.emit(b.data("Print", (nid,), newline=True))


def test_every_kind_has_an_emitter():
    assert missing_emitters(Emitter()) == []


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_fixture_lifts_deterministically_and_lints(path):
    program = Program.load(path)
    text = lift_program(program)
    assert text.startswith("<?php\n")
    assert text == lift_program(Program.load(path)) == lift_program(program)
    accepted(f"fixture_{path.stem}", text)


def test_fixtures_execute_without_syntax_errors():
    paths = [accepted(f"run_{p.stem}", lift_program(Program.load(p))) for p in FIXTURES]
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(execute, paths))
    broken = [p.stem for p, (_, text) in zip(paths, results)
              if "syntax error" in text or "Parse error" in text]
    clean = [p.stem for p, (code, _) in zip(paths, results) if code == 0]
    others = {p.stem: code for p, (code, _) in zip(paths, results) if code != 0}
    print(f"exit 0: {len(clean)} of {len(paths)}; others: {others}")
    assert not broken
    assert len(clean) >= len(paths) - 7


@pytest.mark.parametrize("value", [
    "", "plain", "it's", 'say "hi"', "back\\slash", "trail\\", "$var {$x} ${y}", "line\nbreak\r\n\ttab",
    "\\'", "\\\\n", "nul\0byte", "caf\u00e9 \U0001f600", "\ud800", "?> <?php", "\x7f1", "/* */ // #",
], ids=ascii)
def test_string_escaping_round_trips(value):
    b = Builder("php")
    show(b, b.call("bin2hex", (b.literal(value),)))
    expected = value.encode("utf-8", "surrogatepass").hex()
    assert output("escape", b.finish()).strip() == expected


def test_strings_inside_indented_bodies_keep_their_newlines():
    b = Builder("php")
    with b.body(b.control("If", (b.literal(True),))):
        b.emit(b.data("Print", (b.literal("a\nb"),)))
    assert output("newline", b.finish()) == "a\nb"


def test_bytes_round_trip():
    b = Builder("php")
    raw = "".join(map(chr, range(256)))
    show(b, b.call("bin2hex", (b.data("Literal", type="bytes", value=raw),)))
    assert output("bytes", b.finish()).strip() == bytes(range(256)).hex()


def test_numbers():
    b = Builder("php")
    for value in (0, -5, 2 ** 63 - 1, -2 ** 63, 1.5, -2.0, 1e300, 1e-7):
        dump(b, b.literal(value))
    for value in (2 ** 63, -2 ** 70):
        b.emit(b.call("strlen", (b.data("Literal", type="bigint", value=value),)))
    found = output("numbers", b.finish()).split()
    assert found == ["int(0)", "int(-5)", "int(9223372036854775807)", "int(-9223372036854775808)",
                     "float(1.5)", "float(-2)", "float(1.0E+300)", "float(1.0E-7)"]


def test_special_tokens():
    b = Builder("php")
    for token in SPECIALS:
        if token != "HUGE_STR":
            dump(b, b.special(token))
    dump(b, b.call("strlen", (b.special("HUGE_STR"),)))
    found = output("special", b.finish()).split()
    assert found == ["int(9223372036854775807)", "int(-9223372036854775808)",
                     "float(1.7976931348623157E+308)", "float(2.220446049250313E-16)", "float(NAN)",
                     "float(INF)", "float(-INF)", "float(-0)", "string(0)", '""', "NULL", "bool(true)",
                     "bool(false)", "array(0)", "{", "}", "int(65536)"]


@pytest.mark.parametrize("op,left,right,expected", [
    ("add", 7, 2, "int(9)"), ("sub", 7, 2, "int(5)"), ("mul", 7, 2, "int(14)"),
    ("div", 7, 2, "float(3.5)"), ("mod", 7, 2, "int(1)"), ("pow", 7, 2, "int(49)"),
    ("concat", 7, 2, 'string(2) "72"'), ("eq", 7, "7", "bool(true)"), ("ne", 7, "7", "bool(false)"),
    ("strict_eq", 7, "7", "bool(false)"), ("strict_ne", 7, "7", "bool(true)"),
    ("lt", 7, 2, "bool(false)"), ("le", 2, 2, "bool(true)"), ("gt", 7, 2, "bool(true)"),
    ("ge", 1, 2, "bool(false)"), ("cmp", 7, 2, "int(1)"), ("and", 7, 0, "bool(false)"),
    ("or", 7, 0, "bool(true)"), ("xor", 7, 2, "bool(false)"), ("bit_and", 7, 2, "int(2)"),
    ("bit_or", 5, 2, "int(7)"), ("bit_xor", 7, 2, "int(5)"), ("shl", 7, 2, "int(28)"),
    ("shr", -8, 1, "int(-4)"), ("ushr", -1, 60, "int(15)"), ("coalesce", None, 2, "int(2)"),
])
def test_binary_operators(op, left, right, expected):
    b = Builder("php")
    dump(b, b.data("BinaryOp", (b.literal(left), b.literal(right)), op=op))
    if op in COMPOUND:
        b.bind("x", b.literal(left))
        b.bind("x", b.data("Assign", (b.literal(right), b.lookup("x")), op=op))
        dump(b, b.lookup("x"))
        b.bind("a", b.data("ArrayLit", (b.literal(left),)))
        zero = b.literal(0)
        b.emit(b.data("IndexStore", (b.lookup("a"), b.literal(right), zero), op=op))
        dump(b, b.data("Index", (b.lookup("a"), zero)))
        b.bind("o", b.new("stdClass", ()))
        b.emit(b.data("PropSet", (b.lookup("o"), b.literal(left)), name="p"))
        b.emit(b.data("PropSet", (b.lookup("o"), b.literal(right)), name="p", op=op))
        dump(b, b.data("PropGet", (b.lookup("o"),), name="p"))
    found = output(f"binary_{op}", b.finish()).split("\n")
    assert set(found) == {expected, ""}
    assert len(found) == (5 if op in COMPOUND else 2)


def test_binary_cases_cover_every_operator():
    cases = test_binary_operators.pytestmark[0].args[1]
    assert {c[0] for c in cases} == set(BINARY)


def test_unary_and_update_operators():
    b = Builder("php")
    for op in UNARY:
        dump(b, b.data("UnaryOp", (b.literal(5),), op=op))
    b.bind("i", b.literal(5))
    for op in UPDATE:
        dump(b, b.data("UpdateOp", (b.lookup("i"),), op=op))
    dump(b, b.lookup("i"))
    assert UNARY == ("not", "bit_not", "neg", "pos")
    assert UPDATE == ("pre_inc", "pre_dec", "post_inc", "post_dec")
    assert output("unary", b.finish()).split() == [
        "bool(false)", "int(-6)", "int(-5)", "int(5)", "int(6)", "int(5)", "int(5)", "int(6)", "int(5)"]


def test_compound_spelling_only_when_the_previous_value_is_the_same_variable():
    b = Builder("php")
    b.bind("x", b.literal(1))
    b.bind("y", b.literal(2))
    b.bind("x", b.data("Assign", (b.literal(3), b.lookup("x")), op="add"))
    b.bind("y", b.data("Assign", (b.literal(3), b.lookup("x")), op="add"))
    text = program_text(b.finish())
    assert "$v1 += $v3;" in text
    assert "$v2 = ($v1 + $v5);" in text


def test_foreign_string_addition_concatenates():
    b = Builder("js")
    b.bind("s", b.literal("a"))
    b.bind("s", b.data("Assign", (b.literal(1), b.lookup("s")), op="add"))
    show(b, b.data("BinaryOp", (b.literal(2), b.lookup("s")), op="add"))
    assert output("concat", b.finish()) == "2a1\n"


def loop_with(kind, test, shape):
    b = Builder("php")
    if kind == "For":
        with b.body(b.control("If", (b.literal(False),))):
            loop = b.control(kind)
            with b.body(loop):
                with b.body(loop, role="cond"):
                    b.set_operands(loop, (shape(b, test(b)),))
                b.jump("Break")
    else:
        loop = b.control(kind)
        with b.body(loop):
            with b.body(loop, role="cond"):
                b.set_operands(loop, (shape(b, test(b)),))
            b.jump("Break")
    return b.finish()


def test_inlined_special_operands_never_fail_at_compile_time():
    shapes = [lambda b, v, op=op: b.data("UnaryOp", (v,), op=op) for op in UNARY]
    shapes += [lambda b, v, to=to: b.data("Convert", (v,), to=to)
               for to in ("int", "float", "str", "bool", "array", "object")]
    shapes += [
        lambda b, v: b.data("MapLit", (v, v)),
        lambda b, v: b.data("MapLit", (b.data("ArrayLit", (v,)), v)),
        lambda b, v: b.data("MapLit", (b.data("BinaryOp", (v, v), op="add"), v)),
        lambda b, v: b.data("Index", (v, v)),
        lambda b, v: b.data("PropGet", (v,), name="x"),
        lambda b, v: b.data("PropGet", (v,), name="x", safe=True),
        lambda b, v: b.data("PropGet", (v, v)),
        lambda b, v: b.data("PropGet", (v,), name="x", member="static"),
        lambda b, v: b.data("PropGet", (v,), name="x", member="const"),
        lambda b, v: b.data("PropGet", (v, v), member="const"),
        lambda b, v: b.data("PropSet", (v, v), name="x"),
        lambda b, v: b.data("PropSet", (v, v, v), op="add"),
        lambda b, v: b.data("PropSet", (v, v), name="x", member="static", op="and"),
        lambda b, v: b.data("PropSet", (v, v), name="x", member="const"),
        lambda b, v: b.data("MethodCall", (v, v), name="foo"),
        lambda b, v: b.data("Call", (v, v), dynamic=True),
        lambda b, v: b.data("New", (v, v), dynamic=True),
        lambda b, v: b.call("sort", (v,)),
        lambda b, v: b.data("Isset", (v, v)),
        lambda b, v: b.data("Empty", (v,)),
        lambda b, v: b.data("ErrorSuppress", (v,)),
        lambda b, v: b.data("VarVar", (v,)),
        lambda b, v: b.data("VarVar", (v, v)),
        lambda b, v: b.data("StrInterp", (v, v), parts=[None, None]),
        lambda b, v: b.data("Ternary", (v, v, v)),
        lambda b, v: b.data("ArrayLit", (v, b.data("ArrayLit", (v,)))),
    ]
    tests = [lambda b, token=token: b.special(token) for token in SPECIALS]
    tests += [lambda b, value=value: b.literal(value)
              for value in ("this", "abc", "12abc", 5, -1, 2.5, 2 ** 70)]
    programs = [loop_with(kind, test, shape) for kind in ("While", "For") for test in tests for shape in shapes]
    lint_all("inline", programs)


def test_inlined_special_pairs_never_fail_at_compile_time():
    values = [lambda b, token=token: b.special(token) for token in SPECIALS]
    values += [lambda b, value=value: b.literal(value) for value in ("abc", -1, 100)]
    programs = [loop_with("While", left, lambda b, v, op=op, right=right: b.data(
        "BinaryOp", (v, right(b)), op=op)) for op in BINARY for left in values for right in values]
    lint_all("pairs", programs)


def lint_all(name, programs, width=60):
    bodies = [program_text(p) for p in programs]
    prelude = lift_program(Program("php"))
    batches = [bodies[i:i + width] for i in range(0, len(bodies), width)]

    def check(entry):
        number, batch = entry
        path = write(f"{name}_{number}", prelude + "\n".join(batch))
        good, report = lint(path)
        return None if good else f"{path}: {report}"

    with ThreadPoolExecutor(4) as pool:
        problems = [p for p in pool.map(check, enumerate(batches)) if p]
    assert not problems, "\n".join(problems)


def test_constant_defaults_are_constant_expressions():
    b = Builder("php")
    head = b.control("Func", name="defaults")
    with b.body(head):
        for token in SPECIALS:
            b.param(head, token.lower(), b.special(token))
        for op in BINARY:
            b.param(head, f"b_{op}", b.data("BinaryOp", (b.special("HUGE_STR"), b.literal(3)), op=op))
        for op in UNARY:
            b.param(head, f"u_{op}", b.data("UnaryOp", (b.literal(3),), op=op))
        b.param(head, "map", b.data("MapLit", (b.special("EMPTY_ARRAY"), b.literal(1))))
        for name in ("PHP_EOL", "self::X", "static::X", "Foo::BAR", "self", "class", "Foo\\list", "null"):
            b.param(head, "constant", b.data("VarRef", scope="constant", name=name))
    accepted("defaults", lift_program(b.finish()))


def test_foreign_defaults_are_constant_expressions():
    b = Builder("ruby")
    head = b.control("Func", name="defaults")
    with b.body(head):
        for name in HOSTILE_NAMES + ("Float::MAX", "Foo::Bar::BAZ"):
            b.param(head, "p", b.data("VarRef", scope="constant", name=name))
        b.param(head, "r", b.data("RegexLit", pattern="a'b\\", flags="i"))
    accepted("foreign_defaults", lift_program(b.finish()))


@pytest.mark.parametrize("origin", LANGUAGES)
def test_hostile_names_everywhere(origin):
    b = Builder(origin)
    value = b.bind("value", b.literal(1))
    for name in HOSTILE_NAMES:
        func = b.control("Func", name=name)
        with b.body(func):
            b.param(func, name, by_ref=True)
        klass = b.control("Class", name=name, parent=name, props=[
            {"name": n, "member": m, "visibility": "private", "default": None}
            for n in (name, "x") for m in ("instance", "static", "const")])
        with b.body(klass):
            for role in ("method", "getter", "setter", "constructor"):
                for static in (False, True):
                    method = b.control("Method", structural=(klass,), name=name, role=role, static=static)
                    with b.body(method):
                        b.param(method, "a")
                        b.emit(b.data("StaticCall", (), cls="__super", name=name))
                        b.emit(b.data("VarRef", scope="constant", name=f"parent::{name}"))
        for call in (b.data("Call", (value,), name=name),
                     b.data("Call", (value,), (func,), name=name),
                     b.data("Call", (value, value), name=name, arg_names=[name, name]),
                     b.data("MethodCall", (value, value), name=name, safe=True),
                     b.data("StaticCall", (value,), cls=name, name=name),
                     b.data("StaticCall", (value,), (klass,), cls=name, name=name),
                     b.data("New", (value,), cls=name), b.data("New", (value,), (klass,), cls=name)):
            b.emit(call)
        for member in ("instance", "static", "const"):
            b.emit(b.data("PropGet", (klass,), name=name, member=member))
            b.emit(b.data("PropGet", (value,), name=name, member=member))
            b.emit(b.data("PropSet", (klass, value), name=name, member=member))
            b.emit(b.data("PropSet", (value, value), name=name, member=member, op="add"))
        for scope in ("global", "constant", "self", "local"):
            b.emit(b.data("VarRef", scope=scope, name=name))
        b.emit(b.data("Unset", (value,), name=name))
        attempt = b.control("Try")
        with b.body(attempt):
            pass
        with b.body(b.control("Catch", structural=(attempt,), types=[name, "Other", name])):
            pass
    program = b.finish()
    assert validate(program) == []
    accepted(f"names_{origin}", lift_program(program))


def test_mangling_is_distinct_and_leaves_legal_names_alone():
    emitter = Emitter()
    assert emitter.member_name("snake_case9") == "snake_case9"
    assert emitter.member_name("__constructor") == "__construct"
    mangled = [emitter.member_name(n) for n in ("a", "a?", "a!", "a=", "a-", "a+", "$a", "")]
    assert len(set(mangled)) == len(mangled)


def test_builtin_definitions_are_renamed():
    b = Builder("php")
    for name in ("strlen", "str_contains", "plain"):
        head = b.control("Func", name=name)
        b.declare_func(name, head)
        with b.body(head):
            b.jump("Return", (b.literal(name),))
        show(b, b.call(name, ()))
    text = lift_program(b.finish())
    assert "function plain()" in text and "function strlen()" not in text
    code, shown = execute(accepted("builtins", text))
    assert (code, shown.split()) == (0, ["strlen", "str_contains", "plain"])


def test_builtin_classes_can_all_be_parents():
    b = Builder("php")
    for position, name in enumerate(sorted(BUILTIN_CLASSES)):
        klass = b.control("Class", name=f"Child{position}", parent=name)
        with b.body(klass):
            pass
    accepted("parents", lift_program(b.finish()))


def test_closures_capture_by_reference():
    b = Builder("js")
    b.bind("total", b.literal(1))
    head = b.control("Closure", arrow=True)
    with b.body(head):
        b.param(head, "n")
        b.bind("total", b.data("Assign", (b.lookup("n"), b.lookup("total")), op="add"))
        show(b, b.lookup("total"))
    b.bind("f", head)
    for _ in range(2):
        b.emit(b.data("Call", (b.lookup("f"), b.literal(5)), dynamic=True))
    show(b, b.lookup("total"))
    program = b.finish()
    assert "use (&$v1)" in program_text(program)
    assert output("capture", program).split() == ["6", "11", "11"]


def counting_loop(kind, statements):
    b = Builder("php")
    b.bind("i", b.literal(0))
    loop = b.control(kind)
    with b.body(loop):
        with b.body(loop, role="cond"):
            if statements:
                b.bind("limit", b.literal(4))
                with b.body(b.control("If", (b.lookup("limit"),))):
                    b.bind("limit", b.literal(3))
                right = b.lookup("limit")
            else:
                right = b.literal(3)
            b.set_operands(loop, (b.data("BinaryOp", (b.lookup("i"), right), op="lt"),))
        if kind == "For":
            with b.body(loop, role="step"):
                if statements:
                    with b.body(b.control("If", (b.literal(True),))):
                        b.emit(b.data("UpdateOp", (b.lookup("i"),), op="post_inc"))
                else:
                    b.emit(b.data("UpdateOp", (b.lookup("i"),), op="post_inc"))
        else:
            b.emit(b.data("UpdateOp", (b.lookup("i"),), op="post_inc"))
        b.emit(b.data("Print", (b.lookup("i"),)))
        with b.body(b.control("If", (b.data("BinaryOp", (b.lookup("i"), b.literal(1)), op="eq"),))):
            b.jump("Continue")
        b.emit(b.data("Print", (b.literal(","),)))
    return b.finish()


@pytest.mark.parametrize("kind,expected", [("While", "12,3,"), ("DoWhile", "12,3,"), ("For", "0,12,")])
@pytest.mark.parametrize("statements", [False, True])
def test_loop_conditions_and_steps(kind, expected, statements):
    program = counting_loop(kind, statements)
    assert ("while (true)" in program_text(program)) == statements
    assert output(f"loop_{kind}_{statements}", program) == expected


def test_for_without_condition():
    b = Builder("php")
    loop = b.control("For")
    with b.body(loop):
        b.emit(b.data("Print", (b.literal("once"),)))
        b.jump("Break")
    program = b.finish()
    assert "for (; ; ) {" in program_text(program)
    assert output("endless", program) == "once"


def test_if_chain():
    b = Builder("php")
    for value in (1, 2, 3):
        b.bind("x", b.literal(value))
        first = b.control("If", (b.data("BinaryOp", (b.lookup("x"), b.literal(1)), op="eq"),))
        with b.body(first):
            b.emit(b.data("Print", (b.literal("one "),)))
        second = b.control("ElseIf", (b.data("BinaryOp", (b.lookup("x"), b.literal(2)), op="eq"),), (first,))
        with b.body(second):
            b.emit(b.data("Print", (b.literal("two "),)))
        with b.body(b.control("Else", structural=(first,))):
            b.emit(b.data("Print", (b.literal("more "),)))
    program = b.finish()
    assert "elseif (" in program_text(program)
    assert output("chain", program) == "one two more "


def test_try_chain_with_foreign_values_and_types():
    b = Builder("js")
    attempt = b.control("Try")
    with b.body(attempt):
        b.jump("Throw", (b.literal(41),))
    for types in (["NoSuchClass", "self"], []):
        head = b.control("Catch", structural=(attempt,), types=types)
        with b.body(head):
            caught = b.param(head, "e", role="exception")
            show(b, b.data("BinaryOp", (caught, b.literal(1)), op="add"))
    with b.body(b.control("Finally", structural=(attempt,))):
        b.emit(b.data("Print", (b.literal("done"),)))
    program = b.finish()
    assert "catch (\\Throwable $v" in program_text(program)
    assert output("try", program) == "42\ndone"


def test_switch_falls_through():
    b = Builder("php")
    switch = b.control("Switch", (b.literal(1),))
    with b.body(switch):
        for value, stop in ((1, False), (2, True), (3, False)):
            with b.body(b.control("Case", (b.literal(value),), (switch,))):
                b.emit(b.data("Print", (b.literal(value),)))
                if stop:
                    b.jump("Break")
        with b.body(b.control("Default", structural=(switch,))):
            b.emit(b.data("Print", (b.literal("d"),)))
    assert output("switch", b.finish()) == "12"


def nested_jump(kind, level, place):
    b = Builder("php")
    b.bind("i", b.literal(0))
    outer = b.control("While", (b.literal(True),))
    with b.body(outer):
        b.emit(b.data("UpdateOp", (b.lookup("i"),), op="post_inc"))
        b.emit(b.data("Print", (b.lookup("i"),)))
        with b.body(b.control("If", (b.data("BinaryOp", (b.lookup("i"), b.literal(2)), op="ge"),))):
            b.jump("Break")
        if place == "finally":
            attempt = b.control("Try")
            with b.body(attempt):
                pass
            with b.body(b.control("Finally", structural=(attempt,))):
                inner = b.control("While", (b.literal(True),))
                with b.body(inner):
                    b.jump(kind, level=level)
        else:
            switch = b.control("Switch", (b.literal(1),))
            with b.body(switch):
                with b.body(b.control("Case", (b.literal(1),), (switch,))):
                    b.jump(kind, level=level)
        b.emit(b.data("Print", (b.literal("x"),)))
    return b.finish()


@pytest.mark.parametrize("kind,level,place,expected", [
    ("Break", 1, "switch", "1x2"), ("Break", 2, "switch", "1"), ("Break", 9, "switch", "1"),
    ("Continue", 1, "switch", "12"), ("Continue", 2, "switch", "12"), ("Break", 1, "finally", "1x2"),
    ("Break", 2, "finally", "1"), ("Continue", 2, "finally", "12"),
])
def test_nested_jump_levels(kind, level, place, expected):
    assert output("levels", nested_jump(kind, level, place)) == expected


def test_jump_through_nested_finally_blocks():
    b = Builder("php")
    loop = b.control("While", (b.literal(True),))
    with b.body(loop):
        first = b.control("Try")
        with b.body(first):
            pass
        with b.body(b.control("Finally", structural=(first,))):
            second = b.control("Try")
            with b.body(second):
                pass
            with b.body(b.control("Finally", structural=(second,))):
                b.jump("Break")
    show(b, b.literal("out"))
    assert output("finally", b.finish()) == "out\n"


def test_arguments_and_parameters():
    b = Builder("ruby")
    head = b.control("Func", name="f")
    with b.body(head):
        a = b.param(head, "a")
        rest = b.param(head, "rest", role="rest")
        last = b.param(head, "last")
        key = b.param(head, "key", b.literal(7), role="keyword")
        extra = b.param(head, "extra", role="keyword_rest")
        block = b.param(head, "blk", role="block")
        for value in (a, last, key):
            show(b, value)
        for value in (rest, extra):
            show(b, b.call("count", (value,)))
        show(b, b.data("Call", (block,), dynamic=True))
    closure = b.control("Closure")
    with b.body(closure):
        b.jump("Return", (b.literal("called"),))
    items = b.data("ArrayLit", tuple(b.literal(n) for n in (2, 3)))
    args = (b.literal(1), b.data("Spread", (items,)), b.literal(4), b.literal(5), b.literal(6), closure)
    b.emit(b.data("Call", args, (head,), name="f", arg_names=[None, None, None, "key", "other", None]))
    assert output("arguments", b.finish()).split() == ["1", "4", "5", "2", "1", "called"]


def test_spread_as_dynamic_callee_prints_its_operand():
    b = Builder("js")
    for kind in ("Call", "New"):
        callee = b.data("Spread", (b.bind("f", b.literal("strlen")),))
        b.emit(b.data(kind, (callee, b.literal("x")), dynamic=True))
    accepted("spread_callee", lift_program(b.finish()))


def test_overriding_methods_with_other_signatures():
    b = Builder("js")
    parent = None
    for name, count in (("A", 2), ("B", 0), ("C", 1)):
        klass = b.control("Class", (), () if parent is None else (parent,), name=name,
                          parent=None if parent is None else "P", final=True,
                          props=[{"name": "x", "member": "static" if name == "B" else "instance",
                                  "visibility": "private", "default": None}])
        with b.body(klass):
            for method_name in ("run", "run", "toString", "__toString", "__get"):
                method = b.control("Method", structural=(klass,), name=method_name, abstract=name == "A",
                                   static=name == "C", visibility="private")
                with b.body(method):
                    for position in range(count):
                        b.param(method, f"p{position}", by_ref=True)
        parent = klass
    show(b, b.data("PropGet", (b.new("C", ()),), name="y"))
    b.emit(b.data("New", (), (parent,), cls="C"))
    accepted("overrides", lift_program(b.finish()))


def test_exception_subclasses():
    b = Builder("js")
    klass = b.control("Class", name="Mine", parent="Error", props=[
        {"name": n, "member": m, "visibility": "private", "default": None}
        for n in ("message", "code", "file", "line") for m in ("instance", "static")])
    b.declare_class("Mine", klass)
    with b.body(klass):
        method = b.control("Method", structural=(klass,), role="constructor", name="__constructor")
        with b.body(method):
            text = b.param(method, "text")
            b.emit(b.data("StaticCall", (text,), cls="__super", name="__constructor"))
        with b.body(b.control("Method", structural=(klass,), name="getMessage")):
            pass
    attempt = b.control("Try")
    with b.body(attempt):
        b.jump("Throw", (b.new("Mine", (b.literal("boom"),)),))
    head = b.control("Catch", structural=(attempt,), types=["Mine"])
    with b.body(head):
        show(b, b.data("PropGet", (b.param(head, "e", role="exception"),), name="message"))
    assert output("exception", b.finish()) == "boom\n"


def test_intrinsics_never_stop_the_program():
    b = Builder("php")
    cyclic = b.bind("a", b.data("MapLit"))
    b.emit(b.data("PropSet", (b.bind("o", b.new("stdClass", ())), b.lookup("o")), name="self"))
    values = [cyclic, b.lookup("o"), b.special("NAN"), b.literal("x"),
              b.special("NULL"), b.special("EMPTY_ARRAY")]
    for value in values:
        b.emit(b.call("__assert", (value,)))
        for other in values:
            for name in ("__assert", "__instanceof"):
                b.emit(b.call(name, (value, other)))
        b.emit(b.call("__clone", (value,)))
    show(b, b.literal("survived"))
    assert output("intrinsics", b.finish()).endswith("survived\n")


@pytest.mark.parametrize("text,is_expr,native", [
    ("$x + 1", True, True), ("$x = 5;", False, True), ("$x = 5 // trailing", False, True),
    ("$x = <<<EOT\n  a\n  EOT;", False, True), ("break;", False, False), ("return;", False, True),
    ("enum Suit { case A; }", False, False), ("trait T { public $x; }", False, False),
    ("function g() { return self::X; }", False, False), ("yield 1;", False, None),
    ("self::$x", True, None), ("?>html<?php", False, False), ("if ($x) {", False, False),
    ("'unterminated", True, False), ("new class { function f() { return 1; } }", True, True),
    ("const Z = 1;", False, False), ("$this = 1;", False, False), ("static $x = 1;", False, True),
    ("list($x) = [3]", True, True), ("fn($q) => $q", True, True), ("function () { yield 1; return self::$x; }", True, True), ("", True, None), (";", False, None),
])
def test_opaque_text_is_isolated(text, is_expr, native):
    b = Builder("php")
    x = b.bind("x", b.literal(1))
    for _ in range(1 if "static" in text else 2):
        with b.body(b.control("If", (b.literal(False),))):
            opaque = b.opaque(text, {"x": x}, is_expr=is_expr) if False else b.data(
                "Opaque", (x, x), lang="php", text=text, names=["x", "$this"], is_expr=is_expr)
            b.emit(opaque)
            show(b, opaque)
    lifted = program_text(b.finish())
    if native is not None:
        assert ("eval(" in lifted) != native
    accepted("opaque", lift_program(b.finish()))


def test_skeleton_blanks_strings_and_comments():
    assert skeleton("f('break', \"}\") // yield\n;") == "f('', '')  \n;"
    assert skeleton("f(") is None
    assert skeleton("$a['x") is None


def test_command_line_matches_the_library():
    path = FIXTURES[0]
    done = subprocess.run(["python3", "-m", "lifting.php", str(path)], capture_output=True, cwd=ROOT)
    assert done.returncode == 0
    assert done.stdout.decode("utf-8") == lift_program(Program.load(path))


def test_append_expressions_in_read_position_are_dropped():
    b = Builder("php")
    klass = b.control("Class", name="Store")
    with b.body(klass):
        method = b.control("Method", structural=(klass,), name="offsetGet")
        with b.body(method):
            b.emit(b.data("Opaque", (), lang="php", text="return $this->data[];", names=[]))
            show(b, b.data("Opaque", (), lang="php", text="$this->data[]", names=[], is_expr=True))
            b.emit(b.data("Opaque", (), lang="php", text="$q[] = 1; return [];", names=[]))
    program = b.finish()
    assert "data[]" not in program_text(program)
    assert "$q[] = 1; return [];" in program_text(program)
    accepted("append_read", lift_program(program))


def class_with_methods(b, name, parent, methods, **attrs):
    klass = b.control("Class", name=name, parent=parent, **attrs)
    with b.body(klass):
        for method_name, static, count, value in methods:
            method = b.control("Method", structural=(klass,), name=method_name, static=static)
            with b.body(method):
                for position in range(count):
                    b.param(method, f"p{position}")
                b.jump("Return", () if value is None else (b.literal(value),))
    return klass


def test_builtin_parents_with_rigid_methods():
    b = Builder("php")
    class_with_methods(b, "Period", "DatePeriod", [("getIterator", False, 0, 1), ("__unserialize", False, 1, 5)])
    class_with_methods(b, "Moment", "DateTime", [("__serialize", False, 0, 1), ("createFromFormat", False, 2, 1)])
    class_with_methods(b, "Failure", "Exception", [("getMessage", False, 0, "x")])
    class_with_methods(b, "Archive", "Phar", [("running", True, 0, 1)])
    text = program_text(b.finish())
    assert "function getIterator(...$__rest): Iterator {" in text
    assert "function __serialize(): array {" in text
    assert "function __unserialize($v" in text and "): void {" in text and "return;" in text
    assert "function getMessage_" in text and "function createFromFormat_" in text
    accepted("rigid", lift_program(b.finish()))


@pytest.mark.parametrize("origin", LANGUAGES)
def test_every_rigid_method_can_be_overridden(origin):
    b = Builder(origin)
    for position, (parent, rules) in enumerate(sorted(RIGID_METHODS.items())):
        for static in (False, True):
            klass = b.control("Class", name=f"R{position}{static}", parent=parent)
            with b.body(klass):
                for name in rules:
                    for generator in (False, True):
                        method = b.control("Method", structural=(klass,), name=name, static=static,
                                           generator=generator)
                        with b.body(method):
                            b.jump("Return", (b.literal(1),))
    accepted(f"rigid_{origin}", lift_program(b.finish()))


def test_interfaces_are_printed_only_when_complete():
    b = Builder("php")
    complete = [("offsetGet", False, 1, 7), ("offsetSet", False, 2, None), ("offsetExists", False, 1, True),
                ("offsetUnset", False, 1, None)]
    names = ["\\ArrayAccess", "Countable", "Iterator", "Traversable", "Missing"]
    klass = class_with_methods(b, "Whole", None, complete + [("count", False, 0, 3)], interfaces=names)
    class_with_methods(b, "Part", None, complete[1:] + [("count", False, 1, 3)], interfaces=names)
    whole = b.data("New", (), (klass,), cls="Whole")
    show(b, b.data("Index", (whole, b.literal("k"))))
    show(b, b.call("count", (whole,)))
    program = b.finish()
    text = program_text(program)
    assert "class Whole implements ArrayAccess, Countable {" in text
    assert "class Part {" in text
    code, shown = execute(accepted("interfaces", lift_program(program)))
    assert code == 0 and shown.endswith("7\n3\n")


def test_self_outside_a_method_is_null():
    b = Builder("php")
    head = b.control("Closure")
    with b.body(head):
        b.jump("Return", (b.data("VarRef", scope="self", name="this"),))
    dump(b, b.data("VarRef", scope="self", name="this"))
    dump(b, b.data("VarRef", scope="local", name="this"))
    dump(b, b.data("Call", (head,), dynamic=True))
    assert output("self", b.finish()).split() == ["NULL"] * 3


@pytest.mark.parametrize("origin", LANGUAGES)
def test_new_on_values_that_are_not_classes(origin):
    b = Builder(origin)
    for value in (None, 5, "no such class", 1.5, True):
        dump(b, b.data("New", (b.literal(value), b.literal(1)), dynamic=True))
    dump(b, b.data("New", (b.literal("ArrayObject"), b.data("ArrayLit")), dynamic=True))
    found = output("new", b.finish())
    assert found.count("object(stdClass)") == 5
    assert found.count("object(ArrayObject)") == 1


def test_foreign_arithmetic_on_strings():
    b = Builder("ruby")
    b.bind("s", b.literal("ab"))
    show(b, b.data("BinaryOp", (b.lookup("s"), b.literal(3)), op="mul"))
    b.bind("s", b.data("Assign", (b.literal(2), b.lookup("s")), op="mul"))
    show(b, b.lookup("s"))
    show(b, b.data("UnaryOp", (b.literal("up"),), op="pos"))
    show(b, b.data("BinaryOp", (b.literal(4), b.literal(3)), op="mul"))
    listed = b.data("BinaryOp", (b.data("ArrayLit", (b.literal(0),)), b.literal(5)), op="mul")
    show(b, b.call("count", (listed,)))
    show(b, b.call("strlen", (b.data("BinaryOp", (b.literal("abc"), b.special("INT_MAX")), op="mul"),)))
    assert output("repeat", b.finish()).split() == ["ababab", "abab", "up", "12", "5", "1048578"]
    b = Builder("js")
    show(b, b.data("BinaryOp", (b.literal("6"), b.literal("7")), op="mul"))
    show(b, b.data("BinaryOp", (b.literal("x"), b.literal(2)), op="sub"))
    show(b, b.data("UnaryOp", (b.literal("8"),), op="pos"))
    assert output("numeric", b.finish()).split() == ["42", "NAN", "8"]


def test_foreign_method_calls_survive_unknown_methods():
    b = Builder("js")
    klass = class_with_methods(b, "Known", None, [("hit", False, 1, "hit")])
    known = b.bind("known", b.data("New", (), (klass,), cls="Known"))
    closure = b.control("Closure")
    with b.body(closure):
        given = b.param(closure, "given")
        b.jump("Return", (given,))
    table = b.bind("table", b.data("MapLit", (b.literal("run"), closure)))
    unknown = b.bind("unknown", b.call("json_decode", (b.literal("5"),)))
    maybe = b.bind("maybe", b.data("Ternary", (b.literal(True), known, unknown)))
    calls = [(known, "hit"), (maybe, "hit"), (table, "run"), (known, "miss"), (klass, "miss"),
             (b.literal("text"), "miss"), (b.literal(None), "miss"), (unknown, "miss"), (closure, "should")]
    for receiver, name in calls:
        dump(b, b.data("MethodCall", (receiver, b.literal(9)), name=name))
    program = b.finish()
    assert program_text(program).count("->hit(") == 1
    found = output("send", program).split("\n")
    assert found == ['string(3) "hit"'] * 2 + ["int(9)"] + ["NULL"] * 6 + [""]


def test_native_method_calls_stay_native():
    b = Builder("php")
    b.emit(b.data("MethodCall", (b.literal("text"),), name="miss"))
    text = program_text(b.finish())
    assert "->miss()" in text and "__send(" not in text


def rewrite_slots(rng, program, count):
    values = [n.nid for n in program.value_nodes()]
    for _ in range(count):
        slot, nid = rng.randrange(len(program.slots)), rng.choice(values)
        if not program.would_cycle(slot, nid):
            program.slots[slot] = nid


def attach_controls(rng, program, count):
    for _ in range(count):
        places = list(program.sequences(library=True))
        movable = [p.seq for p in places if p.seq.role == "body"]
        parents = [p.seq for p in program.sequences()]
        if not movable:
            return
        seq, parent = rng.choice(movable), rng.choice(parents)
        if any(p.seq is parent for p in seq.walk()):
            continue
        program.attach(seq, parent, rng.randint(0, len(parent.items)))


def mutate_attrs(rng, program, count):
    nodes = [program.nodes[n] for n in sorted(program.nodes)]
    for node in rng.sample(nodes, min(count, len(nodes))):
        op = node.attrs.get("op")
        if op is not None:
            node.attrs["op"] = rng.choice(same_arity(op, compound=node.KIND in (
                "Assign", "IndexStore", "PropSet")))
        elif node.KIND == "Literal":
            node.attrs.update(type="special", value=rng.choice(SPECIALS))
        elif node.KIND in ("Break", "Continue"):
            node.attrs["level"] = rng.randint(1, 4)
        for flag in ("generator", "static", "abstract", "final", "by_ref", "safe"):
            if flag in node.attrs and rng.random() < 0.5:
                node.attrs[flag] = not node.attrs[flag]
        if isinstance(node.attrs.get("name"), str) and node.KIND not in ("MagicConst", "Superglobal") \
                and rng.random() < 0.3:
            node.attrs["name"] = rng.choice(HOSTILE_NAMES)


def random_program(rng, sources):
    program = rng.choice(sources).clone()
    for _ in range(rng.randint(1, 4)):
        program.absorb(rng.choice(sources))
        attach_controls(rng, program, rng.randint(1, 8))
        rewrite_slots(rng, program, rng.randint(1, 15))
    mutate_attrs(rng, program, rng.randint(0, 12))
    program.prune()
    return program


def stress(count, seed):
    rng = random.Random(seed)
    sources = [Program.load(p) for p in FIXTURES]
    programs = [random_program(rng, sources) for _ in range(count)]

    def check(entry):
        number, program = entry
        path = write(f"stress_{seed}_{number}", lift_program(program))
        good, report = lint(path)
        if good:
            path.unlink()
            return None
        path.with_suffix(".json").write_text(program.dumps(), encoding="ascii")
        return path, report

    for program in programs:
        assert validate(program) == []
    with ThreadPoolExecutor(4) as pool:
        failures = [f for f in pool.map(check, enumerate(programs)) if f]
    return programs, failures


def test_random_programs_always_lint():
    programs, failures = stress(STRESS_COUNT, STRESS_SEED)
    print(f"stress pass rate: {len(programs) - len(failures)} of {len(programs)}")
    kinds = Counter(n.KIND for p in programs for n in p.nodes.values())
    assert len(kinds) > 55
    assert not failures, "\n".join(f"{p}: {report}" for p, report in failures)

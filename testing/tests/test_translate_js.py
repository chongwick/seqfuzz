import os
import subprocess
import sys

import pytest

from lifting.base import lift
from nodes.program import Program
from nodes.validate import validate
from testing.tests.debug_emitter import DebugEmitter
from translation import js
from translation.errors import TranslationError

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SOURCES = os.path.join(ROOT, "testing", "fixtures", "src", "js")

EXPECTED = {
    "arrays_objects": "ArrayLit MapLit Spread Index IndexStore PropSet PropGet Unset MethodCall",
    "async_code": "Await Func Closure MethodCall Call",
    "block_shadowing": "For Func Return Print Assign",
    "builtins": "New VarRef PropGet MethodCall Call Convert Closure",
    "class_basic": "Class Method New MethodCall StaticCall PropGet PropSet",
    "class_unusual": "Class Method New MethodCall StaticCall PropSet IndexStore GenYield",
    "class_inherit": "Class Method StaticCall New Spread Call",
    "closure_capture": "Closure Assign Call Return If Param",
    "destructuring": "Destructure ForEach Try Catch Index PropSet IndexStore",
    "dynamic_calls": "Call MethodCall Spread Closure Index",
    "effects_order": "If Else UpdateOp Assign IndexStore PropSet",
    "for_each": "ForEach Param Continue PropSet",
    "generators": "GenYield Func Closure ForEach Spread",
    "harness": "Call Try Catch UnaryOp BinaryOp Print",
    "hoisting": "Func Call TypeOf Closure",
    "if_chain": "If ElseIf Else Return Func Call",
    "labels": "For LabeledJump DoWhile",
    "literals": "Literal RegexLit StrInterp",
    "loop_reassign": "For If Assign UpdateOp BinaryOp Print",
    "native_hints": "NativeHint Func Call",
    "nested_functions": "Func Closure For MapLit",
    "operators": "BinaryOp UnaryOp UpdateOp Assign Ternary TypeOf Call MethodCall",
    "optional_chain": "PropGet MethodCall If Else Closure",
    "param_defaults": "Param Func Call If",
    "shell_globals": "NativeHint New Class Call For While MethodCall Literal",
    "swallowed_names": "Func For Call",
    "switches": "Switch Case Default Break Continue",
    "try_catch": "Try Catch Finally Throw New Return",
    "while_loops": "While DoWhile For Break Continue RegexLit",
}
WITH_OPAQUE = {
    "opaque_bits": ["TaggedTemplateExpression", "WithStatement"],
    "unicode_opaque": ["TaggedTemplateExpression"],
}


def source_path(name):
    return os.path.join(SOURCES, f"{name}.js")


def lifted(program, language="js"):
    options = {"isolated_kinds": frozenset()} if language == "js" else {}
    return lift(program, language, DebugEmitter(language, **options))


def of_kind(program, kind, **attrs):
    return [n for _, n in sorted(program.nodes.items())
            if n.KIND == kind and all(n.attrs[k] == v for k, v in attrs.items())]


def feed(program, node, index):
    return program.nodes[program.slots[node.operands[index]]]


def translated(tmp_path, text):
    path = tmp_path / "source.js"
    path.write_text(text, encoding="utf-8")
    return js.translate(str(path))


def flat(text):
    return [line.strip() for line in text.splitlines()]


def test_every_fixture_is_listed():
    names = {n[:-3] for n in os.listdir(SOURCES) if n.endswith(".js")}
    assert names == set(EXPECTED) | set(WITH_OPAQUE)
    assert len(names) >= 25


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_fixture_becomes_real_nodes(name):
    program, stats = js.translate_with_stats(source_path(name))
    assert validate(program) == []
    kinds = {n.KIND for n in program.nodes.values()}
    assert set(EXPECTED[name].split()) <= kinds
    assert not stats.failures
    assert not stats.opaque
    assert "Opaque" not in kinds
    assert program.origin == "js"
    for language in ("js", "php", "ruby"):
        assert lifted(program, language).startswith("program")
    assert Program.loads(program.dumps()) == program


@pytest.mark.parametrize("name", sorted(WITH_OPAQUE))
def test_fixture_with_opaque(name):
    program, stats = js.translate_with_stats(source_path(name))
    assert validate(program) == []
    assert sorted(stats.opaque) == WITH_OPAQUE[name]
    assert not stats.failures
    assert lifted(program).startswith("program")


def test_translation_is_deterministic():
    path = source_path("class_inherit")
    assert js.translate(path).dumps() == js.translate(path).dumps()


def test_loop_reassignment_keeps_one_var():
    program = js.translate(source_path("loop_reassign"))
    printed = feed(program, of_kind(program, "Print")[0], 0)
    group = [n for n in program.nodes.values() if n.var == printed.var]
    assert sorted(n.KIND for n in group) == ["Assign", "BinaryOp", "Literal"]
    counter = feed(program, of_kind(program, "UpdateOp")[0], 0)
    assert counter.var != printed.var
    name = f"v{printed.var}"
    lines = flat(lifted(program))
    assert lines.count(f"let {name} = 0") == 1
    assert f"{name} = ({name} add v{counter.var})" in lines
    assert not any(line.startswith("let") and line.startswith(f"let {name} =")
                   for line in lines[lines.index(f"let {name} = 0") + 1:])


def test_closure_mutates_outer_variable():
    program = js.translate(source_path("closure_capture"))
    change = of_kind(program, "Assign", op="add")[0]
    outer = feed(program, change, 1)
    assert outer.KIND == "Literal" and outer.var == change.var
    copied = feed(program, of_kind(program, "Print")[0], 0)
    assert copied.KIND == "Assign"
    assert feed(program, copied, 0).var == change.var
    owner = program.locate(change.nid)[0].head
    assert program.nodes[owner].KIND == "Closure"
    assert f"uses [v{change.var}]" in lifted(program)


def test_block_shadowing_uses_distinct_vars():
    program = js.translate(source_path("block_shadowing"))
    inner, loop, outer = of_kind(program, "Print")
    names = [feed(program, node, 0).var for node in (inner, loop, outer)]
    assert len(set(names)) == 3
    assert feed(program, outer, 0).attrs["value"] == 1


def test_function_locals_do_not_touch_globals():
    program = js.translate(source_path("swallowed_names"))
    first, second = of_kind(program, "Func")
    printed = of_kind(program, "Print")[0]
    outer = feed(program, feed(program, printed, 1), 0).var

    def assigned(func):
        seq = program.seq_of(func.nid)
        return {program.nodes[i].var for place in seq.walk() for i in place.seq.items
                if isinstance(i, int)}

    assert outer not in assigned(first)
    assert outer in assigned(second)


def test_class_constructor_and_method_call():
    program = js.translate(source_path("class_basic"))
    head = of_kind(program, "Class", name="Counter")[0]
    roles = {(m.attrs["name"], m.attrs["role"], m.attrs["static"])
             for m in of_kind(program, "Method")}
    assert roles == {("__constructor", "constructor", False), ("bump", "method", False),
                     ("twice", "getter", False), ("twice", "setter", False),
                     ("of", "method", True)}
    assert all(m.structural == [head.nid] for m in of_kind(program, "Method"))
    assert [(p["name"], p["member"], p["default"]) for p in head.attrs["props"]] == [
        ("step", "instance", 0), ("made", "static", 1), ("start", "instance", None)]
    assert all(n.structural == [head.nid] for n in of_kind(program, "New"))
    outer, inner = sorted(of_kind(program, "MethodCall", name="bump"), reverse=True,
                          key=lambda n: feed(program, n, 0).KIND == "MethodCall")
    assert feed(program, outer, 0) is inner
    assert of_kind(program, "StaticCall")[0].structural == [head.nid]


def test_inherited_class_calls_super():
    program = js.translate(source_path("class_inherit"))
    base = of_kind(program, "Class", name="A")[0]
    assert of_kind(program, "Class", name="B")[0].structural == [base.nid]
    assert of_kind(program, "Class", name="D")[0].structural == [base.nid]
    assert of_kind(program, "Class", name="MyArray")[0].attrs["parent"] == "Array"
    names = [n.attrs["name"] for n in of_kind(program, "StaticCall", cls="__super")]
    assert sorted(names) == ["__constructor", "__constructor", "hi"]


def test_native_hints():
    program = js.translate(source_path("native_hints"))
    func = of_kind(program, "Func")[0]
    hints = of_kind(program, "NativeHint")
    assert [h.attrs["name"] for h in hints] == [
        "PrepareFunctionForOptimization", "OptimizeFunctionOnNextCall", "DeoptimizeFunction"]
    assert all(feed(program, h, 0) is func for h in hints)


def test_harness_argument_order():
    program = js.translate(source_path("harness"))
    checks = of_kind(program, "Call", name="__assert")
    assert len(checks) == 9
    assert feed(program, checks[0], 0).KIND == "Call"
    assert feed(program, checks[0], 1).KIND == "ArrayLit"
    for check, expected in zip(checks[1:4], (2, 3, 4)):
        assert feed(program, check, 0).KIND == "Call"
        assert feed(program, check, 1).attrs["value"] == expected
    assert feed(program, checks[5], 0).attrs["op"] == "not"
    assert len(of_kind(program, "Try")) == len(of_kind(program, "Catch")) == 4
    assert not of_kind(program, "Call", name="assertOptimized")


def test_local_assert_helper_stays_a_call(tmp_path):
    program = translated(tmp_path, "function assert(b) { if (!b) throw 1; }\nassert(1 === 1);")
    assert not of_kind(program, "Call", name="__assert")
    assert of_kind(program, "Call", name="assert")[0].structural


def test_operand_order_survives_later_writes(tmp_path):
    program = translated(tmp_path, "var x = 1; print(x + (x = 5)); print([x, x++, x]);")
    lines = flat(lifted(program))
    x = of_kind(program, "Literal", value=1)[0].var
    copy = next(i for i, line in enumerate(lines) if line.endswith(f"= v{x}"))
    assert copy < lines.index(f"v{x} = 5")
    assert feed(program, of_kind(program, "BinaryOp")[0], 0).KIND == "Assign"
    items = of_kind(program, "ArrayLit")[0]
    assert [feed(program, items, i).KIND for i in (0, 1)] == ["Assign", "UpdateOp"]


def test_literal_values():
    program = js.translate(source_path("literals"))
    values = [(n.attrs["type"], n.attrs["value"]) for n in of_kind(program, "Literal")]
    for wanted in (("int", -7), ("float", 1.5), ("special", "NEG_ZERO"), ("int", 16),
                   ("special", "INF"), ("special", "NEG_INF"), ("special", "NAN"),
                   ("float", 1e21), ("str", "a\U0001f600b"), ("bigint", -5), ("bigint", 255),
                   ("special", "NULL"), ("special", "TRUE")):
        assert wanted in values
    assert of_kind(program, "RegexLit")[0].attrs == {"pattern": "a\\/b+", "flags": "gi"}


def test_short_circuit_only_when_needed(tmp_path):
    program = translated(tmp_path, "var a = 1, b = 2; print(a && b, a ? a : b);")
    assert not of_kind(program, "If")
    program = translated(tmp_path, "function f() {} var a = 1; print(a && f(), a ? f() : a);")
    assert len(of_kind(program, "If")) == 2
    assert not of_kind(program, "Ternary")


def test_labels_and_switch_levels():
    program = js.translate(source_path("labels"))
    jumps = {(j.attrs["jump"], j.attrs["level"]) for j in of_kind(program, "LabeledJump")}
    assert jumps == {("continue", 2), ("break", 2), ("break", 1)}
    program = js.translate(source_path("switches"))
    assert [j.attrs["level"] for j in of_kind(program, "Continue")] == [2]


def test_opaque_text_and_names():
    program = js.translate(source_path("unicode_opaque"))
    secret = of_kind(program, "Opaque")[0]
    assert secret.attrs["text"] == "tag`\U0001f600`"
    program = js.translate(source_path("opaque_bits"))
    block = next(n for n in of_kind(program, "Opaque") if n.attrs["text"].startswith("with"))
    assert set(block.attrs["names"]) == {"obj", "x"}
    assert block.attrs["is_expr"] is False


def test_broken_statement_does_not_kill_the_file(tmp_path, monkeypatch):
    def broken(self, node):
        self.b.control("If", (self.null(),))
        raise ValueError("injected")

    monkeypatch.setattr(js.Translator, "st_ThrowStatement", broken)
    path = tmp_path / "source.js"
    path.write_text("var a = 1; if (a) { throw a; } print(a);", encoding="utf-8")
    program, stats = js.translate_with_stats(str(path))
    assert validate(program) == []
    assert of_kind(program, "Opaque")[0].attrs["text"] == "throw a;"
    assert of_kind(program, "Print")
    assert list(stats.failures) == ["ValueError: injected"]


@pytest.mark.parametrize("text", ["var = 1;", "", "function f( {"])
def test_unusable_source_is_refused(tmp_path, text):
    with pytest.raises(TranslationError):
        translated(tmp_path, text)


def test_missing_file_is_refused(tmp_path):
    with pytest.raises(TranslationError):
        js.translate(str(tmp_path / "absent.js"))


def test_deeply_nested_expression(tmp_path):
    program = translated(tmp_path, "var a = 1; print(" + "a + " * 1500 + "a);")
    assert len(of_kind(program, "BinaryOp")) == 1500


def test_command_line():
    base = [sys.executable, "-m", "translation.js", source_path("loop_reassign")]
    plain = subprocess.run(base, cwd=ROOT, capture_output=True, text=True, check=True)
    assert Program.loads(plain.stdout) == js.translate(source_path("loop_reassign"))
    debug = subprocess.run(base + ["--lift-debug"], cwd=ROOT, capture_output=True, text=True,
                           check=True)
    assert "for (v" in debug.stdout


def test_native_calls_without_a_function(tmp_path):
    program = translated(tmp_path, "__native_Prepare(__native_Current()); __native_Osr();"
                         "__native_Prepare(null); print(1);")
    hint, = of_kind(program, "NativeHint")
    assert feed(program, hint, 0).KIND == "Opaque"
    assert [n.attrs["text"] for n in of_kind(program, "Opaque")] == ["%Current()", "%Osr()"]


def test_for_step_keeps_reassignments(tmp_path):
    program = translated(tmp_path, "for (var i = 0; i < 9; i += 2) { print(i); }")
    head = of_kind(program, "For")[0]
    step = program.seq_of(head.nid).header("step")
    assert [program.nodes[i].KIND for i in step.items] == ["Assign"]


def test_shell_globals_are_self_contained():
    program = js.translate(source_path("shell_globals"))
    assert of_kind(program, "Literal", value=js.LOOP_COUNT)
    assert [h.attrs["name"] for h in of_kind(program, "NativeHint")] == [
        "OptimizeFunctionOnNextCall"]
    assert len(of_kind(program, "Call", name="gc")) == 2
    assert [n.attrs["cls"] for n in of_kind(program, "New")] == ["Error", "Error"]
    assert of_kind(program, "Class", name="Custom")[0].attrs["parent"] == "Error"
    names = {n.attrs["name"] for n in of_kind(program, "Call")}
    assert names == {"hot", "gc", "eval", "__assert", "__instanceof"}
    assert {n.attrs["name"] for n in of_kind(program, "VarRef")} <= {
        "Error", "Promise", "console"}


def test_seed_definitions_win_over_shell_helpers(tmp_path):
    program = translated(tmp_path, "function noInline(f) { return f; }\nvar testLoopCount = 3;\n"
                                   "print(noInline(1), testLoopCount);")
    assert of_kind(program, "Call", name="noInline")[0].structural
    assert not of_kind(program, "Literal", value=js.LOOP_COUNT)


def test_private_members_become_ordinary_ones():
    program = js.translate(source_path("class_unusual"))
    names = {m.attrs["name"] for m in of_kind(program, "Method")}
    assert {"_private_next", "_private_double"} <= names
    head = of_kind(program, "Class", name="Vault")[0]
    assert "_private_code" in {p["name"] for p in head.attrs["props"]}


def test_harness_calls_inside_opaque_text(tmp_path):
    program = translated(tmp_path, "with ({a: 1}) { assert.sameValue(a, 1); noInline(a);"
                                   " throw new Test262Error('x'); }")
    text = of_kind(program, "Opaque")[0].attrs["text"]
    assert text == ("with ({a: 1}) { __assert(a, 1); (function () {})(a);"
                    " throw new Error('x'); }")


def test_equal_private_names_of_two_classes_stay_apart(tmp_path):
    program = translated(tmp_path, "class A { #x = 1; a() { return this.#x; } }\n"
                                   "class B extends A { #x = 2; b() { return this.#x; } }")
    names = [n.attrs["name"] for n in of_kind(program, "PropGet")]
    assert names == ["_private_x", "_private_x_2"]

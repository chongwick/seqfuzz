import subprocess
from pathlib import Path

import pytest

from lifting.base import lift
from nodes.validate import validate
from testing.tests.debug_emitter import DebugEmitter
from translation.errors import TranslationError
from translation.php import translate, translate_with_report

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "testing" / "fixtures" / "src" / "php"
EXPECTED = {
    "anonymous_class": "Class Method New PropSet PropGet StaticCall MethodCall",
    "assignments": "Assign IndexStore UpdateOp BinaryOp Literal Call",
    "casts_and_constants": "Convert UnaryOp VarRef Literal Call MapLit",
    "classes": "Class Method Param PropGet PropSet New MethodCall StaticCall Call Return",
    "closures": "Closure Param Assign Call Return If Else",
    "conditional_definitions": "Func Class If Call PropGet",
    "destructuring": "Destructure Index PropSet IndexStore ArrayLit MapLit",
    "evaluation_order": "If Else ElseIf UpdateOp Assign",
    "exceptions": "Try Catch Finally Throw Param New Class",
    "exits_and_eval": "Call Print Func MapLit",
    "foreach_forms": "ForEach Param Destructure PropSet Unset",
    "generators": "Func Closure GenYield ForEach Return MethodCall",
    "globals_and_statics": "Func Class RefAssign Superglobal PropGet PropSet Closure",
    "inline_html": "Print If Else",
    "loop_undefined": "For While Isset Empty Return",
    "loops": "For While DoWhile Break Continue UpdateOp",
    "matches": "Switch Case Default Break Throw Try Catch",
    "namespaces": "Func Class New MethodCall Try Catch",
    "nullsafe": "PropGet MethodCall Class",
    "php_dialect": "VarVar RefAssign ErrorSuppress Isset Empty MagicConst Superglobal Unset",
    "reassign_loop": "While BinaryOp Print Literal",
    "reference_arguments": "Class Method Call PropGet PropSet IndexStore",
    "spread_and_named": "Spread ArrayLit MapLit Call Param IndexStore",
    "static_dynamic": "PropGet PropSet StaticCall Call New MethodCall IndexStore",
    "strings": "StrInterp Print PropGet Index",
    "switches": "Switch Case Default Break Continue",
    "ternaries": "Ternary If Else BinaryOp Convert",
    "traits_and_opaque": "Class Method Opaque New MethodCall",
}
OPAQUE = {"traits_and_opaque": 4}


def load(name):
    return translate(str(SOURCES / f"{name}.php"))


def translate_text(tmp_path, text):
    path = tmp_path / "seed.php"
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    return translate_with_report(str(path))


def debug(program):
    return lift(program, "php", DebugEmitter("php"))


def of_kind(program, kind):
    return [n for n in sorted(program.nodes.values(), key=lambda n: n.nid) if n.KIND == kind]


def feeds(program, node):
    return [program.nodes[n] for n in program.operand_nids(node)]


def test_every_source_fixture_is_listed():
    assert {p.stem for p in SOURCES.glob("*.php")} == set(EXPECTED)
    assert len(EXPECTED) >= 25


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_fixture(name):
    program, memory = translate_with_report(str(SOURCES / f"{name}.php"))
    assert validate(program) == []
    assert not memory.faults
    kinds = {n.KIND for n in program.nodes.values()}
    assert set(EXPECTED[name].split()) <= kinds
    assert len(of_kind(program, "Opaque")) == OPAQUE.get(name, 0)
    assert sum(memory.opaques.values()) == OPAQUE.get(name, 0)
    assert debug(program)
    assert load(name) == program


def test_reassignment_in_a_loop_keeps_one_variable_group():
    program = load("reassign_loop")
    first = next(n for n in of_kind(program, "Literal") if n.attrs["value"] == 1)
    second = next(n for n in of_kind(program, "BinaryOp") if n.attrs["op"] == "add")
    assert first.nid != second.nid
    assert first.var == second.var
    printed = feeds(program, of_kind(program, "Print")[0])[0]
    assert printed.nid == second.nid
    name = f"v{first.var}"
    assert debug(program).splitlines()[1:-2] == [
        f"let {name} = 1", f"while ({name} lt 10)",
        f"    let v{first.var + 4} = 3", f"    {name} = ({name} add v{first.var + 4})", "end"]


def test_closure_captures_by_value_and_by_reference():
    program = load("closures")
    closure = of_kind(program, "Closure")[0]
    one, zero = of_kind(program, "Literal")[:2]
    inside = [program.nodes[i] for i in program.seq_of(closure.nid).items if isinstance(i, int)]
    copy = next(n for n in inside if n.KIND == "Assign" and n.attrs["op"] is None)
    assert feeds(program, copy) == [one]
    assert copy.var != one.var
    added = [n for n in inside if n.KIND == "Assign" and n.attrs["op"] == "add"]
    assert [n.var for n in added] == [copy.var, zero.var]
    text = debug(program)
    assert f"uses [v{one.var}, v{zero.var}]" in text


def test_class_constructor_and_calls_are_linked():
    program = load("classes")
    shape, square = of_kind(program, "Class")
    assert square.structural == [shape.nid]
    assert square.attrs["parent"] == "Shape" and square.attrs["final"]
    makers = [m for m in of_kind(program, "Method") if m.attrs["role"] == "constructor"]
    assert [m.structural for m in makers] == [[shape.nid], [square.nid]]
    made = of_kind(program, "New")[0]
    assert made.structural == [square.nid]
    area = next(n for n in of_kind(program, "MethodCall") if n.attrs["name"] == "area")
    assert feeds(program, area)[0].nid == made.nid
    static = next(n for n in of_kind(program, "StaticCall") if n.attrs["name"] == "made")
    assert static.structural == [shape.nid]
    above = next(n for n in of_kind(program, "StaticCall") if n.attrs["cls"] == "__super")
    assert above.attrs["name"] == "__constructor"
    assert {p["name"]: p["member"] for p in shape.attrs["props"]} == {
        "SIDES": "const", "made": "static", "label": "instance", "size": "instance",
        "color": "instance"}


def test_static_variables_become_a_class_outside_the_function():
    program = load("globals_and_statics")
    holder = next(n for n in of_kind(program, "Class") if n.attrs["name"].startswith("Statics"))
    assert [p["name"] for p in holder.attrs["props"]] == ["n", "seen"]
    assert program.parent_of(program.seq_of(holder.nid)) is program.root


def test_undefined_variable_in_a_loop_is_declared_before_it(tmp_path):
    program, _ = translate_text(tmp_path, "<?php while (f()) { if (isset($s)) echo $s; $s = 1; }")
    first = program.nodes[program.root.items[0]]
    assert first.KIND == "Literal" and first.attrs["value"] == "NULL"
    stored = next(n for n in of_kind(program, "Literal") if n.attrs["value"] == 1)
    assert stored.var == first.var


def test_continue_inside_a_switch_is_a_break(tmp_path):
    program, _ = translate_text(
        tmp_path, "<?php while ($a) { switch ($b) { case 1: continue; case 2: continue 2; } }")
    assert [n.attrs["level"] for n in of_kind(program, "Break")] == [1]
    assert [n.attrs["level"] for n in of_kind(program, "Continue")] == [2]


def test_operand_is_copied_before_a_later_argument_reassigns_it(tmp_path):
    program, _ = translate_text(tmp_path, "<?php $x = 1; f($x, $x = 2);")
    first, second = feeds(program, of_kind(program, "Call")[0])
    assert first.KIND == "Assign" and first.var != second.var


def test_named_arguments_follow_the_declared_order():
    program = load("spread_and_named")
    call = next(n for n in of_kind(program, "Call") if n.attrs["name"] == "area")
    assert [n.attrs["value"] for n in feeds(program, call)] == [1, 3, 5]
    assert call.attrs["arg_names"] == []


def test_property_reference_argument_is_stored_back(tmp_path):
    program, _ = translate_text(tmp_path, "<?php sort($o->list);")
    call, stored = of_kind(program, "Call")[0], of_kind(program, "PropSet")[0]
    assert feeds(program, stored)[1].nid == feeds(program, call)[0].nid


def test_binary_strings_stay_bytes(tmp_path):
    program, _ = translate_text(tmp_path, b"<?php echo '\xff\x00', \"\xfe$x\";")
    values = [n.attrs["value"] for n in of_kind(program, "Literal") if n.attrs["type"] == "bytes"]
    assert values == ["\xff\x00", "\xfe"]


def test_opaque_falls_back_for_one_statement_only(tmp_path):
    program, memory = translate_text(
        tmp_path, "<?php $a = [1]; [&$b] = $a; $b = 2; echo $b; class P { public $x { get => 1; } }")
    assert len(of_kind(program, "Opaque")) == 2
    assert of_kind(program, "Print") and not memory.faults
    opaque = of_kind(program, "Opaque")[0]
    assert opaque.attrs["text"] == "[&$b] = $a;"
    assert sorted(opaque.attrs["names"]) == ["a", "b"]


@pytest.mark.parametrize("text", ["<?php $a = ;", "", "<?php ", "<?php __halt_compiler(); x"])
def test_untranslatable_files_raise(tmp_path, text):
    with pytest.raises(TranslationError):
        translate_text(tmp_path, text)


def test_missing_file_raises():
    with pytest.raises(TranslationError):
        translate(str(SOURCES / "absent.php"))


def test_command_line_prints_json_and_pseudo_code():
    command = ["python3", "-m", "translation.php", str(SOURCES / "loops.php")]
    plain = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert plain.returncode == 0 and plain.stdout.startswith('{"library"')
    lifted = subprocess.run(command + ["--lift-debug"], cwd=ROOT, capture_output=True, text=True,
                            timeout=60)
    assert lifted.returncode == 0 and lifted.stdout.startswith("program\n")

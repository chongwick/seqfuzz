import subprocess
from pathlib import Path

import pytest

from lifting.base import lift
from lifting.degrade import prepare
from lifting.ruby import lift_program
from nodes.program import Program, Seq
from nodes.validate import validate
from testing.tests.debug_emitter import DebugEmitter
from translation import ruby
from translation.errors import TranslationError

CHECK = "def __check(*all)\n  __assert(*all) or raise all.inspect\nend\n"
SOURCES = Path(__file__).resolve().parents[1] / "fixtures" / "src" / "ruby"
OPAQUE_ALLOWED = {
    "state": 1, "defined": 1, "modules": 1, "pattern_match": 1, "opaque_fallback": 5,
}
EXPECTED = {
    "asserts": "Call Try Catch Func Throw New",
    "block_case_jump": "Block Switch Case Break Continue ForEach",
    "block_mutation": "Block MethodCall Assign ArrayLit",
    "block_read_back": "Block MethodCall Assign If",
    "block_yield": "BlockYield Block Func Return Param Call",
    "branches": "If ElseIf Else UnaryOp Ternary",
    "calls": "Call MethodCall Spread Param Func",
    "case_when": "Switch Case Default RegexLit Range If ElseIf",
    "class_extras": "Class Method StaticCall PropSet New Catch Throw",
    "class_simple": "Class Method New PropSet PropGet MethodCall",
    "classes": "Class Method StaticCall PropSet PropGet New StrInterp",
    "closures": "Closure Call Return Param Index",
    "collections": "ArrayLit MapLit Spread Index IndexStore Symbol If",
    "defined": "Ternary MethodCall",
    "destructuring": "Destructure Index IndexStore PropSet Range",
    "evaluation_order": "Assign BinaryOp",
    "exceptions": "Try Catch Finally Throw Retry New",
    "interpolation": "StrInterp New MethodCall",
    "iterators": "Block MethodCall BinaryOp Continue",
    "ivar_index": "IndexStore PropGet PropSet Index",
    "jumps": "Block Return Continue Redo ArrayLit",
    "literals": "Literal Symbol Range RegexLit",
    "locals": "Assign If BinaryOp",
    "logic": "BinaryOp If Else Ternary",
    "loop_case_jump": "While Switch Break Continue",
    "loop_reassign": "While Assign",
    "loops": "While DoWhile ForEach Break Continue Destructure",
    "method_rescue": "Try Catch Finally Return",
    "modules": "StaticCall",
    "opaque_fallback": "Ternary MapLit",
    "operators": "BinaryOp UnaryOp",
    "params": "Param Block Destructure Call",
    "pattern_match": "MapLit Print",
    "printing": "Print",
    "redefinition": "Func Class Method Call",
    "spec_expectations": "Call Try Catch Block MethodCall Param",
    "state": "PropGet PropSet VarRef Func",
    "string_operators": "Call MethodCall BinaryOp",
    "unit_assertions": "Call Try Catch StaticCall",
}


def program_of(name):
    return ruby.translate(str(SOURCES / f"{name}.rb"))


def from_text(tmp_path, text):
    path = tmp_path / "case.rb"
    path.write_text(text)
    return ruby.translate(str(path))


def of_kind(program, kind):
    return [program.nodes[n] for n in sorted(program.nodes) if program.nodes[n].KIND == kind]


def shown(program):
    return lift(program, "ruby", DebugEmitter("ruby"))


def body_kinds(program, nid):
    return [program.nodes[i.head if isinstance(i, Seq) else i].KIND
            for i in program.seq_of(nid).items]


def test_every_fixture_is_covered():
    assert {p.stem for p in SOURCES.glob("*.rb")} == set(EXPECTED)
    assert len(EXPECTED) >= 25


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_fixture(name):
    program = program_of(name)
    assert validate(program) == []
    assert program.origin == "ruby"
    kinds = {n.KIND for n in program.nodes.values()}
    assert set(EXPECTED[name].split()) <= kinds
    assert len(of_kind(program, "Opaque")) == OPAQUE_ALLOWED.get(name, 0)
    assert shown(program).startswith("program\n")
    assert Program.loads(program.dumps()) == program


def test_loop_reassignment_keeps_one_variable_group():
    program = program_of("loop_reassign")
    total, counter = [n for n in of_kind(program, "Literal") if n.attrs["value"] == 0]
    assigns = of_kind(program, "Assign") + of_kind(program, "BinaryOp")
    assert [n.KIND for n in assigns if n.var == total.var] == ["BinaryOp"]
    assert [n.KIND for n in assigns if n.var == counter.var] == ["Assign"]
    assert program.nodes[program.operand_nids(of_kind(program, "Print")[0])[0]].var == total.var


def test_block_mutates_the_outer_local():
    program = program_of("block_mutation")
    outer = of_kind(program, "Literal")[0]
    change = of_kind(program, "Assign")[0]
    block = of_kind(program, "Block")[0]
    assert change.var == outer.var
    assert change.nid in program.seq_of(block.nid).items
    call = of_kind(program, "MethodCall")[0]
    assert call.attrs["block"] and program.operand_nids(call)[-1] == block.nid
    assert shown(program) == (
        "program\nlet v1 = 0\nlet v2 = 1\nlet v3 = 2\nlet v4 = 3\nlet v5 = [v2, v3, v4]\n"
        "let v9 = v5.each() do (v7)\n    v1 = (v1 add v7)\nend\nprint v1\nend program\n")


def test_block_reading_back_a_mutated_local_does_not_shadow_it():
    program = program_of("block_read_back")
    outer = of_kind(program, "Literal")[0]
    assert outer.attrs["value"] == 0
    assert f"v{outer.var} = NULL" not in shown(program)


def test_block_parameter_and_yield():
    program = program_of("block_yield")
    twice, passed = of_kind(program, "Func")
    roles = [n.attrs["role"] for n in of_kind(program, "Param")]
    assert roles == ["positional", "block", "positional", "positional"]
    assert len(of_kind(program, "BlockYield")) == 2
    forwarded = next(n for n in of_kind(program, "Call") if n.structural == [twice.nid]
                     and program.nodes[program.operand_nids(n)[-1]].KIND == "Param")
    assert forwarded.attrs["block"]
    assert body_kinds(program, passed.nid)[0] == "Param"


def test_class_with_constructor_and_method_call():
    program = program_of("class_simple")
    constructor, bump = of_kind(program, "Method")
    klass = of_kind(program, "Class")[0]
    assert (constructor.attrs["role"], constructor.attrs["name"]) == ("constructor",
                                                                      "__constructor")
    assert (bump.attrs["role"], bump.attrs["name"]) == ("method", "bump")
    assert of_kind(program, "New")[0].structural == [klass.nid]
    assert [n.attrs["op"] for n in of_kind(program, "PropSet")] == [None, "add"]
    assert "let v16 = v14.bump(v15)" in shown(program)


def test_class_members():
    program = program_of("classes")
    animal, dog = of_kind(program, "Class")
    assert [(p["name"], p["member"]) for p in animal.attrs["props"]] == [
        ("name", "instance"), ("SOUND", "const"), ("count_", "static")]
    assert dog.structural == [animal.nid]
    assert {n.attrs["name"]: n.attrs["visibility"] for n in of_kind(program, "Method")
            }["secret"] == "private"
    assert [n.attrs["name"] for n in of_kind(program, "StaticCall")
            if n.attrs["cls"] == "__super"] == ["__constructor", "speak"]


def test_loop_exit_from_a_case_counts_the_switch():
    program = program_of("loop_case_jump")
    levels = [n.attrs["level"] for n in of_kind(program, "Break")]
    assert 2 in levels
    assert len(of_kind(program, "Switch")) == 2


def test_break_value_reaches_the_loop_result():
    text = shown(program_of("loops"))
    assert text.count("= 42") == 1
    assert "42\n    break\nend\nlet " in text


def test_earlier_operands_are_evaluated_first():
    text = shown(program_of("evaluation_order"))
    assert text.startswith("program\nlet v1 = 1\nlet v2 = v1\nv1 = 5\nlet v4 = (v2 add v1)\n")


def test_harness_assertions():
    program = program_of("asserts")
    calls = [n for n in of_kind(program, "Call") if n.attrs["name"] == "__assert"]
    assert [len(n.operands) for n in calls] == [2, 2, 1, 2, 1]
    actual, expected = (program.nodes[n] for n in program.operand_nids(calls[0]))
    assert (actual.KIND, expected.attrs["value"]) == ("BinaryOp", 4)
    catch = of_kind(program, "Catch")[0]
    assert body_kinds(program, catch.nid) == ["Param"]


def run_ruby(program, tmp_path):
    path = tmp_path / "lifted.rb"
    path.write_text(lift_program(prepare(program, "ruby")))
    done = subprocess.run(["ruby", "-W0", str(path)], capture_output=True, text=True, timeout=20,
                          cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


@pytest.mark.parametrize("name, printed", [
    ("spec_expectations", ["IndexError"]),
    ("unit_assertions", ["IndexError", "3"]),
    ("string_operators", ["abcd", "xyz", "ababab", "-----", "xy", "1-q", "007"]),
    ("block_case_jump", ["one", "1", "3", "true"]),
])
def test_lifted_fixture_runs(name, printed, tmp_path):
    assert run_ruby(program_of(name), tmp_path) == printed


def test_harness_calls_disappear():
    for name in ("spec_expectations", "unit_assertions"):
        program = program_of(name)
        names = {n.attrs["name"] for k in ("Call", "MethodCall") for n in of_kind(program, k)}
        assert not {n for n in names if n is not None and n.startswith(
            ("should", "describe", "it", "before", "assert", "refute", "raise_error", "ruby_"))}


def test_all_harness_assertions_hold(tmp_path):
    for name in ("spec_expectations", "unit_assertions"):
        text = lift_program(prepare(program_of(name), "ruby"))
        path = tmp_path / "lifted.rb"
        path.write_text(CHECK + text.replace(" = __assert(", " = __check("))
        done = subprocess.run(["ruby", "-W0", str(path)], capture_output=True, text=True,
                              timeout=20, cwd=tmp_path)
        assert done.returncode == 0, done.stderr


def test_expected_script_errors_are_caught_as_exception(tmp_path):
    program = from_text(tmp_path, "-> { x }.should raise_error(NotImplementedError)\n"
                                  "-> { y }.should raise_error(TypeError)\n")
    assert [n.attrs["types"] for n in of_kind(program, "Catch")] == [["Exception"], []]


def test_string_repeat_is_a_padding_call(tmp_path):
    program = from_text(tmp_path, "n = 2\nputs 'ab' * n\nputs n * 3\n")
    assert [n.attrs["name"] for n in of_kind(program, "MethodCall")] == ["ljust"]


def test_forward_calls_and_sibling_classes_are_linked(tmp_path):
    program = from_text(tmp_path, "def a\n  b(K.new)\nend\ndef b(x)\n  x\nend\nclass K\nend\na\n")
    assert all(n.structural for n in of_kind(program, "Call") + of_kind(program, "New"))


def test_short_circuit_does_not_run_the_right_side(tmp_path):
    program = from_text(tmp_path, "x = nil\ny = x && x.boom\nx ||= boom\n")
    heads = {n.nid for n in of_kind(program, "If")}
    inside = {n for h in heads for n in program.seq_of(h).items}
    risky = of_kind(program, "MethodCall") + of_kind(program, "Call")
    assert len(heads) == 2 and {n.nid for n in risky} <= inside


def test_one_bad_statement_does_not_spoil_the_rest(tmp_path):
    program = from_text(tmp_path, "a = 1\nobj.extend(Module.new do\n  def q; end\nend)\nputs a\n")
    assert [n.KIND for n in of_kind(program, "Opaque") + of_kind(program, "Print")] == [
        "Opaque", "Print"]
    assert "def q" in of_kind(program, "Opaque")[0].attrs["text"]


def test_opaque_keeps_heredoc_bodies(tmp_path):
    program = from_text(tmp_path, "x = 1\nrequire <<~A\n  lib\nA\nputs x\n")
    assert of_kind(program, "Opaque")[0].attrs["text"] == "require <<~A\n  lib\nA\n"


@pytest.mark.parametrize("text", ["def broken(\n", "", "alias a b\n"])
def test_untranslatable_files(tmp_path, text):
    with pytest.raises(TranslationError):
        from_text(tmp_path, text)


def test_missing_file():
    with pytest.raises(TranslationError):
        ruby.translate(str(SOURCES / "absent.rb"))


def test_translation_is_deterministic():
    assert program_of("classes").dumps() == program_of("classes").dumps()


def test_command_line(capsys, tmp_path):
    assert ruby.main([str(SOURCES / "locals.rb")]) == 0
    assert Program.loads(capsys.readouterr().out).origin == "ruby"
    assert ruby.main([str(SOURCES / "locals.rb"), "--lift-debug"]) == 0
    assert capsys.readouterr().out.startswith("program\n")
    assert ruby.main(["--measure", str(SOURCES), "--sample", "3"]) == 0
    assert "translated and valid: 3 (100.0%)" in capsys.readouterr().out


def test_parser_helper_has_no_comments():
    lines = Path(ruby.PARSER).read_text().splitlines()
    assert not [line for line in lines if line.lstrip().startswith(("#", "=begin"))
                or " # " in line]

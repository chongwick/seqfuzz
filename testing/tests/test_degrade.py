import importlib
import importlib.util
import json
import random
import subprocess
from pathlib import Path

import pytest

from lifting import degrade
from lifting.base import lift
from lifting.degrade import Pool, adapt_builtins, builtins, prepare, resolve
from nodes import registry
from nodes.base import KINDS, LANGUAGES
from nodes.ops import INTRINSICS
from nodes.program import Program
from nodes.validate import validate
from testing.tests.debug_emitter import DebugEmitter
from testing.tests.make_fixtures import FIXTURES, MAKERS
from translation.builder import Builder

ROOT = Path(__file__).resolve().parents[2]
NOTES = ROOT / "lifting" / "builtins.md"
NAMES = sorted(MAKERS)
SYNTAX = {"php": ("php", ["php", "-l"]), "js": ("js", ["node", "--check"]),
          "ruby": ("rb", ["ruby", "-c"])}


def load(name):
    return Program.load(f"{FIXTURES}/{name}.json")


def donors():
    return Pool.from_programs([load(n) for n in NAMES])


def find(program, kind, start=0):
    return next(n for i, n in sorted(program.nodes.items()) if i > start and n.KIND == kind)


def feeds(program, node):
    return [program.nodes[n] for n in program.operand_nids(node)]


def foreign_cases():
    found = []
    for kind in registry.all_dialect_kinds():
        for name in NAMES:
            program = MAKERS[name]()
            holders = [n for n in program.nodes.values() if n.KIND == kind]
            for target in LANGUAGES:
                if any(not n.is_native(target) for n in holders):
                    found.extend((kind, name, target, pooled) for pooled in (True, False))
    return found


CASES = foreign_cases()


def test_every_dialect_kind_meets_every_foreign_target():
    covered = {(kind, target) for kind, _, target, _ in CASES}
    for kind in registry.all_dialect_kinds():
        for target in LANGUAGES:
            if kind == "Opaque" or target not in KINDS[kind].NATIVE:
                assert (kind, target) in covered


@pytest.mark.parametrize("kind,name,target,pooled", CASES)
def test_prepare_leaves_only_native_nodes(kind, name, target, pooled):
    program = load(name)
    before = program.dumps()
    prepared = prepare(program, target, donors() if pooled else None, random.Random(5))
    assert program.dumps() == before
    assert all(n.is_native(target) for n in prepared.nodes.values())
    assert validate(prepared) == []
    assert lift(prepared, target, DebugEmitter(target))


@pytest.mark.parametrize("target", LANGUAGES)
@pytest.mark.parametrize("name", NAMES)
def test_prepare_is_deterministic(name, target):
    texts = [prepare(load(name), target, donors(), random.Random(9)).dumps() for _ in range(2)]
    assert texts[0] == texts[1]
    texts = [prepare(load(name), target, donors()).dumps() for _ in range(2)]
    assert texts[0] == texts[1]


def test_rng_changes_the_donor():
    texts = {prepare(load("generators"), "ruby", donors(), random.Random(s)).dumps()
             for s in range(20)}
    assert len(texts) > 3


def test_prepare_reports_invalid_programs():
    program = load("literals")
    find(program, "Print").attrs["newline"] = "maybe"
    with pytest.raises(ValueError, match="newline"):
        prepare(program, "js")
    with pytest.raises(ValueError):
        prepare(load("literals"), "perl")


@pytest.mark.parametrize("target", LANGUAGES)
def test_pool_samples_are_native(target):
    pool = donors()
    rng = random.Random(1)
    for category in ("data", "control", "jump"):
        for _ in range(60):
            found = pool.sample(target, category, rng, want_value=category == "data")
            assert found is not None
            program, nid = found
            assert program.nodes[nid].CATEGORY == category
            assert validate(program) == []
            assert all(n.origin == target and n.is_native(target)
                       for n in program.nodes.values())
            if category == "data":
                assert program.nodes[nid].VALUE
                assert len(program.nodes) <= degrade.DATA_CLOSURE


def test_pool_sampling_repeats_and_misses():
    first, second = (
        [(p.dumps(), n) for p, n in (donors().sample("js", "data", rng) for _ in range(30))]
        for rng in (random.Random(3), random.Random(3)))
    assert first == second
    assert Pool.from_programs([]).sample("js", "data", random.Random(0)) is None
    assert Pool.from_programs([load("js_dialect")]).sample("php", "data", random.Random(0)) is None


def test_pool_loads_a_tree(tmp_path):
    for name in ("php_dialect", "js_dialect", "ruby_dialect", "literals"):
        program = load(name)
        folder = tmp_path / program.origin
        folder.mkdir(exist_ok=True)
        program.save(folder / f"{name}.json")
    (tmp_path / "js" / "broken.json").write_text("{")
    (tmp_path / "js" / "list.json").write_text("[]")
    assert sum(map(len, Pool.load(tmp_path).programs.values())) == 4
    limited = Pool.load(tmp_path, 3)
    assert [len(limited.programs[x]) for x in LANGUAGES] == [1, 1, 1]


@pytest.mark.parametrize("name,kind,target", [
    ("php_dialect", "Opaque", "js"), ("php_dialect", "VarVar", "ruby"),
    ("generators", "GenYield", "ruby"), ("ruby_dialect", "Opaque", "php"),
    ("js_dialect", "Opaque", "ruby")])
def test_substitution_keeps_identity_and_users(name, kind, target):
    program = load(name)
    holders = [n for n in program.nodes.values() if n.KIND == kind
               and not (kind == "VarVar" and len(n.operands) == 2)]
    node = next((n for n in holders if program.users(n.nid)), holders[0])
    users = program.users(node.nid)
    pool = donors().seeded(random.Random(2))
    parts = resolve(node, target, program, pool)
    program.replace(node.nid, parts)
    assert [p.nid for p in parts].count(node.nid) == 1
    fresh = program.nodes[node.nid]
    assert (fresh.KIND, fresh.var, fresh.origin) == ("Assign", node.var, node.origin)
    assert users == program.users(node.nid)
    donor, = feeds(program, fresh)
    assert donor.origin == target and donor.is_native(target)
    assert validate(program) == []


def test_substitution_keeps_the_yielded_expression():
    b = Builder("php")
    gen = b.control("Func", name="g", generator=True)
    with b.body(gen):
        inner = b.call("effect")
        b.emit(b.data("GenYield", (inner,)))
    program = b.finish()
    prepared = prepare(program, "ruby", donors(), random.Random(1))
    assert inner in prepared.nodes and prepared.locate(inner)


def test_resolver_returns_none_without_donors():
    program = load("generators")
    node = find(program, "GenYield")
    assert resolve(node, "ruby", program, None) is None
    assert resolve(node, "ruby", program, Pool()) is None
    assert resolve(node, "js", program, donors()) is None


def lone(origin, kind, operands=(), **attrs):
    b = Builder(origin)
    fed = [b.literal(o) for o in operands]
    nid = b.emit(b.data(kind, fed, **attrs))
    return b.finish(), nid


def test_typeof_rewrites():
    program, nid = lone("js", "TypeOf", ("x",))
    php = prepare(program, "php").nodes[nid]
    assert (php.KIND, php.attrs["name"]) == ("Call", "gettype")
    ruby = prepare(program, "ruby")
    outer = ruby.nodes[nid]
    inner, = feeds(ruby, outer)
    assert (outer.KIND, outer.attrs["name"]) == ("MethodCall", "name")
    assert (inner.KIND, inner.attrs["name"]) == ("MethodCall", "class")


def test_range_rewrites():
    program, nid = lone("ruby", "Range", (1, 90), exclusive=True)
    php = prepare(program, "php")
    assert php.nodes[nid].attrs["name"] == "range"
    assert feeds(php, php.nodes[nid])[1].attrs["op"] == "sub"
    js = prepare(program, "js")
    assert (js.nodes[nid].KIND, js.nodes[nid].attrs["name"]) == ("MethodCall", "slice")
    program, nid = lone("ruby", "Range", (1, 3))
    assert len(prepare(program, "php").nodes[nid].operands) == 3
    for high in (10 ** 9, None):
        program, nid = lone("ruby", "Range", (1, high))
        assert prepare(program, "php").nodes[nid].KIND == "ArrayLit"


def test_varvar_becomes_an_index():
    program, nid = lone("php", "VarVar", ("name", 5))
    prepared = prepare(program, "js")
    node = prepared.nodes[nid]
    table, key = feeds(prepared, node)
    assert (node.KIND, table.KIND, key.attrs["value"]) == ("Index", "MapLit", "name")


def test_block_yield_calls_the_block_parameter():
    prepared = prepare(load("ruby_dialect"), "js")
    func = find(prepared, "Func")
    block = next(n for n in prepared.nodes.values() if n.KIND == "Param"
                 and n.structural == [func.nid] and n.attrs["role"] == "block")
    calls = [n for n in prepared.nodes.values() if n.KIND == "Call" and n.attrs["dynamic"]]
    assert len(calls) == 2
    assert all(feeds(prepared, c)[0] is block for c in calls)


def test_block_yield_uses_an_existing_parameter_through_closures():
    b = Builder("ruby")
    func = b.control("Func", name="f")
    with b.body(func):
        param = b.param(func, "blk", role="block")
        inner = b.control("Block")
        with b.body(inner):
            b.emit(b.data("BlockYield", (b.literal(1),)))
        b.emit(b.data("MethodCall", (b.literal(3), inner), name="times", block=True))
    prepared = prepare(b.finish(), "js")
    call = next(n for n in prepared.nodes.values() if n.KIND == "Call" and n.attrs["dynamic"])
    assert feeds(prepared, call)[0].nid == param


def tally(program, target):
    counts = adapt_builtins(program, target)
    return {name: counts[name] for name in ("rewritten", "unmapped")}


def shapes(shape):
    yield shape
    for position in shape.get("args", ()):
        if isinstance(position, dict) and "kind" in position:
            yield from shapes(position)
        elif isinstance(position, dict) and "lambda" in position:
            yield from shapes(position["body"])


def check_position(position):
    if isinstance(position, dict) and "kind" not in position:
        assert set(position) in ({"literal"}, {"rest"}, {"arg", "default"}, {"lambda", "body"})
        assert all(isinstance(position[k], int) for k in ("rest", "arg") if k in position)
    elif not isinstance(position, dict):
        assert type(position) is int and position >= 0


def test_table_is_well_formed():
    table = json.loads(degrade.TABLE_PATH.read_text())
    assert len(table) >= 150
    required = {"static": {"cls", "name"}, "member": {"cls", "name"}, "new": {"cls"},
                "class": {"cls"}, "core": {"node"}}
    for operation, entry in table.items():
        assert set(entry) <= {"returns", "types", *LANGUAGES}, operation
        assert set(entry) & set(LANGUAGES), operation
        assert set(entry.get("types", ())) <= set(degrade.SUBJECTS), operation
        assert entry.get("returns", "any") in degrade.SUBJECTS, operation
        for language in LANGUAGES:
            for outer in entry.get(language, ()):
                for shape in shapes(outer):
                    assert shape["kind"] in degrade.SHAPE_KINDS
                    assert set(shape) <= degrade.SHAPE_FIELDS
                    names = {"cls", "name", "node"} & set(shape)
                    assert names == required.get(shape["kind"], {"name"}), operation
                    least, most = shape.get("arity", (0, None))
                    assert most is None or least <= most
                    for position in shape.get("args", ()):
                        check_position(position)
                    if shape["kind"] == "construct":
                        assert shape["name"] in ("for", "attempt") and "block" in shape
                    if shape["kind"] == "core":
                        assert KINDS[shape["node"]].DIALECT is None \
                            or language in KINDS[shape["node"]].NATIVE


@pytest.mark.parametrize("target", LANGUAGES)
def test_every_spelling_builds_a_valid_node(target):
    table = builtins()
    for operation in table.table:
        if table.spelling(operation, target) is None:
            continue
        b = Builder(target)
        call = b.emit(b.data("Call", [b.literal(n) for n in (3, 1, 2)], name="placeholder"))
        program = b.finish()
        node = program.nodes[call]
        program.nodes[call] = degrade._spell(program, node, operation, target, node.operands)
        assert validate(program) == [], operation
        assert lift(program, target, DebugEmitter(target))


def printed(key):
    return ":".join(key).replace("|", "\\|")


def test_ambiguous_keys_are_documented():
    text = NOTES.read_text()
    for language in LANGUAGES:
        for key, operations in builtins().ambiguous(language).items():
            row = f"| {language} | `{printed(key)}` | {', '.join(operations)} |"
            assert row in text, row


def convert(program, target):
    counts = tally(program, target)
    for node in program.nodes.values():
        node.origin = target
    program.origin = target
    assert validate(program) == []
    return counts


def shape_of(program, nid):
    node = program.nodes[nid]
    names = {k: node.attrs[k] for k in ("cls", "name") if node.attrs.get(k) is not None}
    return node.KIND, names, [n.attrs.get("value", n.KIND) for n in feeds(program, node)]


def test_strlen_round_trip():
    b = Builder("php")
    nid = b.emit(b.call("strlen", (b.literal("abc"),)))
    program = b.finish()
    assert convert(program, "js") == {"rewritten": 1, "unmapped": {}}
    assert shape_of(program, nid) == ("PropGet", {"name": "length"}, ["abc"])
    convert(program, "ruby")
    assert shape_of(program, nid) == ("MethodCall", {"name": "length"}, ["abc"])
    convert(program, "php")
    assert shape_of(program, nid) == ("Call", {"name": "strlen"}, ["abc"])


@pytest.mark.parametrize("style", ["static", "method"])
def test_floor_round_trip(style):
    b = Builder("js")
    value = b.literal(1.5)
    if style == "static":
        nid = b.static_call("Math", "floor", (value,))
    else:
        nid = b.data("MethodCall", (b.data("VarRef", scope="global", name="Math"), value),
                     name="floor")
    b.emit(nid)
    program = b.finish()
    assert convert(program, "php") == {"rewritten": 1, "unmapped": {}}
    assert shape_of(program, nid) == ("Call", {"name": "floor"}, [1.5])
    convert(program, "ruby")
    assert shape_of(program, nid) == ("MethodCall", {"name": "floor"}, [1.5])
    convert(program, "js")
    assert shape_of(program, nid) == ("StaticCall", {"cls": "Math", "name": "floor"}, [1.5])


def test_push_round_trip():
    b = Builder("ruby")
    b.bind("arr", b.data("ArrayLit"))
    nid = b.emit(b.data("MethodCall", (b.lookup("arr"), b.literal(4)), name="push"))
    program = b.finish()
    convert(program, "php")
    assert shape_of(program, nid) == ("Call", {"name": "array_push"}, ["ArrayLit", 4])
    convert(program, "js")
    assert shape_of(program, nid) == ("MethodCall", {"name": "push"}, ["ArrayLit", 4])


def test_argument_permutations():
    b = Builder("php")
    array = b.data("ArrayLit", (b.literal(1),))
    found = b.emit(b.call("in_array", (b.literal(7), array)))
    joined = b.emit(b.call("implode", (b.literal("-"), b.data("ArrayLit"))))
    alone = b.emit(b.call("implode", (b.data("ArrayLit"),)))
    program = b.finish()
    convert(program, "js")
    assert shape_of(program, found) == ("MethodCall", {"name": "includes"}, ["ArrayLit", 7])
    assert shape_of(program, joined) == ("MethodCall", {"name": "join"}, ["ArrayLit", "-"])
    convert(program, "php")
    assert shape_of(program, found) == ("Call", {"name": "in_array"}, [7, "ArrayLit"])
    assert shape_of(program, joined) == ("Call", {"name": "implode"}, ["-", "ArrayLit"])
    assert shape_of(program, alone) == ("Call", {"name": "implode"}, [",", "ArrayLit"])


def test_callbacks_move_in_and_out_of_blocks():
    b = Builder("js")
    fn = b.control("Closure", arrow=True)
    with b.body(fn):
        b.param(fn, "a")
        b.param(fn, "x")
    nid = b.emit(b.data("MethodCall", (b.data("ArrayLit"), fn, b.literal(0)), name="reduce"))
    program = b.finish()
    convert(program, "ruby")
    assert program.nodes[nid].attrs["block"]
    assert shape_of(program, nid) == ("MethodCall", {"name": "reduce"},
                                      ["ArrayLit", 0, "Closure"])
    convert(program, "php")
    assert not program.nodes[nid].attrs["block"]
    assert shape_of(program, nid) == ("Call", {"name": "array_reduce"},
                                      ["ArrayLit", "Closure", 0])


@pytest.mark.parametrize("value,name", [("abc", "strlen"), ([], "count"), (None, "count")])
def test_length_follows_the_receiver_type(value, name):
    b = Builder("js")
    source = b.data("ArrayLit") if value == [] else b.literal("abc") if value else b.call("f")
    b.bind("x", source)
    nid = b.emit(b.data("PropGet", (b.lookup("x"),), name="length"))
    program = b.finish()
    convert(program, "php")
    assert program.nodes[nid].attrs["name"] == name
    if value is None:
        assert feeds(program, program.nodes[nid])[0].KIND == "Convert"


def test_variadic_and_nested_spellings():
    b = Builder("js")
    top = b.emit(b.static_call("Math", "max", (b.literal(1), b.literal(2))))
    pi = b.emit(b.data("PropGet", (b.data("VarRef", scope="global", name="Math"),), name="PI"))
    program = b.finish()
    assert convert(program, "ruby") == {"rewritten": 2, "unmapped": {}}
    inner, = feeds(program, program.nodes[top])
    assert (inner.KIND, len(inner.operands)) == ("ArrayLit", 2)
    assert program.nodes[pi].attrs == {"scope": "constant", "name": "Math::PI"}


def test_user_definitions_are_left_alone():
    b = Builder("js")
    cls = b.control("Class", name="Stack")
    with b.body(cls, isolated=False):
        method = b.control("Method", (), (cls,), name="push")
        with b.body(method, isolated=False):
            this = b.data("VarRef", scope="self", name="this")
            inner = b.emit(b.data("MethodCall", (this, b.literal(1)), name="push"))
    outer = b.emit(b.data("MethodCall", (b.new("Stack"), b.literal(1)), name="push"))
    known = b.emit(b.data("MethodCall", (b.data("ArrayLit"), b.literal(1)), name="push"))
    program = b.finish()
    assert tally(program, "php") == {"rewritten": 1, "unmapped": {}}
    assert program.nodes[inner].KIND == program.nodes[outer].KIND == "MethodCall"
    assert program.nodes[known].attrs["name"] == "array_push"


def test_unmapped_names_are_counted():
    b = Builder("php")
    calls = [b.emit(b.call("no_such_function", (b.literal(n),))) for n in (4, 5)]
    calls.append(b.emit(b.call("no_such_function")))
    made = b.emit(b.new("NoSuchClass", (b.call("rand"),)))
    chained = b.emit(b.data("MethodCall", (b.literal(3), b.literal(4)), name="noSuchMethod"))
    held = b.emit(b.call("__assert", (b.data("VarRef", scope="constant",
                                                 name="NO_SUCH_CONSTANT"),)))
    program = b.finish()
    same = program.dumps()
    assert tally(program, "ruby") == {
        "rewritten": 1, "unmapped": {"new NoSuchClass": 1, "no_such_function": 3,
                                     ".noSuchMethod": 1, "NO_SUCH_CONSTANT": 1}}
    assert [shape_of(program, n)[2] for n in calls] == [[4], [5], []]
    assert program.nodes[made].attrs["cls"] == "Object"
    assert shape_of(program, chained) == ("Assign", {}, [3])
    assert feeds(program, program.nodes[held])[0].attrs["value"] == "NULL"
    seq, index = program.locate(made)
    assert program.nodes[seq.items[index - 1]].KIND == "Call"
    assert validate(program) == []
    untouched = Program.loads(same)
    assert tally(untouched, "php") == {"rewritten": 0, "unmapped": {}}


def test_exception_names():
    b = Builder("ruby")
    cls = b.control("Class", name="Mine", parent="StandardError")
    with b.body(cls):
        pass
    head = b.control("Try")
    with b.body(head):
        thrown = b.new("ArgumentError", (b.literal("no"),))
        b.jump("Throw", (thrown,))
    caught = b.control("Catch", (), (head,), types=["ArgumentError", "Mine", "Exception"])
    with b.body(caught):
        b.param(caught, "e", role="exception")
        text = b.emit(b.data("MethodCall", (b.lookup("e"),), name="message"))
    program = b.finish()
    adapt_builtins(program, "php")
    assert program.nodes[cls].attrs["parent"] == "Exception"
    assert program.nodes[thrown].attrs["cls"] == "InvalidArgumentException"
    assert program.nodes[caught].attrs["types"] == ["InvalidArgumentException", "Mine",
                                                    "Throwable"]
    assert program.nodes[text].attrs["name"] == "getMessage"


def test_php_by_reference_calls_store_back_into_properties():
    b = Builder("js")
    this = b.data("VarRef", scope="self", name="this")
    items = b.data("PropGet", (this,), name="items")
    nid = b.emit(b.data("MethodCall", (items, b.literal(1)), name="push"))
    program = b.finish()
    adapt_builtins(program, "php")
    seq, index = program.locate(nid)
    store = program.nodes[seq.items[index + 1]]
    assert (store.KIND, store.attrs["name"]) == ("PropSet", "items")
    assert feeds(program, store)[1].nid == items
    assert validate(program) == []


CHECKERS = {
    "php": ("php", "-r", """
foreach (json_decode(stream_get_contents(STDIN)) as [$kind, $cls, $name]) {
    $ok = match ($kind) {
        'call' => function_exists($name),
        'static' => method_exists($cls, $name),
        'constant' => defined($name),
        'new', 'class' => class_exists($cls) || interface_exists($cls),
        default => true,
    };
    if (!$ok) echo "$kind $cls $name\\n";
}
"""),
    "js": ("node", "-e", """
const hosts = ['', [], {}, 0, 1n, true, () => 1, /x/, new Map(), new Set(), [].values(),
    new Error('', { cause: 1 }), process.memoryUsage(), new Date(), new Uint8Array(1),
    new ArrayBuffer(1), new DataView(new ArrayBuffer(1)), Promise.resolve(), Symbol('x'),
    (function* () {})(), new WeakMap(), new WeakSet(), new WeakRef({}), /(?<x>y)/d.exec('y'),
    Object.getOwnPropertyDescriptor({ x: 1 }, 'x'), new Proxy({}, {}), new Intl.NumberFormat()];
const find = (cls) => cls.split('.').reduce((o, k) => o?.[k], globalThis);
for (const [kind, cls, name] of JSON.parse(require('fs').readFileSync(0, 'utf8'))) {
    const ok = {
        call: () => name === 'gc' || typeof globalThis[name] === 'function',
        static: () => typeof find(cls)?.[name] === 'function',
        member: () => find(cls)?.[name] !== undefined,
        global: () => name === 'arguments' || name in globalThis,
        new: () => typeof find(cls) === 'function',
        class: () => typeof find(cls) === 'function',
        method: () => name === 'gc' || hosts.some((h) => typeof h[name] === 'function'),
        prop: () => hosts.some((h) => name in Object(h)),
    }[kind]();
    if (!ok) console.log(kind, cls, name);
}
"""),
    "ruby": ("ruby", "-rjson", "-rset", "-e", """
hosts = ['', [], {}, 0, 0.5, proc {}, /x/, Set.new, nil, Object, [].each, RuntimeError.new, :a,
         Time.now, Thread.current, Fiber.new {}, Mutex.new, 1.method(:+), 'a'.match(/a/), Kernel,
         1r, 1i, Queue.new, Random.new, (1..2), Struct.new(:a).new(1), ObjectSpace::WeakMap.new,
         ''.dup, [].lazy, KeyError.new(receiver: 1, key: 2), NameError.new, StopIteration.new,
         Class.instance_method(:new), ENV, binding, Encoding::UTF_8, $stdout,
         TracePoint.new(:line) {}, Data.define(:x).new(x: 1)]
find = ->(cls) { Object.const_get(cls) rescue nil }
JSON.parse($stdin.read).each do |kind, cls, name|
  ok = case kind
       when 'call' then [Object.new, Class.new, self].any? { |h| h.respond_to?(name, true) }
       when 'static' then find.(cls).respond_to?(name)
       when 'constant' then !find.(name).nil?
       when 'global' then name.match?(/\\A\\$\\d\\z/) || global_variables.include?(name.to_sym)
       when 'new', 'class' then find.(cls).is_a?(Class)
       when 'method' then name == '()' || hosts.any? { |h| h.respond_to?(name) }
       else true
       end
  puts [kind, cls, name].join(' ') unless ok
end
"""),
}


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_spelling_exists_in_its_interpreter(language):
    wanted = []
    for entry in builtins().table.values():
        for outer in entry.get(language, ()):
            for shape in shapes(outer):
                if shape["kind"] not in ("core", "construct") and not outer.get("external") \
                        and shape.get("name") not in INTRINSICS \
                        and "*" not in (shape.get("cls"), (shape.get("name") or "")[-1:]):
                    wanted.append([shape["kind"], shape.get("cls"), shape.get("name")])
    result = subprocess.run(CHECKERS[language], input=json.dumps(wanted), text=True,
                            capture_output=True, timeout=60)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.parametrize("target", LANGUAGES)
@pytest.mark.parametrize("name", NAMES)
def test_prepared_fixtures_lift_to_real_source(name, target, tmp_path):
    if importlib.util.find_spec(f"lifting.{target}") is None:
        pytest.skip(f"lifting.{target} is not written yet")
    lifter = importlib.import_module(f"lifting.{target}")
    prepared = prepare(load(name), target, donors(), random.Random(4))
    extension, command = SYNTAX[target]
    path = tmp_path / f"case.{extension}"
    path.write_text(lifter.lift_program(prepared), encoding="utf-8", errors="surrogateescape")
    result = subprocess.run(command + [str(path)], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr


def test_library_is_required_once():
    b = Builder("js")
    text = b.static_call("JSON", "stringify", (b.data("ArrayLit"),))
    nid = b.emit(b.static_call("JSON", "parse", (text,)))
    program = b.finish()
    assert tally(program, "ruby") == {"rewritten": 2, "unmapped": {}}
    calls = [n for n in program.nodes.values() if n.KIND == "Call"]
    assert [c.attrs["name"] for c in calls] == ["require"]
    assert program.root.items == [calls[0].nid, nid]


def test_string_addition_becomes_concatenation():
    b = Builder("js")
    text = b.data("MethodCall", (b.call("f"),), name="trim")
    joined = b.emit(b.data("BinaryOp", (text, b.literal(1)), op="add"))
    unknown = b.emit(b.data("BinaryOp", (b.call("f"), b.literal(1)), op="add"))
    program = b.finish()
    adapt_builtins(program, "php")
    assert program.nodes[joined].attrs["op"] == "concat"
    assert program.nodes[unknown].attrs["op"] == "add"


def test_inherited_members_of_program_classes_are_mapped():
    b = Builder("php")
    cls = b.control("Class", name="Mine", parent="Exception")
    b.declare_class("Mine", cls)
    with b.body(cls):
        pass
    nid = b.emit(b.data("MethodCall", (b.new("Mine"),), name="getMessage"))
    program = b.finish()
    assert tally(program, "js") == {"rewritten": 2, "unmapped": {}}
    assert shape_of(program, nid) == ("PropGet", {"name": "message"}, ["New"])


EXTENSIONS = {"php": "php", "js": "js", "ruby": "rb"}
SHARED = [
    ("ruby", "3.times { |i| puts i }", "0 1 2"),
    ("ruby", "2.upto(4) { |i| puts i }", "2 3 4"),
    ("ruby", "4.downto(2) { |i| puts i }", "4 3 2"),
    ("ruby", "1.step(7, 3) { |i| puts i }", "1 4 7"),
    ("ruby", "puts 3.times.to_a.size", "3"),
    ("ruby", "[5, 6].each { |x| puts x }", "5 6"),
    ("ruby", "[5, 6].each_with_index { |x, i| puts x + i }", "5 7"),
    ("ruby", "puts [5, 6].map { |x| x + 1 }.sum", "13"),
    ("ruby", "puts [5, 6].select { |x| x > 5 }.size", "1"),
    ("ruby", "puts [5, 6].inject { |a, b| a + b }", "11"),
    ("ruby", "puts [5, 6].inject(1) { |a, b| a + b }", "12"),
    ("ruby", "puts 'ab'.send(:upcase)", "AB"),
    ("ruby", "puts [1, 2, 3, 4][1..2].size; puts 'abcd'[1...3]", "2 bc"),
    ("ruby", "puts [1, [2, 3]].flatten.size", "3"),
    ("ruby", "puts({ a: 1 }.key?(:b) ? 1 : 2)", "2"),
    ("ruby", "puts 5.respond_to?(:nope) ? 1 : 2", "2"),
    ("ruby", "a = [3, 1]; a << 2; puts a.sort.map { |x| x + 1 }.join('-')", "2-3-4"),
    ("ruby", "a = [3]; puts a.push(1).push(2).size", "3"),
    ("ruby", "s = 'ab'; puts s << 'c'", "abc"),
    ("ruby", "puts (1..4).to_a.size; puts (-1).times.to_a.size", "4 0"),
    ("ruby", "def g(x) = x * 2\nputs [1, 2].map(&method(:g)).sum", "6"),
    ("ruby", "x = NoSuchClass.new(1); puts 9", "9"),
    ("ruby", "class A < NoSuchClass; end; A.new; puts 9", "9"),
    ("ruby", "begin; raise KeyError, 'q'; rescue NoSuch, KeyError => e; puts e.message; end", "q"),
    ("js", "const o = {}; Object.defineProperty(o, 'a', { value: 4 }); console.log(o.a);", "4"),
    ("js", "const o = Object.defineProperty({}, 'a', { value: 4 }); console.log(o.a);", "4"),
    ("js", "console.log(Array.prototype.map.call([1, 2], x => x + 1).length);", "2"),
    ("js", "console.log(['1', '2'].map(Number).length);", "2"),
    ("js", "console.log([1, 4].map(Math.sqrt).length);", "2"),
    ("js", "class W { method() { return 7; } } console.log(new W().method());", "7"),
    ("js", "new NoSuchClass(1); noSuchFunction(2); console.log(9);", "9"),
    ("php", "<?php echo implode(',', array_map('strtoupper', ['a', 'b']));", "A,B"),
    ("php", "<?php function f($x) { return $x + 1; } echo implode(',', array_map('f', [1, 2]));",
     "2,3"),
    ("php", "<?php define('AB', 7); echo AB;", "7"),
    ("php", "<?php echo array_search(3, [1, 3]);", "1"),
    ("php", "<?php echo no_such_function(5), NoSuchClass::make(6);", "56"),
]


@pytest.mark.parametrize("origin,source,expected", SHARED)
def test_translated_programs_print_the_same(origin, source, expected, tmp_path):
    path = tmp_path / f"source.{EXTENSIONS[origin]}"
    path.write_text(source, encoding="utf-8")
    program = importlib.import_module(f"translation.{origin}").translate(str(path))
    for target in LANGUAGES:
        if target == origin:
            continue
        lifted = tmp_path / f"case.{EXTENSIONS[target]}"
        text = importlib.import_module(f"lifting.{target}").lift_program(prepare(program, target))
        lifted.write_text(text, encoding="utf-8")
        command = {"php": ["php", "-d", "error_reporting=0"], "js": ["node"], "ruby": ["ruby"]}
        result = subprocess.run(command[target] + [str(lifted)], capture_output=True, text=True,
                                timeout=60)
        assert (target, result.returncode, result.stdout.split()) == (target, 0, expected.split())


def test_loops_need_a_listed_call_and_a_known_block():
    b = Builder("ruby")
    head = b.control("Block")
    with b.body(head):
        b.param(head, "i")
    call = b.data("MethodCall", (b.literal(3), head), name="times", block=True)
    b.emit(b.data("Print", (call,), newline=True))
    program = b.finish()
    adapt_builtins(program, "js")
    assert not any(n.KIND == "For" for n in program.nodes.values())
    assert validate(program) == []


def test_harness_names_are_read_but_never_written():
    table = builtins()
    assert table.harness("ruby", "method", "should")
    assert table.harness("js", "new", "Test262Error")
    assert not table.harness("js", "call", "parseInt")
    for operation in table.table:
        for target in LANGUAGES:
            shape = table.spelling(operation, target)
            assert shape is None or not shape.get("external")


def test_wildcards_stand_for_families_of_names():
    table = builtins()
    for language, key in (("php", ("constant", "E_USER_NOTICE")),
                          ("js", ("member", "Whatever", "prototype"))):
        assert table.candidates(language, key)
    assert not table.candidates("php", ("constant", "NO_SUCH_CONSTANT"))


@pytest.mark.parametrize("target,node", [
    ("js", ("New", {"cls": "Test262Error"})), ("ruby", ("MethodCall", {"name": "should"})),
    ("js", ("VarRef", {"scope": "global", "name": "testLoopCount"})),
    ("php", ("VarRef", {"scope": "constant", "name": "MAX_32Bit"}))])
def test_donors_with_undefined_names_are_skipped(target, node):
    kind, attrs = node
    b = Builder(target)
    operands = (b.literal(1),) if kind == "MethodCall" else ()
    nid = b.emit(b.data(kind, operands, **attrs))
    known = b.emit(b.data("ArrayLit", (b.literal(2),)))
    found = {n for n, _ in degrade._donors(b.finish(), target, "data")}
    assert nid not in found and known in found


def test_coverage_report(tmp_path, capsys):
    for name in ("literals", "calls") if "calls" in NAMES else NAMES[:2]:
        program = load(name)
        folder = tmp_path / program.origin
        folder.mkdir(exist_ok=True)
        program.save(folder / f"{name}.json")
    degrade.main(["--coverage", str(tmp_path), "--sample", "5"])
    text = capsys.readouterr().out
    assert text.startswith("| origin | target | rewritten |")
    assert all(line.count("|") == 8 for line in text.splitlines()[:2])

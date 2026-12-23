import os
import sys

from nodes.program import Program
from translation.builder import Builder

FIXTURES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "fixtures", "ir")
MAKERS = {}


def fixture(maker):
    MAKERS[maker.__name__] = maker
    return maker


def show(b, *nids):
    return b.emit(b.data("Print", nids, newline=True))


def binary(b, op, left, right):
    return b.data("BinaryOp", (left, right), op=op)


@fixture
def literals():
    b = Builder("js")
    values = (0, -7, 2 ** 63 - 1, 1.5, -0.0, float("inf"), float("nan"), "text\n\"q\" $x #{y}",
              "caf\u00e9 \u2603", b"\x00\xff", True, False, None)
    show(b, *(b.literal(v) for v in values))
    show(b, b.data("Literal", type="bigint", value=2 ** 80))
    for token in ("INT_MAX", "INT_MIN", "FLOAT_MAX", "FLOAT_EPSILON", "NEG_INF", "EMPTY_STR",
                  "HUGE_STR", "EMPTY_ARRAY"):
        b.bind(token.lower(), b.special(token))
    return b.finish()


@fixture
def operators():
    b = Builder("php")
    b.bind("a", b.literal(12))
    b.bind("b", b.literal(5))
    for op in ("add", "sub", "mul", "div", "mod", "pow", "concat", "eq", "ne", "strict_eq",
               "strict_ne", "lt", "le", "gt", "ge", "cmp", "and", "or", "xor", "bit_and",
               "bit_or", "bit_xor", "shl", "shr", "ushr", "coalesce"):
        show(b, binary(b, op, b.lookup("a"), b.lookup("b")))
    for op in ("not", "bit_not", "neg", "pos"):
        show(b, b.data("UnaryOp", (b.lookup("a"),), op=op))
    for op in ("pre_inc", "pre_dec", "post_inc", "post_dec"):
        show(b, b.data("UpdateOp", (b.lookup("a"),), op=op))
    show(b, b.data("Ternary", (b.lookup("a"), b.literal("yes"), b.literal("no"))))
    for to in ("int", "float", "str", "bool", "array", "object"):
        show(b, b.data("Convert", (b.lookup("a"),), to=to))
    return b.finish()


@fixture
def arrays_and_maps():
    b = Builder("php")
    b.bind("list", b.data("ArrayLit", [b.literal(v) for v in (3, 1, 2)]))
    b.bind("map", b.data("MapLit", [b.literal(v) for v in ("a", 1, "b", 2)]))
    b.emit(b.data("IndexStore", (b.lookup("list"), b.literal(9), b.literal(0))))
    b.emit(b.data("IndexStore", (b.lookup("list"), b.literal(4)), append=True))
    b.emit(b.data("IndexStore", (b.lookup("map"), b.literal(5), b.literal("a")), op="add"))
    b.emit(b.data("IndexStore", (b.lookup("map"), b.literal(7), b.literal("c"), b.literal("d"))))
    b.bind("wide", b.data("ArrayLit", (b.data("Spread", (b.lookup("list"),)), b.literal(0))))
    b.emit(b.data("Unset", (b.lookup("map"), b.literal("b"))))
    show(b, b.data("Index", (b.lookup("wide"), b.literal(1))))
    b.emit(b.data("Unset", (b.lookup("list"),)))
    return b.finish()


@fixture
def destructure():
    b = Builder("js")
    b.bind("pair", b.data("ArrayLit", [b.literal(v) for v in (1, 2, 3, 4)]))
    for name in ("x", "y", "rest"):
        b.declare(name)
    b.emit(b.data("Destructure", [b.lookup(n) for n in ("pair", "x", "y", "rest")],
                  keys=[0, 1], rest=True))
    b.emit(b.data("Destructure", [b.lookup(n) for n in ("pair", "y", "x")], keys=[0, 1]))
    show(b, b.lookup("x"), b.lookup("y"), b.lookup("rest"))
    return b.finish()


@fixture
def interpolation():
    b = Builder("ruby")
    b.bind("name", b.literal("world"))
    text = b.data("StrInterp", (b.lookup("name"), b.literal(3)), parts=["hello ", None, " x", None])
    show(b, text)
    return b.finish()


@fixture
def reassign_straight():
    b = Builder("php")
    b.bind("x", b.literal(1))
    b.bind("y", b.lookup("x"))
    b.bind("x", b.data("Assign", (b.literal(4), b.lookup("x")), op="add"))
    b.bind("x", b.literal("now a string"))
    show(b, b.lookup("x"), b.lookup("y"))
    return b.finish()


@fixture
def reassign_in_branch():
    b = Builder("php")
    b.bind("x", b.literal(1))
    head = b.control("If", (binary(b, "gt", b.lookup("x"), b.literal(0)),))
    with b.body(head):
        b.bind("x", b.literal(2))
        b.bind("fresh", b.literal("only here"))
    middle = b.control("ElseIf", (), (head,))
    with b.body(middle):
        with b.body(middle, role="cond"):
            cond = binary(b, "lt", b.lookup("x"), b.literal(-5))
        b.set_operands(middle, (cond,))
        b.bind("x", b.literal(3))
    with b.body(b.control("Else", (), (head,))):
        b.bind("x", b.literal(4))
    show(b, b.lookup("x"), b.lookup("fresh"))
    return b.finish()


def counted_while(b, name, limit, fill):
    b.bind(name, b.literal(0))
    head = b.control("While")
    with b.body(head):
        with b.body(head, role="cond"):
            cond = binary(b, "lt", b.lookup(name), b.literal(limit))
        b.set_operands(head, (cond,))
        fill()
        b.emit(b.data("UpdateOp", (b.lookup(name),), op="post_inc"))
    return head


@fixture
def reassign_in_loop():
    b = Builder("js")
    b.bind("total", b.literal(0))

    def fill():
        b.bind("total", b.data("Assign", (b.lookup("i"), b.lookup("total")), op="add"))
        b.bind("last", b.lookup("total"))

    counted_while(b, "i", 10, fill)
    show(b, b.lookup("total"), b.lookup("last"))
    return b.finish()


@fixture
def for_loop():
    b = Builder("js")
    b.bind("sum", b.literal(0))
    head = b.control("For")
    with b.body(head):
        with b.body(head, role="init"):
            b.bind("i", b.literal(0))
        with b.body(head, role="cond"):
            cond = binary(b, "lt", b.lookup("i"), b.literal(20))
        b.set_operands(head, (cond,))
        with b.body(head, role="step"):
            b.emit(b.data("UpdateOp", (b.lookup("i"),), op="post_inc"))
        odd = binary(b, "mod", b.lookup("i"), b.literal(2))
        with b.body(b.control("If", (odd,))):
            b.jump("Continue")
        b.bind("sum", b.data("Assign", (b.lookup("i"), b.lookup("sum")), op="add"))
    show(b, b.lookup("sum"))
    return b.finish()


@fixture
def for_compound_step():
    b = Builder("php")
    head = b.control("For")
    with b.body(head):
        with b.body(head, role="init"):
            b.bind("i", b.literal(0))
        with b.body(head, role="cond"):
            cond = binary(b, "lt", b.lookup("i"), b.literal(6))
        b.set_operands(head, (cond,))
        with b.body(head, role="step"):
            b.bind("i", b.data("Assign", (b.literal(2), b.lookup("i")), op="add"))
        show(b, b.lookup("i"))
    return b.finish()


@fixture
def loop_statement_condition():
    b = Builder("ruby")
    b.bind("queue", b.data("ArrayLit", [b.literal(v) for v in (1, 2, 3)]))
    b.declare("item")
    head = b.control("While")
    with b.body(head):
        with b.body(head, role="cond"):
            b.bind("item", b.data("MethodCall", (b.lookup("queue"),), name="shift"))
            test = b.short_circuit("and", b.lookup("item"),
                                   lambda: binary(b, "lt", b.lookup("item"), b.literal(3)))
        b.set_operands(head, (test,))
        show(b, b.lookup("item"))
    return b.finish()


@fixture
def do_while():
    b = Builder("js")
    b.bind("n", b.literal(5))
    head = b.control("DoWhile")
    with b.body(head):
        b.bind("n", b.data("Assign", (b.literal(1), b.lookup("n")), op="sub"))
        with b.body(head, role="cond"):
            cond = binary(b, "gt", b.lookup("n"), b.literal(0))
        b.set_operands(head, (cond,))
    show(b, b.lookup("n"))
    return b.finish()


@fixture
def foreach_nested():
    b = Builder("php")
    b.bind("rows", b.data("MapLit", [
        b.literal("a"), b.data("ArrayLit", (b.literal(1), b.literal(2))),
        b.literal("b"), b.data("ArrayLit", (b.literal(3),))]))
    outer = b.control("ForEach", (b.lookup("rows"),))
    with b.body(outer):
        b.param(outer, "k", role="key")
        b.param(outer, "row", role="value")
        inner = b.control("ForEach", (b.lookup("row"),), by_ref=True)
        with b.body(inner):
            b.param(inner, "cell", role="value")
            with b.body(b.control("If", (binary(b, "eq", b.lookup("cell"), b.literal(2)),))):
                b.jump("Continue", level=2)
            b.bind("cell", b.data("Assign", (b.literal(1), b.lookup("cell")), op="add"))
        show(b, b.lookup("k"), b.lookup("cell"))
    return b.finish()


@fixture
def switch_case():
    b = Builder("js")
    b.bind("v", b.literal("b"))
    head = b.control("Switch", (b.lookup("v"),))
    with b.body(head):
        for text in ("a", "b"):
            with b.body(b.control("Case", (b.literal(text),), (head,))):
                show(b, b.literal(text))
                if text == "b":
                    b.jump("Break")
        with b.body(b.control("Default", (), (head,))):
            show(b, b.literal("none"))
    return b.finish()


@fixture
def function_call():
    b = Builder("php")
    fact = b.control("Func", name="fact")
    b.declare_func("fact", fact)
    with b.body(fact):
        b.param(fact, "n", default=b.literal(5))
        base = binary(b, "le", b.lookup("n"), b.literal(1))

        def again():
            less = binary(b, "sub", b.lookup("n"), b.literal(1))
            return binary(b, "mul", b.lookup("n"), b.call("fact", (less,)))

        b.jump("Return", (b.select(base, lambda: b.literal(1), again),))
    b.bind("r", b.call("fact", (b.literal(6),)))
    b.emit(b.call("__assert", (b.lookup("r"), b.literal(720))))
    show(b, b.call("strlen", (b.literal("builtin"),)))
    return b.finish()


@fixture
def forward_and_nested_functions():
    b = Builder("js")
    late = b.control("Func", name="late")
    b.declare_func("late", late)
    b.declare("shared")
    show(b, b.call("late", (b.literal(1),)))
    b.bind("shared", b.literal(10))
    with b.body(late, isolated=False):
        b.param(late, "x")
        b.param(late, "more", role="rest")
        inner = b.control("Func", name="inner")
        b.declare_func("inner", inner)
        with b.body(inner, isolated=False):
            b.jump("Return", (binary(b, "add", b.lookup("x"), b.lookup("shared")),))
        b.jump("Return", (b.call("inner"),))
    items = b.data("ArrayLit", (b.literal(1), b.literal(2)))
    show(b, b.data("MethodCall", (items, late), name="map"))
    show(b, b.call("late", (b.data("Spread", (items,)),)))
    return b.finish()


@fixture
def class_and_object():
    b = Builder("php")
    base = b.control("Class", name="Base")
    b.declare_class("Base", base)
    with b.body(base):
        hello = b.control("Method", (), (base,), name="hello", static=True)
        with b.body(hello):
            b.jump("Return", (b.literal("hi"),))
    head = b.control("Class", (b.literal(0), b.literal(8)), (base,), name="Counter", parent="Base",
                     props=[
                         {"name": "n", "member": "instance", "visibility": "public", "default": 0},
                         {"name": "STEP", "member": "const", "visibility": "public", "default": 1},
                         {"name": "log", "member": "static", "visibility": "private",
                          "default": None}])
    b.declare_class("Counter", head)
    with b.body(head):
        init = b.control("Method", (), (head,), name="__constructor", role="constructor")
        with b.body(init):
            b.param(init, "start", default=b.literal(1))
            me = b.data("VarRef", scope="self", name="self")
            b.emit(b.data("PropSet", (me, b.lookup("start")), name="n"))
        bump = b.control("Method", (), (head,), name="bump")
        with b.body(bump):
            me = b.data("VarRef", scope="self", name="self")
            b.emit(b.data("PropSet", (me, b.literal(2)), name="n", op="add"))
            b.jump("Return", (b.data("PropGet", (me,), name="n"),))
    b.bind("c", b.new("Counter", (b.literal(3),)))
    show(b, b.data("MethodCall", (b.lookup("c"),), name="bump"))
    show(b, b.data("PropGet", (head,), name="STEP", member="const"))
    show(b, b.data("PropGet", (b.lookup("c"), b.literal("n"))))
    show(b, b.static_call("Base", "hello"))
    show(b, b.call("__instanceof", (b.lookup("c"), base)))
    return b.finish()


@fixture
def try_catch_finally():
    b = Builder("php")
    head = b.control("Try")
    with b.body(head):
        b.jump("Throw", (b.new("Exception", (b.literal("boom"),)),))
    caught = b.control("Catch", (), (head,), types=["Exception"])
    with b.body(caught):
        b.param(caught, "e", role="exception")
        show(b, b.data("MethodCall", (b.lookup("e"),), name="getMessage"))
    other = b.control("Catch", (), (head,), types=["TypeError", "ValueError"])
    with b.body(other):
        b.param(other, "e", role="exception")
        b.jump("Throw", (b.lookup("e"),))
    with b.body(b.control("Finally", (), (head,))):
        show(b, b.literal("done"))
    return b.finish()


@fixture
def closure_capture():
    b = Builder("js")
    b.bind("count", b.literal(0))
    b.declare("again")
    head = b.control("Closure", arrow=True)
    with b.body(head):
        b.param(head, "by")
        b.bind("count", b.data("Assign", (b.lookup("by"), b.lookup("count")), op="add"))
        small = binary(b, "lt", b.lookup("count"), b.literal(5))
        with b.body(b.control("If", (small,))):
            b.emit(b.data("Call", (b.lookup("again"), b.lookup("by")), dynamic=True))
        b.jump("Return", (b.lookup("count"),))
    b.bind("again", head)
    show(b, b.data("Call", (b.lookup("again"), b.literal(2)), dynamic=True))
    show(b, b.lookup("count"))
    return b.finish()


@fixture
def function_updates_captured():
    b = Builder("js")
    b.bind("n", b.literal(0))
    func = b.control("Func", name="f")
    b.declare_func("f", func)
    with b.body(func, isolated=False):
        reader = b.control("Closure", arrow=True)
        with b.body(reader):
            b.jump("Return", (b.lookup("n"),))
        b.bind("g", reader)
        b.bind("n", b.literal(5))
        b.jump("Return", (b.data("Call", (b.lookup("g"),), dynamic=True),))
    b.emit(b.call("f"))
    show(b, b.lookup("n"))
    return b.finish()


def block_updates_captured():
    b = Builder("ruby")
    b.bind("c", b.literal(0))
    block = b.control("Block")
    with b.body(block):
        b.bind("c", b.data("Assign", (b.literal(1), b.lookup("c")), op="add"))
        show(b, b.lookup("c"))
    b.emit(b.data("MethodCall", (b.literal(3), block), name="times", block=True))
    return b.finish()


@fixture
def closure_value_capture():
    b = Builder("php")
    b.bind("x", b.literal(1))
    b.bind("y", b.literal(2))
    head = b.control("Closure")
    with b.body(head, lexical=False):
        b.capture("x")
        b.capture("y", by_ref=True)
        b.bind("x", b.data("Assign", (b.literal(5), b.lookup("x")), op="add"))
        b.bind("y", b.lookup("x"))
        b.jump("Return", (b.lookup("x"),))
    b.bind("f", head)
    show(b, b.data("Call", (b.lookup("f"),), dynamic=True), b.lookup("x"), b.lookup("y"))
    return b.finish()


@fixture
def nested_control():
    b = Builder("php")
    b.bind("out", b.data("ArrayLit"))

    def middle():
        head = b.control("Try")
        with b.body(head):
            choice = b.control("Switch", (binary(b, "mod", b.lookup("i"), b.literal(3)),))
            with b.body(choice):
                with b.body(b.control("Case", (b.literal(0),), (choice,))):
                    b.jump("Continue", level=2)
                with b.body(b.control("Default", (), (choice,))):
                    b.emit(b.data("IndexStore", (b.lookup("out"), b.lookup("i")), append=True))
        caught = b.control("Catch", (), (head,))
        with b.body(caught):
            b.param(caught, "e", role="exception")
            b.jump("Break")

    def outer():
        b.emit(b.data("UpdateOp", (b.lookup("i"),), op="pre_inc"))
        middle()

    counted_while(b, "i", 9, outer)
    show(b, b.lookup("out"))
    return b.finish()


@fixture
def php_dialect():
    b = Builder("php")
    b.bind("a", b.data("MapLit", (b.literal("k"), b.literal(1))))
    b.bind("r", b.data("RefAssign", (b.lookup("a"),)))
    b.emit(b.data("IndexStore", (b.lookup("r"), b.literal(2), b.literal("k"))))
    entry = b.data("Index", (b.lookup("a"), b.literal("zz")))
    show(b, b.data("ErrorSuppress", (entry,)))
    show(b, b.data("Isset", (b.data("Index", (b.lookup("a"), b.literal("k"))),)))
    show(b, b.data("Isset", (b.lookup("a"), b.lookup("r"), b.literal(0))))
    show(b, b.data("Empty", (b.lookup("a"),)))
    show(b, b.data("MagicConst", name="__FILE__"))
    show(b, b.data("Superglobal", name="_SERVER"))
    b.emit(b.data("VarVar", (b.literal("dyn"), b.literal(5))))
    show(b, b.data("VarVar", (b.literal("dyn"),)))
    b.opaque("declare(ticks=1);")
    show(b, b.opaque("$a <=> [1]", uses=("a",), is_expr=True))
    return b.finish()


@fixture
def generators():
    b = Builder("php")
    gen = b.control("Func", name="gen", generator=True)
    b.declare_func("gen", gen)
    with b.body(gen):
        b.bind("sent", b.data("GenYield", (b.literal(1),)))
        b.emit(b.data("GenYield", (b.lookup("sent"), b.literal("key"))))
        b.emit(b.data("GenYield", (b.data("ArrayLit", (b.literal(2),)),), delegate=True))
    head = b.control("ForEach", (b.call("gen"),))
    with b.body(head):
        b.param(head, "v", role="value")
        show(b, b.lookup("v"))
    return b.finish()


@fixture
def js_dialect():
    b = Builder("js")
    hot = b.control("Func", name="hot")
    b.declare_func("hot", hot)
    with b.body(hot, isolated=False):
        b.param(hot, "a")
        b.param(hot, "b")
        b.jump("Return", (binary(b, "add", b.lookup("a"), b.lookup("b")),))
    b.emit(b.data("NativeHint", (hot,), name="PrepareFunctionForOptimization"))
    b.emit(b.call("hot", (b.literal(1), b.literal(2))))
    b.emit(b.data("NativeHint", (hot,), name="OptimizeFunctionOnNextCall"))
    show(b, b.call("hot", (b.literal(1), b.literal(1.5))))
    show(b, b.data("TypeOf", (b.literal(1),)))
    match = b.data("RegexLit", pattern="a/b+\\/", flags="gi")
    show(b, b.data("MethodCall", (match, b.literal("a/bb/")), name="test"))
    show(b, b.data("PropGet", (b.data("VarRef", scope="global", name="Math"),), name="PI"))
    run = b.control("Func", name="run", **{"async": True})
    b.declare_func("run", run)
    with b.body(run, isolated=False):
        b.jump("Return", (b.data("Await", (b.literal(7),)),))
    b.emit(b.call("run"))
    b.opaque("class P { #x = 1; }")
    return b.finish()


@fixture
def labeled_jumps():
    b = Builder("js")

    def inner():
        def deepest():
            test = binary(b, "eq", b.lookup("j"), b.literal(2))
            head = b.control("If", (test,))
            with b.body(head):
                b.jump("LabeledJump", jump="continue", level=2)
            with b.body(b.control("Else", (), (head,))):
                with b.body(b.control("If", (binary(b, "gt", b.lookup("i"), b.literal(3)),))):
                    b.jump("LabeledJump", jump="break", level=2)

        b.emit(b.data("UpdateOp", (b.lookup("i"),), op="post_inc"))
        counted_while(b, "j", 4, deepest)

    counted_while(b, "i", 6, inner)
    show(b, b.lookup("i"), b.lookup("j"))
    return b.finish()


@fixture
def ruby_dialect():
    b = Builder("ruby")
    b.bind("sum", b.literal(0))
    span = b.data("Range", (b.literal(1), b.literal(4)))
    block = b.control("Block")
    with b.body(block):
        b.param(block, "x")
        with b.body(b.control("If", (binary(b, "eq", b.lookup("x"), b.literal(2)),))):
            b.jump("Continue", (b.literal(0),))
        b.bind("sum", b.data("Assign", (b.lookup("x"), b.lookup("sum")), op="add"))
    b.bind("mapped", b.data("MethodCall", (span, block), name="each", block=True))
    twice = b.control("Func", name="twice")
    b.declare_func("twice", twice)
    with b.body(twice):
        b.emit(b.data("BlockYield", (b.literal(1),)))
        b.jump("Return", (b.data("BlockYield", (b.literal(2),)),))
    other = b.control("Block")
    with b.body(other):
        b.param(other, "x")
        b.jump("Continue", (binary(b, "mul", b.lookup("x"), b.lookup("sum")),))
    show(b, b.call("twice", (other,), block=True))
    show(b, b.data("Symbol", name="ok?"))
    show(b, b.data("RegexLit", pattern="^a.*z$", flags="m"))
    show(b, b.data("Range", (b.literal("a"), b.literal("f")), exclusive=True))
    b.opaque("BEGIN { }")
    return b.finish()


@fixture
def ruby_retry_redo():
    b = Builder("ruby")
    b.bind("tries", b.literal(0))

    def fill():
        head = b.control("Try")
        with b.body(head):
            b.emit(b.data("UpdateOp", (b.lookup("tries"),), op="pre_inc"))
            with b.body(b.control("If", (binary(b, "lt", b.lookup("tries"), b.literal(3)),))):
                b.jump("Throw", (b.new("StandardError", (b.literal("again"),)),))
        caught = b.control("Catch", (), (head,), types=["StandardError"])
        with b.body(caught):
            b.param(caught, "e", role="exception")
            b.jump("Retry")
        with b.body(b.control("If", (binary(b, "eq", b.lookup("tries"), b.literal(4)),))):
            b.jump("Redo")

    counted_while(b, "i", 3, fill)
    show(b, b.lookup("tries"))
    return b.finish()


@fixture
def keyword_and_dynamic():
    b = Builder("ruby")
    area = b.control("Func", name="area")
    b.declare_func("area", area)
    with b.body(area):
        b.param(area, "w", role="keyword")
        b.param(area, "h", default=b.literal(2), role="keyword")
        b.jump("Return", (binary(b, "mul", b.lookup("w"), b.lookup("h")),))
    show(b, b.call("area", (b.literal(3), b.literal(4)), arg_names=["w", "h"]))
    klass = b.control("Class", name="Point")
    b.declare_class("Point", klass)
    with b.body(klass):
        pass
    b.bind("k", klass)
    b.bind("p", b.data("New", (b.lookup("k"),), dynamic=True))
    b.bind("q", b.call("__clone", (b.lookup("p"),)))
    b.emit(b.data("Unset", (b.lookup("q"),), name="x"))
    return b.finish()


def slot_of(program, kind, index=0):
    nid = next(n for n in sorted(program.nodes) if program.nodes[n].KIND == kind)
    return program.nodes[nid].operands[index]


@fixture
def spliced_cross_origin():
    target = reassign_in_loop()
    jumps = target.absorb(labeled_jumps())
    blocks = target.absorb(ruby_dialect())
    target.attach(jumps["root"], target.root, 1)
    summed = next(old for old, node in sorted(ruby_dialect().nodes.items())
                  if node.KIND == "MethodCall")
    slot = slot_of(target, "Assign")
    target.slots[slot] = blocks["nodes"][summed]
    target.prune()
    return target


@fixture
def spliced_out_of_scope():
    target = function_call()
    closures = target.absorb(closure_capture())
    donor = closure_capture()
    call = next(old for old, node in sorted(donor.nodes.items())
                if node.KIND == "Call" and donor.locate(old) is None)
    fact = next(n for n in sorted(target.nodes) if target.nodes[n].KIND == "BinaryOp")
    target.slots[target.nodes[fact].operands[1]] = closures["nodes"][call]
    target.prune()
    return target


def build_all():
    programs = {}
    for name, maker in MAKERS.items():
        program = maker()
        if not isinstance(program, Program):
            raise TypeError(name)
        programs[name] = program
    return programs


def main():
    os.makedirs(FIXTURES, exist_ok=True)
    programs = build_all()
    for name, program in programs.items():
        program.save(os.path.join(FIXTURES, f"{name}.json"), indent=1)
    print(f"wrote {len(programs)} fixtures")
    return 0


if __name__ == "__main__":
    sys.exit(main())

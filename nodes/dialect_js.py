from nodes.base import Attr, DataNode, DialectNode, JumpNode, Operand
from nodes.program import Seq

WARMUP = 200


class JsNode(DialectNode):
    DIALECT = "js"
    NATIVE = frozenset(("js",))


class Await(JsNode, DataNode):
    KIND = "Await"
    OPERANDS = (Operand("value"),)
    NEEDS = "async"
    DEGRADES = "Assign copying the operand"

    def to_core(self, target, program):
        return [self.core("Assign", self.operands)]


class TypeOf(JsNode, DataNode):
    KIND = "TypeOf"
    OPERANDS = (Operand("value"),)
    DEGRADES = "none"


class RegexLit(JsNode, DataNode):
    KIND = "RegexLit"
    NATIVE = frozenset(("js", "ruby"))
    ATTRS = {"pattern": Attr("str"), "flags": Attr("str", "")}
    DEGRADES = "native in js and ruby; for php a str Literal /pattern/flags"

    def to_core(self, target, program):
        text = []
        escaped = False
        for char in self.attrs["pattern"]:
            if char == "/" and not escaped:
                text.append("\\")
            text.append(char)
            escaped = char == "\\" and not escaped
        flags = "".join(f for f in self.attrs["flags"] if f in "imsux")
        return [self.core("Literal", type="str", value=f"/{''.join(text)}/{flags}")]


class NativeHint(JsNode, DataNode):
    KIND = "NativeHint"
    OPERANDS = (Operand("function"), Operand("args", variadic=True))
    ATTRS = {"name": Attr("str")}
    DEGRADES = (f"names starting with Optimize: NULL Literal plus a For calling the function "
                f"{WARMUP} times inside Try/Catch; other names: NULL Literal")

    def _call_args(self, program, func):
        wanted = 0
        if func.CATEGORY == "control":
            wanted = sum(1 for n in program.nodes.values()
                         if n.KIND == "Param" and n.structural == [func.nid]
                         and n.attrs["role"] == "positional")
        found = []
        for nid in sorted(program.nodes):
            node = program.nodes[nid]
            if node.KIND != "Call":
                continue
            feeds = [program.slots[s] for s in node.operands]
            if node.attrs["dynamic"]:
                if not feeds or feeds[0] != func.nid:
                    continue
                feeds = feeds[1:]
            elif node.structural != [func.nid]:
                continue
            if all(program.nodes[f].KIND == "Literal" for f in feeds):
                found = [dict(program.nodes[f].attrs) for f in feeds]
                break
        null = {"type": "special", "value": "NULL"}
        return found + [null] * (wanted - len(found))

    def to_core(self, target, program):
        result = self.core("Literal", type="special", value="NULL")
        func = program.nodes[program.slots[self.operands[0]]]
        if not self.attrs["name"].startswith("Optimize"):
            return [result]

        def make(kind, feeds=(), structural=(), **attrs):
            slots = [program.new_slot(f) for f in feeds]
            return program.new_node(kind, origin=self.origin, operands=slots,
                                    structural=structural, attrs=attrs).nid

        counter = make("Literal", type="int", value=0)
        limit = make("Literal", type="int", value=WARMUP)
        test = make("BinaryOp", (counter, limit), op="lt")
        step = make("UpdateOp", (counter,), op="post_inc")
        args = [make("Literal", **a) for a in self._call_args(program, func)]
        if func.KIND == "Func":
            call = make("Call", args, (func.nid,), name=func.attrs["name"])
        else:
            call = make("Call", [func.nid] + args, dynamic=True)
        loop = make("For", (test,))
        attempt = make("Try")
        handler = make("Catch", (), (attempt,))
        caught = make("Param", (), (handler,), role="exception")
        body = Seq(loop, [
            Seq(loop, [counter], role="init"),
            Seq(loop, [test], role="cond"),
            Seq(loop, [step], role="step"),
            Seq(attempt, [call], role="body"),
            Seq(handler, [caught], role="body"),
        ], role="body")
        return [result, body]


class LabeledJump(JsNode, JumpNode):
    KIND = "LabeledJump"
    ATTRS = {"jump": Attr("str", choices=("break", "continue")), "level": Attr("int", 1)}
    NEEDS = "breakable"
    DEGRADES = "Break or Continue with the same level"

    def check(self):
        return [] if self.attrs["level"] >= 1 else ["level must be at least 1"]

    def to_core(self, target, program):
        kind = "Break" if self.attrs["jump"] == "break" else "Continue"
        return [self.core(kind, level=self.attrs["level"])]

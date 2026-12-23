from nodes.base import INT_BOUND, Attr, ControlNode, DataNode, JumpNode, Link, Operand
from nodes.ops import BINARY, COMPOUND, SPECIALS, UNARY, UPDATE

ARGS = Operand("args", variadic=True)
MEMBERS = ("instance", "static", "const")
VISIBILITIES = ("public", "protected", "private")
FUNCTION_KINDS = ("Func", "Closure", "Method", "Block")
PARAM_ROLES = ("positional", "rest", "keyword", "keyword_rest", "block", "key", "value", "exception")
CALL_ATTRS = {
    "block": Attr("bool", False),
    "arg_names": Attr("list", []),
}


def _check_call(node, fixed):
    problems = []
    count = len(node.operands) - fixed
    if count < 0:
        problems.append("missing leading operand")
    if node.attrs["block"] and count < 1:
        problems.append("block is set but there is no argument")
    names = node.attrs["arg_names"]
    if names and len(names) != count:
        problems.append("arg_names must be empty or match args")
    if any(n is not None and not isinstance(n, str) for n in names):
        problems.append("arg_names entries must be str or null")
    return problems


class Literal(DataNode):
    KIND = "Literal"
    ATTRS = {
        "type": Attr("str", choices=("int", "float", "str", "bytes", "bigint", "special")),
        "value": Attr("scalar"),
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        value = self.attrs.get("value")
        if isinstance(value, int) and not -INT_BOUND <= value <= INT_BOUND:
            self.attrs["value"] = INT_BOUND if value > 0 else -INT_BOUND

    def check(self):
        kind, value = self.attrs.get("type"), self.attrs.get("value")
        if kind in ("int", "bigint"):
            good = isinstance(value, int) and not isinstance(value, bool)
        elif kind == "float":
            good = isinstance(value, float)
        elif kind == "str":
            good = isinstance(value, str)
        elif kind == "bytes":
            good = isinstance(value, str) and all(ord(c) < 256 for c in value)
        else:
            good = value in SPECIALS
        return [] if good else [f"value {value!r} does not fit literal type {kind}"]


class ArrayLit(DataNode):
    KIND = "ArrayLit"
    OPERANDS = (Operand("items", variadic=True),)


class MapLit(DataNode):
    KIND = "MapLit"
    OPERANDS = (Operand("entries", variadic=True),)

    def check(self):
        return ["entries must alternate key, value"] if len(self.operands) % 2 else []


class Index(DataNode):
    KIND = "Index"
    OPERANDS = (Operand("base"), Operand("key"))


class IndexStore(DataNode):
    KIND = "IndexStore"
    OPERANDS = (Operand("base", mutates=True), Operand("value"), Operand("keys", variadic=True))
    ATTRS = {
        "append": Attr("bool", False),
        "op": Attr("str?", None, COMPOUND),
    }

    def check(self):
        if len(self.operands) < 3 and not self.attrs["append"]:
            return ["needs at least one key unless append is set"]
        return []


class BinaryOp(DataNode):
    KIND = "BinaryOp"
    OPERANDS = (Operand("left"), Operand("right"))
    ATTRS = {"op": Attr("str", choices=BINARY)}


class UnaryOp(DataNode):
    KIND = "UnaryOp"
    OPERANDS = (Operand("value"),)
    ATTRS = {"op": Attr("str", choices=UNARY)}


class UpdateOp(DataNode):
    KIND = "UpdateOp"
    OPERANDS = (Operand("target", mutates=True),)
    ATTRS = {"op": Attr("str", choices=UPDATE)}


class Assign(DataNode):
    KIND = "Assign"
    OPERANDS = (Operand("value"), Operand("previous", optional=True))
    ATTRS = {"op": Attr("str?", None, COMPOUND)}

    def check(self):
        if (self.attrs["op"] is None) != (len(self.operands) == 1):
            return ["previous must be present exactly when op is set"]
        return []


class Ternary(DataNode):
    KIND = "Ternary"
    OPERANDS = (Operand("cond"), Operand("then"), Operand("otherwise"))


class StrInterp(DataNode):
    KIND = "StrInterp"
    OPERANDS = (Operand("values", variadic=True),)
    ATTRS = {"parts": Attr("list")}

    def check(self):
        parts = self.attrs.get("parts", [])
        if any(p is not None and not isinstance(p, str) for p in parts):
            return ["parts entries must be str or null"]
        if sum(p is None for p in parts) != len(self.operands):
            return ["parts must hold one null per operand"]
        return []


class Convert(DataNode):
    KIND = "Convert"
    OPERANDS = (Operand("value"),)
    ATTRS = {"to": Attr("str", choices=("int", "float", "str", "bool", "array", "object"))}


class VarRef(DataNode):
    KIND = "VarRef"
    ATTRS = {
        "scope": Attr("str", choices=("global", "constant", "self", "local")),
        "name": Attr("str"),
    }


class Call(DataNode):
    KIND = "Call"
    OPERANDS = (ARGS,)
    ATTRS = {"name": Attr("str?", None), "dynamic": Attr("bool", False), **CALL_ATTRS}
    LINKS = (Link("func", ("Func",), optional=True),)

    def check(self):
        problems = _check_call(self, 1 if self.attrs["dynamic"] else 0)
        if self.attrs["dynamic"] == (self.attrs["name"] is not None):
            problems.append("exactly one of name and dynamic must be set")
        if self.attrs["dynamic"] and self.structural:
            problems.append("a dynamic call has no func link")
        return problems


class MethodCall(DataNode):
    KIND = "MethodCall"
    OPERANDS = (Operand("receiver"), ARGS)
    ATTRS = {"name": Attr("str"), "safe": Attr("bool", False), **CALL_ATTRS}

    def check(self):
        return _check_call(self, 1)


class StaticCall(DataNode):
    KIND = "StaticCall"
    OPERANDS = (ARGS,)
    ATTRS = {"cls": Attr("str"), "name": Attr("str"), **CALL_ATTRS}
    LINKS = (Link("class", ("Class",), optional=True),)

    def check(self):
        return _check_call(self, 0)


class New(DataNode):
    KIND = "New"
    OPERANDS = (ARGS,)
    ATTRS = {"cls": Attr("str?", None), "dynamic": Attr("bool", False), **CALL_ATTRS}
    LINKS = (Link("class", ("Class",), optional=True),)

    def check(self):
        problems = _check_call(self, 1 if self.attrs["dynamic"] else 0)
        if self.attrs["dynamic"] == (self.attrs["cls"] is not None):
            problems.append("exactly one of cls and dynamic must be set")
        if self.attrs["dynamic"] and self.structural:
            problems.append("a dynamic new has no class link")
        return problems


class PropGet(DataNode):
    KIND = "PropGet"
    OPERANDS = (Operand("object"), Operand("key", optional=True))
    ATTRS = {
        "name": Attr("str?", None),
        "member": Attr("str", "instance", MEMBERS),
        "safe": Attr("bool", False),
    }

    def check(self):
        if (self.attrs["name"] is None) != (len(self.operands) == 2):
            return ["exactly one of name and the key operand must be present"]
        return []


class PropSet(DataNode):
    KIND = "PropSet"
    OPERANDS = (Operand("object"), Operand("value"), Operand("key", optional=True))
    ATTRS = {
        "name": Attr("str?", None),
        "member": Attr("str", "instance", MEMBERS),
        "op": Attr("str?", None, COMPOUND),
    }

    def check(self):
        if (self.attrs["name"] is None) != (len(self.operands) == 3):
            return ["exactly one of name and the key operand must be present"]
        return []


class Param(DataNode):
    KIND = "Param"
    OPERANDS = (Operand("default", optional=True),)
    ATTRS = {
        "role": Attr("str", "positional", PARAM_ROLES),
        "name": Attr("str?", None),
        "by_ref": Attr("bool", False),
        "type": Attr("str?", None),
    }
    LINKS = (Link("owner", FUNCTION_KINDS + ("ForEach", "Catch")),)

    def check(self):
        if self.attrs["role"] == "keyword" and self.attrs["name"] is None:
            return ["a keyword parameter needs a name"]
        return []


class Destructure(DataNode):
    KIND = "Destructure"
    OPERANDS = (Operand("source"), Operand("targets", variadic=True, mutates=True))
    ATTRS = {"keys": Attr("list"), "rest": Attr("bool", False)}

    def check(self):
        keys = self.attrs.get("keys", [])
        named = len(self.operands) - 1 - (1 if self.attrs["rest"] else 0)
        if len(keys) != named:
            return ["keys must match targets, excluding the rest target"]
        if any(isinstance(k, bool) or not isinstance(k, (int, str)) for k in keys):
            return ["keys entries must be int or str"]
        return []


class Spread(DataNode):
    KIND = "Spread"
    OPERANDS = (Operand("value"),)


class Unset(DataNode):
    KIND = "Unset"
    OPERANDS = (Operand("target", mutates=True), Operand("keys", variadic=True))
    ATTRS = {"name": Attr("str?", None)}


class Print(DataNode):
    KIND = "Print"
    OPERANDS = (Operand("values", variadic=True),)
    ATTRS = {"newline": Attr("bool", False)}


class If(ControlNode):
    KIND = "If"
    OPERANDS = (Operand("cond"),)


class ElseIf(ControlNode):
    KIND = "ElseIf"
    OPERANDS = (Operand("cond"),)
    HEADERS = ("cond",)
    LINKS = (Link("if", ("If",)),)


class Else(ControlNode):
    KIND = "Else"
    LINKS = (Link("if", ("If",)),)


class While(ControlNode):
    KIND = "While"
    OPERANDS = (Operand("cond"),)
    HEADERS = ("cond",)


class DoWhile(ControlNode):
    KIND = "DoWhile"
    OPERANDS = (Operand("cond"),)
    HEADERS = ("cond",)


class For(ControlNode):
    KIND = "For"
    OPERANDS = (Operand("cond", optional=True),)
    HEADERS = ("init", "cond", "step")


class ForEach(ControlNode):
    KIND = "ForEach"
    OPERANDS = (Operand("iterable"),)
    ATTRS = {"by_ref": Attr("bool", False)}


class Switch(ControlNode):
    KIND = "Switch"
    OPERANDS = (Operand("subject"),)


class Case(ControlNode):
    KIND = "Case"
    OPERANDS = (Operand("test"),)
    LINKS = (Link("switch", ("Switch",)),)


class Default(ControlNode):
    KIND = "Default"
    LINKS = (Link("switch", ("Switch",)),)


class Try(ControlNode):
    KIND = "Try"


class Catch(ControlNode):
    KIND = "Catch"
    ATTRS = {"types": Attr("list", [])}
    LINKS = (Link("try", ("Try",)),)


class Finally(ControlNode):
    KIND = "Finally"
    LINKS = (Link("try", ("Try",)),)


class Func(ControlNode):
    KIND = "Func"
    VALUE = True
    ISOLATED = True
    ATTRS = {
        "name": Attr("str"),
        "async": Attr("bool", False),
        "generator": Attr("bool", False),
        "by_ref": Attr("bool", False),
    }


class Closure(ControlNode):
    KIND = "Closure"
    VALUE = True
    ATTRS = {
        "arrow": Attr("bool", False),
        "async": Attr("bool", False),
        "generator": Attr("bool", False),
        "by_ref": Attr("bool", False),
    }


class Class(ControlNode):
    KIND = "Class"
    VALUE = True
    ISOLATED = True
    OPERANDS = (Operand("defaults", variadic=True),)
    ATTRS = {
        "name": Attr("str"),
        "parent": Attr("str?", None),
        "interfaces": Attr("list", []),
        "abstract": Attr("bool", False),
        "final": Attr("bool", False),
        "props": Attr("list", []),
    }
    LINKS = (Link("parent", ("Class",), optional=True),)

    def check(self):
        problems = []
        used = []
        if any(not isinstance(name, str) for name in self.attrs["interfaces"]):
            problems.append("interfaces entries must be str")
        for prop in self.attrs["props"]:
            if not isinstance(prop, dict) or set(prop) != {"name", "member", "visibility", "default"}:
                problems.append("props entries need name, member, visibility, default")
                continue
            if not isinstance(prop["name"], str) or prop["member"] not in MEMBERS \
                    or prop["visibility"] not in VISIBILITIES:
                problems.append(f"bad prop {prop!r}")
            if prop["default"] is not None:
                used.append(prop["default"])
        if used != list(range(len(self.operands))):
            problems.append("props defaults must index the operands in order")
        if self.structural and self.attrs["parent"] is None:
            problems.append("a linked parent needs the parent attr")
        return problems


class Method(ControlNode):
    KIND = "Method"
    ISOLATED = True
    ATTRS = {
        "name": Attr("str"),
        "role": Attr("str", "method", ("method", "constructor", "getter", "setter")),
        "static": Attr("bool", False),
        "abstract": Attr("bool", False),
        "visibility": Attr("str", "public", VISIBILITIES),
        "async": Attr("bool", False),
        "generator": Attr("bool", False),
    }
    LINKS = (Link("class", ("Class",)),)


class Return(JumpNode):
    KIND = "Return"
    OPERANDS = (Operand("value", optional=True),)
    NEEDS = "function"


class Break(JumpNode):
    KIND = "Break"
    OPERANDS = (Operand("value", optional=True),)
    ATTRS = {"level": Attr("int", 1)}
    NEEDS = "breakable"

    def check(self):
        return [] if self.attrs["level"] >= 1 else ["level must be at least 1"]


class Continue(JumpNode):
    KIND = "Continue"
    OPERANDS = (Operand("value", optional=True),)
    ATTRS = {"level": Attr("int", 1)}
    NEEDS = "loop"

    def check(self):
        return [] if self.attrs["level"] >= 1 else ["level must be at least 1"]


class Throw(JumpNode):
    KIND = "Throw"
    OPERANDS = (Operand("value"),)

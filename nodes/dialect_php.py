from nodes.base import Attr, DataNode, DialectNode, Operand

MAGIC = ("__LINE__", "__FILE__", "__DIR__", "__FUNCTION__", "__CLASS__", "__METHOD__",
         "__NAMESPACE__", "__TRAIT__")
SUPERGLOBALS = ("GLOBALS", "_SERVER", "_GET", "_POST", "_FILES", "_COOKIE", "_SESSION",
                "_REQUEST", "_ENV")


class PhpNode(DialectNode):
    DIALECT = "php"
    NATIVE = frozenset(("php",))


class VarVar(PhpNode, DataNode):
    KIND = "VarVar"
    OPERANDS = (Operand("name"), Operand("value", optional=True))
    DEGRADES = "none"


class RefAssign(PhpNode, DataNode):
    KIND = "RefAssign"
    OPERANDS = (Operand("source", mutates=True),)
    DEGRADES = "Assign copying the source"

    def to_core(self, target, program):
        return [self.core("Assign", self.operands)]


class ErrorSuppress(PhpNode, DataNode):
    KIND = "ErrorSuppress"
    OPERANDS = (Operand("value"),)
    DEGRADES = "Assign copying the operand"

    def to_core(self, target, program):
        return [self.core("Assign", self.operands)]


class Isset(PhpNode, DataNode):
    KIND = "Isset"
    OPERANDS = (Operand("first"), Operand("rest", variadic=True))
    DEGRADES = "BinaryOp ne NULL, joined by BinaryOp and"

    def to_core(self, target, program):
        null = program.new_node("Literal", origin=self.origin,
                                attrs={"type": "special", "value": "NULL"})
        extra = [null]
        tests = []
        for slot in self.operands:
            tests.append((slot, program.new_slot(null.nid)))
        if len(tests) == 1:
            return extra + [self.core("BinaryOp", tests[0], op="ne")]
        joined = None
        for position, pair in enumerate(tests):
            test = program.new_node("BinaryOp", origin=self.origin, operands=pair,
                                    attrs={"op": "ne"})
            extra.append(test)
            if joined is None:
                joined = test
                continue
            both = (program.new_slot(joined.nid), program.new_slot(test.nid))
            if position == len(tests) - 1:
                return extra + [self.core("BinaryOp", both, op="and")]
            joined = program.new_node("BinaryOp", origin=self.origin, operands=both,
                                      attrs={"op": "and"})
            extra.append(joined)


class Empty(PhpNode, DataNode):
    KIND = "Empty"
    OPERANDS = (Operand("value"),)
    DEGRADES = "UnaryOp not"

    def to_core(self, target, program):
        return [self.core("UnaryOp", self.operands, op="not")]


class MagicConst(PhpNode, DataNode):
    KIND = "MagicConst"
    ATTRS = {"name": Attr("str", choices=MAGIC)}
    DEGRADES = "str Literal holding the constant's name"

    def to_core(self, target, program):
        return [self.core("Literal", type="str", value=self.attrs["name"])]


class Superglobal(PhpNode, DataNode):
    KIND = "Superglobal"
    ATTRS = {"name": Attr("str", choices=SUPERGLOBALS)}
    DEGRADES = "empty MapLit"

    def to_core(self, target, program):
        return [self.core("MapLit")]


class GenYield(PhpNode, DataNode):
    KIND = "GenYield"
    NATIVE = frozenset(("php", "js"))
    OPERANDS = (Operand("value", optional=True), Operand("key", optional=True))
    ATTRS = {"delegate": Attr("bool", False)}
    NEEDS = "generator"
    DEGRADES = "native in php and js; none for ruby"

from nodes.base import Attr, ControlNode, DataNode, DialectNode, JumpNode, Operand

RANGE_BOUND = 1 << 31
RANGE_ITEMS = 64


class RubyNode(DialectNode):
    DIALECT = "ruby"
    NATIVE = frozenset(("ruby",))


class Block(RubyNode, ControlNode):
    KIND = "Block"
    VALUE = True
    DEGRADES = "Closure in place; the call keeps it as its last argument"

    def to_core(self, target, program):
        return [self.core("Closure")]


class BlockYield(RubyNode, DataNode):
    KIND = "BlockYield"
    OPERANDS = (Operand("args", variadic=True),)
    NEEDS = "def"
    DEGRADES = "none"


class Symbol(RubyNode, DataNode):
    KIND = "Symbol"
    ATTRS = {"name": Attr("str")}
    DEGRADES = "str Literal"

    def to_core(self, target, program):
        return [self.core("Literal", type="str", value=self.attrs["name"])]


class Range(RubyNode, DataNode):
    KIND = "Range"
    OPERANDS = (Operand("low"), Operand("high"))
    ATTRS = {"exclusive": Attr("bool", False)}
    DEGRADES = f"ArrayLit when both bounds are int Literals and it has at most {RANGE_ITEMS} items; else none"

    def to_core(self, target, program):
        bounds = [program.nodes[program.slots[s]] for s in self.operands]
        if any(b.KIND != "Literal" or b.attrs["type"] != "int"
               or abs(b.attrs["value"]) >= RANGE_BOUND for b in bounds):
            return None
        low, high = (b.attrs["value"] for b in bounds)
        values = range(low, high if self.attrs["exclusive"] else high + 1)
        if len(values) > RANGE_ITEMS:
            return None
        items = [program.new_node("Literal", origin=self.origin,
                                  attrs={"type": "int", "value": v}) for v in values]
        slots = [program.new_slot(i.nid) for i in items]
        return items + [self.core("ArrayLit", slots)]


class Retry(RubyNode, JumpNode):
    KIND = "Retry"
    NEEDS = "rescue"
    DEGRADES = "Continue"

    def to_core(self, target, program):
        return [self.core("Continue")]


class Redo(RubyNode, JumpNode):
    KIND = "Redo"
    NEEDS = "loop"
    DEGRADES = "Continue"

    def to_core(self, target, program):
        return [self.core("Continue")]

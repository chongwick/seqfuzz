import copy
import math
from dataclasses import dataclass, field

LANGUAGES = ("php", "js", "ruby")
CATEGORIES = ("data", "control", "jump")
KINDS = {}
SCALARS = frozenset((str, int, float, bool, type(None)))
INT_BOUND = 10 ** 4000
REQUIRED = object()


@dataclass(frozen=True)
class Operand:
    role: str
    optional: bool = False
    variadic: bool = False
    mutates: bool = False


@dataclass(frozen=True)
class Attr:
    type: str
    default: object = REQUIRED
    choices: tuple = None


@dataclass(frozen=True)
class Link:
    role: str
    kinds: tuple = field(default=())
    optional: bool = False


ATTR_TYPES = {
    "str": lambda v: isinstance(v, str),
    "str?": lambda v: v is None or isinstance(v, str),
    "int": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "bool": lambda v: isinstance(v, bool),
    "list": lambda v: isinstance(v, list),
    "scalar": lambda v: v is None or isinstance(v, (str, int, float, bool)),
}


def copy_value(value):
    kind = type(value)
    if kind in SCALARS:
        return value
    if kind is list:
        return [v if type(v) in SCALARS else copy_value(v) for v in value]
    if kind is dict:
        return {k: v if type(v) in SCALARS else copy_value(v) for k, v in value.items()}
    return copy.deepcopy(value)


def json_clean(value):
    if value is None or isinstance(value, (str, bool)):
        return True
    if isinstance(value, int):
        return -INT_BOUND <= value <= INT_BOUND
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(json_clean(v) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and json_clean(v) for k, v in value.items())
    return False


class Node:
    KIND = None
    CATEGORY = None
    DIALECT = None
    NATIVE = frozenset()
    OPERANDS = ()
    ATTRS = {}
    LINKS = ()
    HEADERS = ()
    ISOLATED = False
    VALUE = False
    NEEDS = None
    DEGRADES = ""

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        kind = cls.__dict__.get("KIND")
        if kind is None:
            return
        if kind in KINDS:
            raise ValueError(f"duplicate KIND {kind}")
        KINDS[kind] = cls

    def __init__(self, nid, origin, var=None, operands=(), structural=(), attrs=None):
        self.nid = nid
        self.origin = origin
        self.var = nid if var is None else var
        self.operands = list(operands)
        self.structural = list(structural)
        self.attrs = dict(attrs or {})
        for name, spec in self.ATTRS.items():
            if name not in self.attrs and spec.default is not REQUIRED:
                self.attrs[name] = copy_value(spec.default)

    def __eq__(self, other):
        return isinstance(other, Node) and self.fields() == other.fields()

    __hash__ = None

    def __repr__(self):
        return f"{self.KIND}#{self.nid}{self.operands}{self.attrs}"

    def fields(self):
        return {
            "kind": self.KIND,
            "nid": self.nid,
            "origin": self.origin,
            "var": self.var,
            "operands": self.operands,
            "structural": self.structural,
            "attrs": self.attrs,
        }

    def to_json(self):
        return copy_value(self.fields())

    @classmethod
    def from_json(cls, data):
        target = KINDS[data["kind"]]
        if cls.KIND is not None and target is not cls:
            raise ValueError(f"expected {cls.KIND}, got {data['kind']}")
        return target(data["nid"], data["origin"], data["var"], data["operands"],
                      data["structural"], copy_value(data["attrs"]))

    def copy(self):
        return type(self)(self.nid, self.origin, self.var, self.operands,
                          self.structural, copy_value(self.attrs))

    def is_core(self):
        return self.DIALECT is None

    def is_native(self, target):
        return self.DIALECT is None or target in self.NATIVE

    def degrade(self, target, program):
        return None

    def check(self):
        return []

    def role_indexes(self, role):
        for position, spec in enumerate(self.OPERANDS):
            if spec.role == role:
                if spec.variadic:
                    return list(range(position, len(self.operands)))
                return [position] if position < len(self.operands) else []
        raise KeyError(f"{self.KIND} has no operand role {role}")

    def operand_spec(self, index):
        if index < len(self.OPERANDS):
            return self.OPERANDS[index]
        return self.OPERANDS[-1]


class DataNode(Node):
    CATEGORY = "data"
    VALUE = True


class ControlNode(Node):
    CATEGORY = "control"


class JumpNode(Node):
    CATEGORY = "jump"


class DialectNode(Node):
    def core(self, kind, operands=(), structural=(), **attrs):
        return KINDS[kind](self.nid, self.origin, self.var, operands, structural, attrs)

    def degrade(self, target, program):
        if self.is_native(target):
            return None
        return self.to_core(target, program)

    def to_core(self, target, program):
        return None


class Opaque(DialectNode, DataNode):
    KIND = "Opaque"
    DIALECT = "any"
    NATIVE = frozenset(LANGUAGES)
    OPERANDS = (Operand("uses", variadic=True, mutates=True),)
    ATTRS = {
        "lang": Attr("str", choices=LANGUAGES),
        "text": Attr("str"),
        "names": Attr("list", []),
        "is_expr": Attr("bool", False),
    }
    DEGRADES = "none"

    def is_native(self, target):
        return self.attrs["lang"] == target

    def check(self):
        names = self.attrs["names"]
        if len(names) != len(self.operands) or any(not isinstance(n, str) for n in names):
            return ["names must hold one str per operand"]
        return []

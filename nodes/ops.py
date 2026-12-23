from dataclasses import dataclass


@dataclass(frozen=True)
class Op:
    name: str
    arity: int
    family: str
    cls: str


def _table():
    groups = (
        ("binary", "arithmetic", 2, "add sub mul div mod pow"),
        ("binary", "string", 2, "concat"),
        ("binary", "comparison", 2, "eq ne strict_eq strict_ne lt le gt ge cmp"),
        ("binary", "logical", 2, "and or xor"),
        ("binary", "bitwise", 2, "bit_and bit_or bit_xor shl shr ushr"),
        ("binary", "null", 2, "coalesce"),
        ("unary", "logical", 1, "not"),
        ("unary", "bitwise", 1, "bit_not"),
        ("unary", "arithmetic", 1, "neg pos"),
        ("update", "update", 1, "pre_inc pre_dec post_inc post_dec"),
    )
    return {name: Op(name, arity, family, cls)
            for family, cls, arity, names in groups for name in names.split()}


OPS = _table()
BINARY = tuple(o.name for o in OPS.values() if o.family == "binary")
UNARY = tuple(o.name for o in OPS.values() if o.family == "unary")
UPDATE = tuple(o.name for o in OPS.values() if o.family == "update")
COMPOUND = ("add", "sub", "mul", "div", "mod", "pow", "concat", "bit_and", "bit_or",
            "bit_xor", "shl", "shr", "ushr", "and", "or", "coalesce")

SPECIALS = ("INT_MAX", "INT_MIN", "FLOAT_MAX", "FLOAT_EPSILON", "NAN", "INF", "NEG_INF",
            "NEG_ZERO", "EMPTY_STR", "HUGE_STR", "NULL", "TRUE", "FALSE", "EMPTY_ARRAY")

INTRINSICS = ("__assert", "__instanceof", "__clone")


def same_arity(op, compound=False):
    if compound:
        return [name for name in COMPOUND if name != op]
    family = OPS[op].family
    return [o.name for o in OPS.values() if o.family == family and o.name != op]

import math

from nodes.ops import SPECIALS

BITS = (7, 8, 15, 16, 30, 31, 32, 52, 53, 62, 63, 64)
INTEGERS = (-1, 0, 1, 2, 10, -10) + tuple(
    sign * (2 ** bit) + delta for bit in BITS for sign in (1, -1) for delta in (-1, 0, 1))
BIGINTS = INTEGERS + (2 ** 128, -(2 ** 128), 2 ** 1024, 10 ** 40)
FLOATS = (0.0, 0.1, -0.1, 0.5, 1.0, -1.0, 5e-324, -5e-324, 2.2250738585072014e-308, 1e-7,
          2.0 ** 31, 2.0 ** 32, 2.0 ** 53, 2.0 ** 53 + 2, 2.0 ** 63, -(2.0 ** 63), 2.0 ** 64,
          1e21, 1e100, 1.7976931348623157e308, -1.7976931348623157e308)
STRINGS = ("", " ", "0", "-0", "1", "-1", "00", "1.0", "1e3", "1e1000", "-1e1000", "0x1F", " 42",
           "42 ", "42abc", "9223372036854775807", "9223372036854775808", "-9223372036854775809",
           "4294967296", "NaN", "Infinity", "null", "true", "false", "\x00", "a\x00b",
           "\x00" * 16, "\n", "\r\n\t", "'\"\\`", "$x {$y} #{z} ${w}", "%s%n%d%999999d", "../..",
           "__proto__", "constructor", "length", "(a+)+$", "\u00e9", "e\u0301", "\u2603",
           "\u202e", "\ufeff", "\U0001f600", "\u0130\u0131\u00df", "\uffff", "\U0010ffff")
FILLERS = ("A", "0", "9", "(", "[", "\x00", "\u00e9", "ab ")
LENGTHS = (255, 256, 1023, 1025, 4096)
BYTES = ("", "\x00", "\xff", "\x80", "\xc3", "\xc3\x28", "\xe2\x82", "\xf0\x9f\x98", "\xff\xfe",
         "\x00" * 8, "\xff" * 64)
LARGEST = 2 ** 1024
TYPES = ("int", "bigint", "float", "str", "bytes")


def literal(kind, value):
    return {"type": kind, "value": value}


def special(rng):
    return literal("special", rng.choice(SPECIALS))


def boundary(kind, rng):
    if kind == "int":
        return literal(kind, rng.choice(INTEGERS))
    if kind == "bigint":
        return literal(kind, rng.choice(BIGINTS))
    if kind == "float":
        return literal(kind, rng.choice(FLOATS))
    if kind == "bytes":
        return literal(kind, rng.choice(BYTES))
    if rng.random() < 0.1:
        return literal("str", rng.choice(FILLERS) * rng.choice(LENGTHS))
    return literal("str", rng.choice(STRINGS))


def nudge(attrs, rng):
    kind, value = attrs["type"], attrs["value"]
    if kind in ("int", "bigint"):
        if abs(value) > LARGEST:
            return boundary(kind, rng)
        return literal(kind, rng.choice((value + 1, value - 1, -value, value * 2)))
    if kind == "float":
        moved = rng.choice((math.nextafter(value, math.inf), -value, value * 2, value / 2))
        if not math.isfinite(moved) or (moved == 0 and math.copysign(1, moved) < 0):
            return special(rng)
        return literal(kind, moved)
    if kind in ("str", "bytes") and value:
        cut = rng.randrange(len(value))
        return literal(kind, rng.choice((value[:cut], value[::-1], value[cut:] + "\x00")))
    return special(rng)


def number_in(text, convert):
    try:
        number = convert(text)
    except (ValueError, OverflowError):
        return convert(len(text) if isinstance(text, str) else 0)
    if not -LARGEST <= number <= LARGEST:
        return convert(len(text) if isinstance(text, str) else 0)
    return number


def retype(attrs, rng):
    kind, value = attrs["type"], attrs["value"]
    target = rng.choice([t for t in TYPES if t != kind])
    if kind == "special":
        return boundary(target, rng)
    if target in ("int", "bigint"):
        return literal(target, number_in(value, int))
    if target == "float":
        number = number_in(value, float)
        return literal(target, 0.0 if number == 0 else number)
    if isinstance(value, float):
        text = repr(value)
    elif isinstance(value, int):
        text = hex(value) if abs(value) >= 2 ** 128 else str(value)
    else:
        text = value
    if target == "bytes":
        text = text.encode("utf-8", "surrogatepass").decode("latin-1") if kind == "str" else text
    return literal(target, text)


def replace_operand(program, source, rng, config):
    found = [n for n in sorted(program.nodes) if program.nodes[n].KIND == "Literal"]
    if not found:
        return None
    node = program.nodes[rng.choice(found)]
    old = dict(node.attrs)
    fresh = old
    while (fresh["type"], repr(fresh["value"])) == (old["type"], repr(old["value"])):
        roll = rng.random()
        if roll < 0.35:
            fresh = special(rng)
        elif roll < 0.65:
            fresh = boundary(old["type"] if old["type"] in TYPES else rng.choice(TYPES), rng)
        elif roll < 0.85:
            fresh = retype(old, rng)
        else:
            fresh = nudge(old, rng)
    node.attrs = fresh
    return {"nid": node.nid, "kind": "Literal", "from": old["type"], "to": fresh["type"]}

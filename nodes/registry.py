import sys

from nodes.base import CATEGORIES, KINDS, LANGUAGES, REQUIRED

REGISTRY = dict(sorted(KINDS.items(), key=lambda entry: entry[1].DIALECT is not None))


def get(kind):
    return REGISTRY[kind]


def core_kinds():
    return [k for k, cls in REGISTRY.items() if cls.DIALECT is None]


def dialect_kinds(lang):
    if lang not in LANGUAGES:
        raise ValueError(f"unknown language {lang}")
    return [k for k, cls in REGISTRY.items() if cls.DIALECT is not None and lang in cls.NATIVE]


def all_dialect_kinds():
    return [k for k, cls in REGISTRY.items() if cls.DIALECT is not None]


def by_category():
    return {c: [k for k, cls in REGISTRY.items() if cls.CATEGORY == c] for c in CATEGORIES}


def _operand(spec):
    text = spec.role
    if spec.variadic:
        text += "*"
    if spec.optional:
        text += "?"
    if spec.mutates:
        text += " (mutated)"
    return text


def _attr(name, spec):
    text = f"`{name}`: {spec.type}"
    if spec.choices is not None:
        shown = spec.choices if len(spec.choices) <= 8 else ("see enums",)
        text += " {" + ", ".join(shown) + "}"
    if spec.default is not REQUIRED:
        text += f" = {spec.default!r}"
    return text


def _link(spec):
    return f"{spec.role} -> {'/'.join(spec.kinds)}" + ("?" if spec.optional else "")


def _sequences(cls):
    if cls.CATEGORY != "control":
        return "-"
    return ", ".join(("body" + (" (isolated)" if cls.ISOLATED else ""),) + cls.HEADERS)


def _dialect(cls):
    if cls.DIALECT is None:
        return "core"
    if cls.DIALECT == "any":
        return "any"
    return "/".join(lang for lang in LANGUAGES if lang in cls.NATIVE)


def markdown():
    header = ("KIND", "category", "dialect", "value", "operands", "attrs", "sequences",
              "structural", "needs", "degradation")
    rows = [header, ("---",) * len(header)]
    for kind, cls in REGISTRY.items():
        rows.append((
            kind,
            cls.CATEGORY,
            _dialect(cls),
            "yes" if cls.VALUE else "no",
            ", ".join(_operand(o) for o in cls.OPERANDS) or "-",
            "; ".join(_attr(n, a) for n, a in cls.ATTRS.items()) or "-",
            _sequences(cls),
            ", ".join(_link(s) for s in cls.LINKS) or "-",
            cls.NEEDS or "-",
            cls.DEGRADES or "-",
        ))
    return "\n".join("| " + " | ".join(row) + " |" for row in rows)


def main(argv):
    if argv != ["--markdown"]:
        print("usage: python3 -m nodes.registry --markdown", file=sys.stderr)
        return 2
    print(markdown())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

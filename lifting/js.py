import math
import re
import sys
from collections import namedtuple

from lifting import base
from nodes.program import Program

IDENTIFIER = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*\Z")
STRING_TEXT = re.compile(r'"(?:[^"\\]|\\.)*"\Z')
INDEX_TEXT = re.compile(r"(?:0|[1-9][0-9]{0,8})\Z")
VARIABLE = re.compile(r"v[0-9]+\Z")
INTERNAL = re.compile(r"(?:v[0-9]+|__(?:e|again|entry|dup|native_).*)\Z")

RESERVED = frozenset("""
    await break case catch class const continue debugger default delete do else enum export extends
    false finally for function if implements import in instanceof interface let new null package
    private protected public return static super switch this throw true try typeof var void while
    with yield
""".split())

GUARDED_DEFINITIONS = frozenset("""
    Array Boolean Error Function Infinity JSON Map Math NaN Number Object Promise Proxy Reflect
    RegExp Set String Symbol SyntaxError __dirname __filename arguments console eval exports
    globalThis module process require undefined
""".split())

FOREIGN_CLASSES = {
    "ArgumentCountError": "TypeError",
    "ArgumentError": "TypeError",
    "ArithmeticError": "RangeError",
    "ArrayObject": "Array",
    "DivisionByZeroError": "RangeError",
    "ErrorException": "Error",
    "Exception": "Error",
    "Hash": "Object",
    "IndexError": "RangeError",
    "InvalidArgumentException": "TypeError",
    "LogicException": "Error",
    "NameError": "ReferenceError",
    "NoMethodError": "TypeError",
    "OutOfBoundsException": "RangeError",
    "OutOfRangeException": "RangeError",
    "RuntimeError": "Error",
    "RuntimeException": "Error",
    "StandardError": "Error",
    "Throwable": "Error",
    "ValueError": "RangeError",
    "ZeroDivisionError": "RangeError",
    "stdClass": "Object",
}

FOREIGN_CONSTANTS = {
    "INF": "Infinity",
    "NAN": "NaN",
    "M_PI": "Math.PI",
    "PHP_EOL": '"\\n"',
    "PHP_FLOAT_EPSILON": "Number.EPSILON",
    "PHP_FLOAT_MAX": "Number.MAX_VALUE",
    "PHP_INT_MAX": "2147483647",
    "PHP_INT_MIN": "(-2147483648)",
}

KNOWN_FUNCTIONS = frozenset("""
    AggregateError Array ArrayBuffer Atomics BigInt Boolean DataView Date Error EvalError Function
    Map Number Object Promise Proxy RangeError ReferenceError RegExp Set String Symbol SyntaxError
    TypeError URIError WeakMap WeakRef WeakSet clearInterval clearTimeout decodeURI
    decodeURIComponent encodeURI encodeURIComponent escape eval isFinite isNaN parseFloat parseInt
    queueMicrotask require setImmediate setInterval setTimeout structuredClone undefined unescape
""".split())

CONSTRUCTORS = frozenset("""
    Array ArrayBuffer Boolean Date Error EvalError Map Number Object RangeError ReferenceError
    Set String SyntaxError TypeError URIError WeakMap WeakSet
""".split())

FOREIGN_BLOCKED = frozenset(("eval", "require", "Function"))

OPERATORS = {
    "add": "+", "sub": "-", "mul": "*", "div": "/", "mod": "%", "pow": "**", "concat": "+",
    "eq": "==", "ne": "!=", "strict_eq": "===", "strict_ne": "!==",
    "lt": "<", "le": "<=", "gt": ">", "ge": ">=", "cmp": "-",
    "and": "&&", "or": "||", "xor": "!==",
    "bit_and": "&", "bit_or": "|", "bit_xor": "^", "shl": "<<", "shr": ">>", "ushr": ">>>",
    "coalesce": "??",
    "not": "!", "bit_not": "~", "neg": "-", "pos": "+",
    "pre_inc": "++", "pre_dec": "--", "post_inc": "++", "post_dec": "--",
}

SPECIAL_TEXT = {
    "INT_MAX": "2147483647",
    "INT_MIN": "(-2147483648)",
    "FLOAT_MAX": "Number.MAX_VALUE",
    "FLOAT_EPSILON": "Number.EPSILON",
    "NAN": "NaN",
    "INF": "Infinity",
    "NEG_INF": "(-Infinity)",
    "NEG_ZERO": "(-0)",
    "EMPTY_STR": '""',
    "HUGE_STR": '"A".repeat(65536)',
    "NULL": "null",
    "TRUE": "true",
    "FALSE": "false",
    "EMPTY_ARRAY": "[]",
}

ESCAPES = {"\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t", "\b": "\\b", "\f": "\\f",
           "\v": "\\v"}

SAFE_REGEX = re.compile(r"""(?:
    (?: [A-Za-z0-9_\ ,;:=<>!@%&~'"-] | \. | \\[dDwWsSnrtfv^$\\.*+?()\[\]{}|/]
      | \[\^?[A-Za-z0-9_\ ]+\] ) (?:[*+?]\??)?
    | \\[bB] | [|^$]
)+\Z""", re.VERBOSE)

INTRINSICS = """\
if (typeof console === "undefined") {
    globalThis.console = { log: typeof print === "function" ? print : function () {} };
}
function __assert(actual, expected) {
    try {
        if (arguments.length < 2) {
            return !!actual;
        }
        return Object.is(actual, expected) || actual == expected;
    } catch (error) {
        return false;
    }
}
function __instanceof(value, cls) {
    try {
        return typeof cls === "function" && value instanceof cls;
    } catch (error) {
        return false;
    }
}
function __clone(value) {
    try {
        if (Array.isArray(value)) {
            return value.slice();
        }
        if (value instanceof Map || value instanceof Set) {
            return new value.constructor(value);
        }
        if (typeof value === "object" && value !== null) {
            return Object.assign(Object.create(Object.getPrototypeOf(value)), value);
        }
    } catch (error) {
        return value;
    }
    return value;
}"""

HELPERS = {
    "__native": """\
function __native(name) {
    return function (...values) {
        var names = values.map((_, index) => "a" + index).join(", ");
        try {
            return new Function(names, "return %" + name + "(" + names + ");")(...values);
        } catch (error) {
            return undefined;
        }
    };
}""",
    "__missing": """\
function __missing() {
    return null;
}""",
    "__callable": """\
function __callable(value) {
    return typeof value === "function" ? value : function () { return null; };
}""",
    "__method": """\
function __method(value, name) {
    var method = value === null || value === undefined ? undefined : value[name];
    return typeof method === "function" ? method.bind(value) : function () { return null; };
}""",
    "__constructible": """\
function __constructible(value) {
    try {
        Reflect.construct(Object, [], value);
        return value;
    } catch (error) {
        return Object;
    }
}""",
    "__write_back": """\
function __write_back(target, key, value) {
    if (target instanceof Map) {
        target.set(key, value);
    } else if (Array.isArray(target) || typeof target === "object" && target !== null
            && typeof target[Symbol.iterator] !== "function") {
        target[key] = value;
    }
}""",
    "__write": """\
function __write(...values) {
    if (typeof process === "object" && process.stdout && process.stdout.write) {
        for (var value of values) {
            try {
                process.stdout.write(String(value));
            } catch (error) {
                console.log(value);
            }
        }
    } else {
        console.log(...values);
    }
}""",
    "__cmp": """\
function __cmp(left, right) {
    return left < right ? -1 : left > right ? 1 : 0;
}""",
    "__push": """\
function __push(target, value) {
    if (Array.isArray(target)) {
        target.push(value);
    } else {
        target[Object.keys(target).length] = value;
    }
    return value;
}""",
    "__array": """\
function __array(value) {
    if (value === null || value === undefined) {
        return [];
    }
    if (Array.isArray(value)) {
        return value;
    }
    if (typeof value !== "object") {
        return [value];
    }
    if (typeof value[Symbol.iterator] !== "function") {
        return Object.values(value);
    }
    var items = [];
    for (var item of value) {
        if (items.push(item) >= 65536) {
            break;
        }
    }
    return items;
}""",
    "__values": """\
function __values(value) {
    if (value === null || value === undefined) {
        return [];
    }
    if (value instanceof Map) {
        return value.values();
    }
    if (typeof value[Symbol.iterator] === "function") {
        return value;
    }
    return typeof value === "object" ? Object.values(value) : [value];
}""",
    "__entries": """\
function* __entries(value) {
    if (value === null || value === undefined) {
        return;
    }
    if (value instanceof Map) {
        yield* value.entries();
    } else if (typeof value[Symbol.iterator] === "function") {
        var index = 0;
        for (var item of value) {
            yield [index++, item];
        }
    } else {
        yield* Object.entries(value);
    }
}""",
    "__regex": """\
function __regex(pattern, flags) {
    try {
        return new RegExp(pattern, flags);
    } catch (error) {
        return new RegExp(pattern.replace(/[^A-Za-z0-9 ]/g, "."));
    }
}""",
    "__take": """\
function __take(values, kind) {
    var last = values[values.length - 1];
    return typeof last === kind && last !== null ? values.pop() : undefined;
}""",
    "__parent": """\
function __parent(value) {
    if (value === null) {
        return value;
    }
    try {
        Reflect.construct(Object, [], value);
        if (value.prototype === null || typeof value.prototype === "object") {
            return value;
        }
    } catch (error) {
        return class {};
    }
    return class {};
}""",
    "__self": """\
function __self(value) {
    if (typeof value === "function") {
        return value;
    }
    return value === null || value === undefined ? undefined : value.constructor;
}""",
    "__super": """\
function __super(value) {
    try {
        return Object.getPrototypeOf(Object.getPrototypeOf(value)) || {};
    } catch (error) {
        return {};
    }
}""",
    "__super_method": """\
function __super_method(value, name) {
    try {
        var method = Object.getPrototypeOf(Object.getPrototypeOf(value))[name];
        if (typeof method === "function" && name !== "__constructor") {
            return method.bind(value);
        }
    } catch (error) {
        return function () {};
    }
    return function () {};
}""",
}

UNAVAILABLE = RESERVED | GUARDED_DEFINITIONS | set(HELPERS) \
    | {"__assert", "__instanceof", "__clone"}

TOKEN = re.compile(r"""
    (?P<space>[^\S\r\n\u2028\u2029]+)
  | (?P<newline>[\r\n\u2028\u2029]+)
  | (?P<comment>//[^\r\n\u2028\u2029]*|/\*.*?\*/)
  | (?P<string>"(?:[^"\\\r\n]|\\(?:\r\n|.))*"|'(?:[^'\\\r\n]|\\(?:\r\n|.))*')
  | (?P<number>\.?[0-9](?:[eE][+-]|[\w.])*)
  | (?P<private>\#[\w$\\]+)
  | (?P<word>(?:[\w$]|\\u\{[0-9a-fA-F]+\}|\\u[0-9a-fA-F]{4})+)
  | (?P<punct>=>|\.\.\.|\?\.(?![0-9])|\+\+|--
      |>>>=?|(?:<<|>>|\*\*|&&|\|\||\?\?)=?|[=!]==?|[<>+\-*/%&|^]=|.)
""", re.VERBOSE | re.DOTALL)
REGEX_TOKEN = re.compile(
    r"/(?![*/])(?:[^\\/\[\r\n]|\\[^\r\n]|\[(?:[^\]\\\r\n]|\\[^\r\n])*\])+/[\w$]*")
TEMPLATE_PART = re.compile(r"(?:[^`\\$]|\\.|\$(?!\{))*(`|\$\{)", re.DOTALL)
BEFORE_REGEX = frozenset("""
    return typeof case do else in instanceof new void delete throw yield await of
""".split())
PAIRS = {")": "(", "]": "[", "}": "{"}
BLOCK_HEADS = frozenset(("if", "for", "while", "switch", "with", "catch", "await"))
LOOP_WORDS = frozenset(("for", "while", "do", "switch"))
STATEMENT_WORDS = frozenset("""
    break case catch const continue debugger default do else export finally for if let return
    switch throw try var while with
""".split())
INFIX = frozenset("""
    = == === != !== < > <= >= << >> >>> * ** / % & | ^ && || ?? ? : += -= *= **= /= %= &= |= ^=
    <<= >>= >>>= &&= ||= ??= =>
""".split())
ASSIGNING = frozenset(t for t in INFIX if t.endswith("=") and t not in (
    "==", "===", "!=", "!==", "<=", ">="))
INFIX_WORDS = frozenset(("in", "instanceof", "of", "as", "from", "else", "while", "extends"))
CONTEXTUAL = RESERVED - {"this", "super", "null", "true", "false"} | {
    "async", "get", "set", "of", "accessor", "using"}
STRICT_RESERVED = frozenset("""
    implements interface package private protected public with
""".split())

Token = namedtuple("Token", "kind text start end newline")
Survey = namedtuple("Survey", "needs strict_ok starts first last text hoisted")
Place = namedtuple("Place", "function plain generator is_async method constructor strict")


def tokenize(text):
    tokens = []
    stack = []
    position = 0
    newline = False

    def template(start, cursor):
        found = TEMPLATE_PART.match(text, cursor)
        if found is None:
            return None
        if found.group(1) == "${":
            stack.append("`")
        tokens.append(Token("template", text[start:found.end()], start, found.end(), newline))
        return found.end()

    while position < len(text):
        previous = tokens[-1] if tokens else None
        char = text[position]
        if char == "`":
            position = template(position, position + 1)
            if position is None:
                return None
            newline = False
            continue
        found = None
        if char == "/" and text[position + 1:position + 2] not in ("/", "*"):
            operand = previous is not None and (
                previous.kind in ("string", "number", "regex", "template", "private")
                or previous.text in (")", "]", "}", "++", "--")
                or previous.kind == "word" and previous.text not in BEFORE_REGEX)
            if not operand:
                found = REGEX_TOKEN.match(text, position)
                if found is None:
                    return None
                tokens.append(Token("regex", found.group(), position, found.end(), newline))
                position = found.end()
                newline = False
                continue
        found = TOKEN.match(text, position)
        kind = found.lastgroup
        value = found.group()
        if kind in ("space", "newline", "comment"):
            newline = newline or kind == "newline" or "\n" in value
            position = found.end()
            continue
        if kind == "punct":
            if value in "\"'\\#@":
                return None
            if value in "([{":
                stack.append(value)
            elif value == "}" and stack and stack[-1] == "`":
                stack.pop()
                position = template(position, position + 1)
                if position is None:
                    return None
                newline = False
                continue
            elif value in PAIRS:
                if not stack or stack.pop() != PAIRS[value]:
                    return None
        tokens.append(Token(kind, value, position, found.end(), newline))
        position = found.end()
        newline = False
    return None if stack else tokens


def _is_start(tokens, index):
    if index == 0:
        return True
    previous = tokens[index - 1]
    if previous.text in (";", "}"):
        return True
    if not tokens[index].newline:
        return False
    if previous.kind == "word":
        return previous.text not in CONTEXTUAL
    if previous.kind == "template":
        return previous.text.endswith("`")
    return previous.kind != "punct" or previous.text in (")", "]", "++", "--")


def _run_together(tokens, index):
    if index == 0 or tokens[index].newline:
        return False
    previous, current = tokens[index - 1], tokens[index]
    operand = previous.kind in ("number", "string", "regex") \
        or previous.kind == "word" and previous.text not in CONTEXTUAL
    if index > 1 and tokens[index - 2].text in (".", "?."):
        operand = True
    return operand and (current.kind in ("number", "string", "regex")
                        or current.kind == "word" and current.text not in INFIX_WORDS)


def survey(text):
    tokens = tokenize(text)
    if tokens is None:
        return None
    needs = set()
    strict_ok = True
    starts = 0
    choices = 0
    edits = []
    stack = []
    regions = []
    closing = None
    pending_class = None
    before_paren = None
    looped = False
    labels = {t.text for i, t in enumerate(tokens[:-1])
              if t.kind == "word" and tokens[i + 1].text == ":"}

    def following(index, offset=1):
        return tokens[index + offset] if index + offset < len(tokens) else None

    for index, token in enumerate(tokens):
        value = token.text
        previous = tokens[index - 1] if index else None
        after = following(index)
        member = previous is not None and previous.text in (".", "?.")
        kinds = [entry[1] for entry in stack]
        dangling = value in INFIX and value not in ("*", ":", "?") and (
            previous is None or previous.text in INFIX - {":"} or after is None)
        if dangling or _run_together(tokens, index):
            return None
        if not stack and _is_start(tokens, index) and value not in (";", "}"):
            starts += 1
        if not stack and value in ("?", ":"):
            choices += 1 if value == "?" else -1
            starts += choices < 0
        if token.kind == "template":
            if value.startswith("}"):
                stack.pop()
            if value.endswith("${"):
                stack.append(("${", "template", None))
            continue
        if token.kind == "string" and re.search(r"\\(?:0[0-9]|[1-9])", value):
            strict_ok = False
        if token.kind == "number" and re.match(r"0[0-9]", value):
            strict_ok = False
        if token.kind == "private" and "class" not in kinds:
            return None
        if token.kind == "punct":
            if value == "(":
                stack.append(("(", "paren", previous))
            elif value == "[":
                stack.append(("[", "bracket", previous))
            elif value == "{":
                kind = "block"
                if pending_class == len(stack):
                    kind = "class"
                    pending_class = None
                elif previous is not None and previous.text == "=>":
                    kind = "arrow"
                elif previous is not None and previous.text == ")" and (
                        before_paren is None or before_paren.text not in BLOCK_HEADS):
                    kind = "function"
                stack.append(("{", kind, previous))
            elif value in PAIRS:
                before_paren = stack.pop()[2]
                if value == "}" and not stack and closing is not None:
                    edits.append((token.end, token.end, ";"))
                    if closing >= 0:
                        regions.append((closing, token.end))
                    closing = None
            continue
        if token.kind != "word" or member:
            continue
        if after is not None and after.text == ":" and value not in ("default",):
            continue
        inner = "function" in kinds or "arrow" in kinds
        if value in STRICT_RESERVED:
            strict_ok = False
        if value in ("arguments", "eval") and after is not None and (
                after.text in ASSIGNING or after.text in ("++", "--")):
            strict_ok = False
        if value == "delete" and after is not None and after.kind == "word":
            beyond = following(index, 2)
            if after.text != "this" and (beyond is None or beyond.text not in (".", "[", "?.", "(")):
                strict_ok = False
        if value == "export" or value == "import" and (after is None or after.text != "("):
            return None
        if value == "class":
            pending_class = len(stack)
        looped = looped or value in LOOP_WORDS and not inner
        if not inner and value in ("return", "yield", "await"):
            needs.add(value)
        if value in ("break", "continue") and not inner:
            labelled = after is not None and after.kind == "word" and not after.newline
            if labelled and after.text not in labels or not labelled and not looped:
                return None
        if "function" not in kinds:
            if value == "super":
                needs.add("super_call" if after is not None and after.text == "(" else "super")
            if value == "new" and after is not None and after.text == ".":
                needs.add("target")
        if stack or not _is_start(tokens, index) or after is None:
            continue
        if value in ("let", "const") and (after.kind == "word" or after.text in ("[", "{")) \
                and after.text not in INFIX_WORDS:
            edits.append((token.start, token.end, "var"))
        name = None
        if value == "class" and after.kind == "word" and after.text != "extends":
            name, closing = after.text, -1
        elif value == "function" or value == "async" and after.text == "function" \
                and not after.newline:
            step = 1 if value == "function" else 2
            named = following(index, step)
            if named is not None and named.text == "*":
                named = following(index, step + 1)
            if named is None or named.kind != "word":
                return None
            name, closing = named.text, token.start
        if name is not None:
            edits.append((token.start, token.start, f"var {name} = "))
    pieces = [[], []]
    cursor = 0

    def copy(until):
        nonlocal cursor
        while cursor < until:
            region = next((r for r in regions if r[0] <= cursor < r[1]), None)
            limit = until if region is None else min(until, region[1])
            if region is None:
                limit = min([limit] + [r[0] for r in regions if r[0] > cursor])
            pieces[region is not None].append(text[cursor:limit])
            cursor = limit

    for start, end, replacement in edits:
        copy(start)
        inside = any(r[0] <= start < r[1] or start == r[1] and replacement == ";" for r in regions)
        pieces[inside].append(replacement)
        cursor = end
    copy(len(text))
    return Survey(needs, strict_ok, starts, tokens[0].text if tokens else "",
                  tokens[-1].text if tokens else "", "".join(pieces[0]).strip(),
                  "".join(pieces[1]).strip())


def quote(text):
    out = ['"']
    for char in text:
        code = ord(char)
        if char == '"':
            out.append('\\"')
        elif char in ESCAPES:
            out.append(ESCAPES[char])
        elif 32 <= code < 127:
            out.append(char)
        elif code < 256:
            out.append(f"\\x{code:02x}")
        elif code < 0x10000:
            out.append(f"\\u{code:04x}")
        else:
            code -= 0x10000
            out.append(f"\\u{0xd800 + (code >> 10):04x}\\u{0xdc00 + (code & 0x3ff):04x}")
    out.append('"')
    return "".join(out)


def template_text(text):
    return quote(text)[1:-1].replace('\\"', '"').replace("`", "\\`").replace("${", "\\${")


def integer(value):
    digits = hex(abs(value)) if value.bit_length() > 10000 else str(abs(value))
    return digits


def is_arrow(node):
    return node.KIND == "Closure" and not node.attrs["generator"] \
        and (node.attrs["arrow"] or node.origin != "js")


class Emitter(base.Emitter):
    language = "js"
    inline_literals = True
    isolated_kinds = frozenset()

    def __init__(self):
        self._helpers = set()
        self._natives = set()
        self._super_calls = set()
        self._opaque_words = (None, frozenset())

    def prelude(self):
        parts = [INTRINSICS]
        parts.extend(text for name, text in HELPERS.items() if name in self._helpers)
        parts.extend(f"var __native_{name} = __native({quote(name)});"
                     for name in sorted(self._natives))
        self._helpers = set()
        self._natives = set()
        self._super_calls = set()
        return "\n".join(parts)

    def helper(self, name):
        self._helpers.add(name)
        return name

    def var_name(self, var):
        return f"v{var}"

    def spell_op(self, op):
        return OPERATORS[op]

    def spell_special(self, token):
        return SPECIAL_TEXT[token]

    def assign(self, name, expr, first):
        return f"{'var ' if first else ''}{name} = {expr};"

    def assign_expr(self, name, expr):
        return f"({name} = {expr})"

    def member_name(self, name):
        clean = re.sub(r"[^A-Za-z0-9_$]", lambda m: f"_{ord(m.group()):x}_", name) or "_"
        if clean[0].isdigit():
            clean = f"_{clean}"
        return f"{clean}_" if clean in RESERVED else clean

    def def_name(self, node):
        name = self.member_name(node.attrs["name"])
        if node.origin != self.language:
            name = f"{name}_{node.nid}"
        if name in UNAVAILABLE or INTERNAL.match(name):
            name = f"{name}_"
            if INTERNAL.match(name):
                name = f"d{name}"
        return name

    def key_name(self, name):
        return name if IDENTIFIER.match(name) else quote(name)

    def access(self, target, name, safe=False):
        link = "?." if safe else ""
        if IDENTIFIER.match(name):
            return f"{self.target(target)}{link or '.'}{name}"
        return f"{self.target(target)}{link}[{quote(name)}]"

    def target(self, text):
        return f"({text})" if text[0].isdigit() else text

    def reference(self, name, node):
        if node.origin == self.language:
            parts = name.split(".")
            if parts[0] == "new" and len(parts) == 2 or parts[0] in ("import", "super"):
                return "undefined"
            if all(IDENTIFIER.match(p) for p in parts) and (
                    parts[0] not in RESERVED or parts[0] == "this"):
                return name
            return self.member_name(name)
        if name in FOREIGN_CONSTANTS:
            return FOREIGN_CONSTANTS[name]
        parts = [p for p in re.split(r"::|\.", name.split("\\")[-1]) if p] or ["_"]
        if parts[0] in ("self", "static"):
            head = f"{self.helper('__self')}(this)"
        elif parts[0] == "parent":
            head = f"Object.getPrototypeOf(Object({self.helper('__self')}(this)))"
        else:
            root = self.member_name(FOREIGN_CLASSES.get(parts[0], parts[0]))
            head = f'(typeof {root} === "undefined" ? undefined : {root})'
        for part in parts[1:]:
            head = self.access(head, part, True)
        return head if len(parts) == 1 else f"({head})"

    def place(self, ctx):
        frames = list(ctx._lifter.frame.chain())
        own = frames[0].node
        functions = [f for f in frames if f.kind in base.FRAMES]
        plain = next((f for f in functions if not is_arrow(f.node)), None)
        method = plain is not None and plain.kind == "Method"
        constructor = method and self.is_constructor(ctx, plain.node, plain.parent.node) \
            and self.is_derived(plain.parent.node)
        attrs = own.attrs if own is not None else {}
        return Place(bool(functions), plain is not None, bool(attrs.get("generator")),
                     bool(attrs.get("async")), method,
                     plain.node.nid if constructor else None,
                     any(f.kind == "Class" for f in frames))

    def is_derived(self, klass):
        return bool(klass.structural) or klass.attrs["parent"] is not None

    def can_construct(self, node):
        return node.KIND == "Method" and node.attrs["role"] == "constructor" \
            and not node.attrs["async"] and not node.attrs["generator"]

    def is_constructor(self, ctx, node, klass):
        if not self.can_construct(node):
            return False
        body = ctx._lifter.bodies[klass.nid]
        heads = (ctx.program.nodes[i.head] for i in body.items
                 if not isinstance(i, int) and i.head is not None)
        first = next((h for h in heads if self.can_construct(h)), None)
        return first is not None and first.nid == node.nid

    def expr_Literal(self, node, ctx):
        kind, value = node.attrs["type"], node.attrs["value"]
        if kind == "special":
            return self.spell_special(value)
        if kind in ("str", "bytes"):
            return quote(value)
        if kind == "float":
            if math.isnan(value):
                return "NaN"
            text = "Infinity" if math.isinf(value) else repr(abs(value))
            return f"(-{text})" if math.copysign(1.0, value) < 0 else text
        text = integer(value) + ("n" if kind == "bigint" else "")
        return f"(-{text})" if value < 0 else text

    def expr_ArrayLit(self, node, ctx):
        return f"[{', '.join(ctx.args('items'))}]"

    def expr_MapLit(self, node, ctx):
        entries = ctx.args("entries")
        shown = []
        proto = node.origin != self.language
        for key, value in zip(entries[::2], entries[1::2]):
            plain = INDEX_TEXT.match(key) or STRING_TEXT.match(key)
            if key == '"__proto__"':
                plain = not proto
                proto = True
            shown.append(f"{key if plain else f'[{key}]'}: {value}")
        return f"({{{', '.join(shown)}}})"

    def expr_Index(self, node, ctx):
        if node.origin != self.language:
            return f"({self.target(ctx.arg('base'))}?.[{ctx.arg('key')}])"
        return f"{self.target(ctx.arg('base'))}[{ctx.arg('key')}]"

    def expr_IndexStore(self, node, ctx):
        keys = ctx.args("keys")
        append = node.attrs["append"]
        path = ctx.arg("base")
        if node.origin != self.language:
            path = f"({path} ??= [])"
        steps = keys if append else keys[:-1]
        for position, key in enumerate(steps):
            fresh = "[]" if append and position == len(steps) - 1 else "{}"
            path = f"({path}[{key}] ??= {fresh})"
        if append:
            if not keys and node.origin == self.language:
                return f"({path}[{path}.length] = {ctx.arg('value')})"
            return f"{self.helper('__push')}({path}, {ctx.arg('value')})"
        return self.store(f"{path}[{keys[-1]}]", node.attrs["op"], ctx.arg("value"))

    def store(self, target, op, value):
        if op == "concat":
            value = f"String({value})"
        return f"({target} {self.spell_op(op) if op else ''}= {value})"

    def binary(self, op, left, right):
        if op == "cmp":
            return f"{self.helper('__cmp')}({left}, {right})"
        if op == "concat":
            return f"(String({left}) + String({right}))"
        if op == "xor":
            return f"(!{left} !== !{right})"
        return f"({left} {self.spell_op(op)} {right})"

    def expr_BinaryOp(self, node, ctx):
        return self.binary(node.attrs["op"], ctx.arg("left"), ctx.arg("right"))

    def expr_UnaryOp(self, node, ctx):
        return f"({self.spell_op(node.attrs['op'])}{ctx.arg('value')})"

    def expr_UpdateOp(self, node, ctx):
        op = node.attrs["op"]
        target = ctx.arg("target")
        if op.startswith("pre"):
            return f"({self.spell_op(op)}{target})"
        return f"({target}{self.spell_op(op)})"

    def expr_Assign(self, node, ctx):
        if node.attrs["op"] is None:
            return ctx.arg("value")
        return self.binary(node.attrs["op"], ctx.arg("previous"), ctx.arg("value"))

    def emit_Assign(self, node, ctx):
        op = node.attrs["op"]
        if op is not None and op != "concat" and not ctx.first \
                and ctx.arg("previous") == ctx.name:
            return f"{ctx.name} {self.spell_op(op)}= {ctx.arg('value')};"
        return self.assign(ctx.name, self.expr_Assign(node, ctx), ctx.first)

    def expr_Ternary(self, node, ctx):
        return f"({ctx.arg('cond')} ? {ctx.arg('then')} : {ctx.arg('otherwise')})"

    def expr_StrInterp(self, node, ctx):
        values = iter(ctx.args("values"))
        inner = "".join(f"${{{next(values)}}}" if p is None else template_text(p)
                        for p in self.merged(node.attrs["parts"]))
        return f"`{inner}`"

    def merged(self, parts):
        joined = []
        for part in parts:
            if part is not None and joined and joined[-1] is not None:
                joined[-1] += part
            else:
                joined.append(part)
        return joined

    def expr_Convert(self, node, ctx):
        value = ctx.arg("value")
        to = node.attrs["to"]
        if to == "int":
            return f"Math.trunc(Number({value}))"
        if to == "array":
            return f"{self.helper('__array')}({value})"
        name = {"float": "Number", "str": "String", "bool": "Boolean", "object": "Object"}[to]
        return f"{name}({value})"

    def expr_VarRef(self, node, ctx):
        scope, name = node.attrs["scope"], node.attrs["name"]
        if name == "super":
            return f"{self.helper('__super')}(this)"
        if scope == "self":
            return "this"
        if name == "new.target":
            return "new.target" if self.place(ctx).plain else "undefined"
        if scope == "constant" and name == "arguments":
            return "undefined"
        if scope == "local":
            root = self.member_name(name)
            return f'(typeof {root} === "undefined" ? undefined : {root})'
        return self.reference(name, node)

    def takes_keywords(self, node, ctx):
        if not node.structural:
            return True
        lifter = ctx._lifter
        owner = node.structural[0]
        if ctx.program.nodes[owner].KIND == "Class":
            body = lifter.bodies.get(owner)
            heads = [i.head for i in body.items if not isinstance(i, int)] if body else []
            owner = next((h for h in heads if h is not None
                          and self.can_construct(ctx.program.nodes[h])), None)
        return any(ctx.program.nodes[p].attrs["role"] in ("keyword", "keyword_rest")
                   for p in lifter.params.get(owner, ()))

    def arguments(self, node, ctx):
        texts = list(ctx.args())
        names = node.attrs["arg_names"]
        if not any(n is not None for n in names) or not self.takes_keywords(node, ctx):
            return f"({', '.join(texts)})"
        tail = [texts.pop()] if node.attrs["block"] else []
        plain = [t for n, t in zip(names, texts) if n is None]
        named = [t if t.startswith("...") else f"[{quote(n)}]: {t}"
                 if n == "__proto__" else f"{self.key_name(n)}: {t}"
                 for n, t in zip(names, texts) if n is not None]
        packed = [f"{{ {', '.join(named)} }}"] if named else []
        return f"({', '.join(plain + packed + tail)})"

    def expr_Call(self, node, ctx):
        callee = ctx.callee()
        text = callee.text
        if callee.kind == "value":
            text = self.called(text)
            if node.origin != self.language:
                text = f'(typeof {text} === "function" ? {text} : {self.helper("__missing")})' \
                    if text == callee.text else f"{self.helper('__callable')}{text}"
        elif callee.kind == "builtin":
            text = self.builtin_function(text, node)
        return f"{text}{self.arguments(node, ctx)}"

    def called(self, text):
        return text if IDENTIFIER.match(text) else f"({text})"

    def guarded_call(self, target, name, arguments):
        if IDENTIFIER.match(target) or STRING_TEXT.match(target):
            probe = self.access(target, name, True)
            return f'(typeof {probe} === "function" ? {self.access(target, name)}{arguments} : null)'
        return f"{self.helper('__method')}({target}, {quote(name)}){arguments}"

    def builtin_function(self, name, node):
        if name in ("__assert", "__instanceof", "__clone"):
            return name
        if node.origin == self.language:
            text = self.reference(name, node)
            if text in KNOWN_FUNCTIONS or "." in text:
                return text
            return f'(typeof {text} === "function" ? {text} : {self.helper("__missing")})'
        root = self.member_name(name.split("\\")[-1])
        missing = self.helper("__missing")
        if root in FOREIGN_BLOCKED:
            return missing
        return f'(typeof {root} === "function" ? {root} : {missing})'

    def expr_MethodCall(self, node, ctx):
        if node.origin != self.language:
            return self.guarded_call(ctx.arg("receiver"), node.attrs["name"],
                                     self.arguments(node, ctx))
        member = self.access(ctx.arg("receiver"), node.attrs["name"], node.attrs["safe"])
        return f"{member}{self.arguments(node, ctx)}"

    def expr_StaticCall(self, node, ctx):
        name = node.attrs["name"]
        arguments = self.arguments(node, ctx)
        if node.attrs["cls"] == "__super":
            place = self.place(ctx)
            if name == "__constructor" and place.constructor is not None:
                self._super_calls.add(place.constructor)
                return f"super{arguments}"
            if name != "__constructor" and place.method:
                if node.origin != self.language:
                    member = self.access("super", name)
                    return f'(typeof {member} === "function" ? {member}{arguments} : null)'
                return f"{self.access('super', name)}{arguments}"
            return f"{self.helper('__super_method')}(this, {quote(name)}){arguments}"
        callee = ctx.callee()
        if callee.kind == "builtin":
            text = self.reference(callee.text, node)
            if node.origin != self.language:
                texts = ctx.args()
                if callee.text == "Array" and name == "from" and len(texts) == 1 \
                        and not texts[0].startswith("..."):
                    arguments = f"({texts[0]} ?? [])"
                return f"({self.access(text, name, True)}?.{arguments} ?? null)"
            return f"{self.access(text, name)}{arguments}"
        if node.origin != self.language:
            return self.guarded_call(callee.text, name, arguments)
        return f"{self.access(callee.text, name)}{arguments}"

    def expr_New(self, node, ctx):
        callee = ctx.callee()
        text = callee.text
        if callee.kind == "super":
            text = f"({self.helper('__super')}(this).constructor)"
        elif callee.kind == "value" and node.origin == self.language:
            text = f"({text})"
        elif callee.kind == "builtin" and node.origin == self.language:
            text = self.reference(text, node)
            if text == "undefined":
                text = "(undefined)"
        elif callee.kind != "defined":
            if callee.kind == "builtin":
                last = re.split(r"\\|::|\.", text)[-1]
                known = FOREIGN_CLASSES.get(last, last)
                text = known if known in CONSTRUCTORS else self.reference(text, node)
            if text not in CONSTRUCTORS:
                text = f"({self.helper('__constructible')}({text}))"
        return f"(new {text}{self.arguments(node, ctx)})"

    def member(self, node, ctx, safe=False):
        name = node.attrs["name"]
        if name is not None:
            return self.access(ctx.arg("object"), name, safe)
        link = "?." if safe else ""
        return f"{self.target(ctx.arg('object'))}{link}[{ctx.arg('key')}]"

    def expr_PropGet(self, node, ctx):
        safe = node.attrs["safe"] or node.origin != self.language
        text = self.member(node, ctx, safe)
        return f"({text})" if safe else text

    def expr_PropSet(self, node, ctx):
        return self.store(self.member(node, ctx), node.attrs["op"], ctx.arg("value"))

    def expr_Destructure(self, node, ctx):
        keys = node.attrs["keys"]
        targets = ctx.args("targets")
        rest = [f"...{targets[-1]}"] if node.attrs["rest"] else []
        source = ctx.arg("source")
        listed = all(isinstance(k, int) and 0 <= k < 64 for k in keys) \
            and all(a < b for a, b in zip(keys, keys[1:]))
        if listed and (node.origin == self.language or rest):
            items = [""] * (keys[-1] + 1 if keys else 0)
            for key, target in zip(keys, targets):
                items[key] = target
            if node.origin != self.language:
                source = f"{self.helper('__values')}({source})"
            return f"([{', '.join(items + rest)}] = {source})"
        shown = []
        for key, target in zip(keys, targets):
            if isinstance(key, str):
                label = self.key_name(key)
            else:
                label = str(key) if 0 <= key < 10 ** 9 else f"[{integer(key)}]"
                if key < 0:
                    label = f"[-{integer(key)}]"
            shown.append(f"{label}: {target}")
        if node.origin != self.language:
            source = f"({source} ?? [])"
        return f"({{{', '.join(shown + rest)}}} = {source})"

    def expr_Spread(self, node, ctx):
        value = ctx.arg("value")
        return f"...{value}" if node.origin == self.language \
            else f"...{self.helper('__values')}({value})"

    def expr_Unset(self, node, ctx):
        safe = node.origin != self.language
        link = "?." if safe else ""
        text = ctx.arg("target")
        name = node.attrs["name"]
        keys = ctx.args("keys")
        if not keys and name is None:
            return f"({text} = undefined)"
        text += "".join(f"{link}[{k}]" for k in keys)
        if name is not None:
            text = self.access(text, name, safe)
        return f"(delete {text})"

    def emit_Print(self, node, ctx):
        writer = "console.log" if node.attrs["newline"] else self.helper("__write")
        text = f"{writer}({', '.join(ctx.args('values'))});"
        if ctx.used:
            text += "\n" + self.assign(ctx.name, "null", ctx.first)
        return text

    def close_brace(self, node, ctx):
        return "}"

    def open_If(self, node, ctx):
        return f"if ({ctx.cond().expr}) {{"

    def open_ElseIf(self, node, ctx):
        return f"else if ({ctx.cond().expr}) {{"

    def open_Else(self, node, ctx):
        return "else {"

    close_If = close_ElseIf = close_Else = close_brace

    def label(self, ctx):
        return f"__{ctx.label}: " if ctx.label else ""

    def guard(self, cond):
        lines = [cond.pre] if cond.pre else []
        if cond.expr is not None:
            lines.append(f"if (!{cond.expr}) {{\n{self.indent}break;\n}}")
        return "\n".join(lines)

    def block(self, ctx, head, *lines):
        inner = "\n".join(line for line in lines if line)
        return head + ("\n" + ctx.indent(inner) if inner else "")

    def flagged(self, node, ctx, repeated, *lines):
        flag = f"__again{node.nid}"
        head = f"{self.label(ctx)}for (var {flag} = false; ; {flag} = true) {{"
        return self.block(ctx, head, f"if ({flag}) {{\n{ctx.indent(repeated)}\n}}", *lines)

    def open_While(self, node, ctx):
        cond = ctx.cond()
        if cond.pre:
            return self.block(ctx, f"{self.label(ctx)}while (true) {{", self.guard(cond))
        return f"{self.label(ctx)}while ({cond.expr}) {{"

    close_While = close_brace

    def open_DoWhile(self, node, ctx):
        if ctx.cond().pre:
            return self.flagged(node, ctx, self.guard(ctx.cond()))
        return f"{self.label(ctx)}do {{"

    def close_DoWhile(self, node, ctx):
        return "}" if ctx.cond().pre else f"}} while ({ctx.cond().expr});"

    def header_steps(self, text):
        declared = []
        steps = []
        for line in text.split("\n"):
            tokens = tokenize(line)
            if not tokens or base.RAW_NEWLINE in line or tokens[-1].text != ";":
                return [], None
            start = tokens[0].text == "var"
            body = tokens[start:-1]
            if len(body) < 3 or not VARIABLE.match(body[0].text) \
                    or body[1].text not in ASSIGNING or any(t.text == ";" for t in body):
                return [], None
            if start:
                declared.append(body[0].text)
            steps.append(line[body[0].start:body[-1].end])
        return declared, steps

    def open_For(self, node, ctx):
        cond, step = ctx.cond(), ctx.step()
        declared, steps = [], step.exprs or []
        if step.exprs is None and step.stmts:
            declared, steps = self.header_steps(step.stmts)
        if steps is None:
            return self.flagged(node, ctx, step.stmts, self.guard(cond))
        start = f"var {', '.join(declared)}" if declared else ""
        steps = ", ".join(steps)
        if cond.pre:
            head = f"{self.label(ctx)}for ({start}; ; {steps}) {{"
            return self.block(ctx, head, self.guard(cond))
        return f"{self.label(ctx)}for ({start}; {cond.expr or ''}; {steps}) {{"

    close_For = close_brace

    def open_ForEach(self, node, ctx):
        source = ctx.arg("iterable")
        params = ctx.params()
        keys = [p for p in params if p.role == "key"][:1]
        values = [p for p in params if p.role != "key"]
        label = self.label(ctx)
        entry = f"__entry{node.nid}"
        if keys and not values:
            return f"{label}for ({'var ' if keys[0].first else ''}{keys[0].name} in {source}) {{"
        by_ref = node.attrs["by_ref"] and values
        if by_ref and not keys:
            source = f"{self.helper('__entries')}({source})"
            texts = [f"{entry}[1]"] + ["undefined"] * (len(values) - 1)
        elif keys:
            source = f"{self.helper('__entries')}({source})"
            texts = [f"{entry}[0]", f"{entry}[1]"] + ["undefined"] * (len(values) - 1)
        else:
            if node.origin != self.language:
                source = f"{self.helper('__values')}({source})"
            if len(values) == 1:
                binding = f"{'var ' if values[0].first else ''}{values[0].name}"
                return f"{label}for ({binding} of {source}) {{"
            texts = [f"Object({entry})[{i}]" for i in range(len(values))]
        lines = [self.assign(p.name, t, p.first) for p, t in zip(keys + values, texts)]
        if by_ref:
            lines.append("try {")
        return self.block(ctx, f"{label}for (var {entry} of {source}) {{", *lines)

    def close_ForEach(self, node, ctx):
        value = next((p.name for p in ctx.params() if p.role != "key"), None)
        if not node.attrs["by_ref"] or value is None:
            return "}"
        store = f"{self.helper('__write_back')}({ctx.arg('iterable')}, " \
            f"__entry{node.nid}[0], {value});"
        return f"{ctx.indent(f'}} finally {{{chr(10)}{ctx.indent(store)}{chr(10)}}}')}\n}}"

    def open_Switch(self, node, ctx):
        return f"{self.label(ctx)}switch ({ctx.arg('subject')}) {{"

    close_Switch = close_brace

    def open_Case(self, node, ctx):
        return f"case {ctx.arg('test')}:"

    def close_Case(self, node, ctx):
        return ""

    def open_Default(self, node, ctx):
        return "default:"

    close_Default = close_Case

    def open_Try(self, node, ctx):
        return "try {"

    close_Try = close_brace

    def sole_catch(self, node, ctx):
        return not node.attrs["types"] and all(
            n is None or n.KIND != "Catch" for n in (ctx.chain_prev, ctx.chain_next))

    def matches(self, name, error, node, ctx):
        found = next((n for _, n in sorted(ctx.program.nodes.items())
                      if n.KIND == "Class" and n.attrs["name"] == name), None)
        if found is not None:
            root = ctx._lifter.names[found.nid]
        else:
            root = re.split(r"\\|::|\.", name)[-1]
            if node.origin != self.language:
                root = FOREIGN_CLASSES.get(root, root)
            root = self.member_name(root)
        return f'(typeof {root} === "function" && {error} instanceof {root})'

    def open_Catch(self, node, ctx):
        error = f"__e{node.structural[0]}"
        lines = [self.assign(p.name, error, p.first) for p in ctx.params()]
        head = f"catch ({error}) {{"
        if self.sole_catch(node, ctx):
            return self.block(ctx, head, *lines)
        tests = [self.matches(t, error, node, ctx) for t in node.attrs["types"]
                 if isinstance(t, str)]
        branch = f"if ({' || '.join(tests) if tests else 'true'}) {{"
        if ctx.chain_prev is not None and ctx.chain_prev.KIND == "Catch":
            return self.block(ctx, f"else {branch}", *lines)
        return self.block(ctx, f"{head}\n{branch}", *lines)

    def close_Catch(self, node, ctx):
        if self.sole_catch(node, ctx) \
                or ctx.chain_next is not None and ctx.chain_next.KIND == "Catch":
            return "}"
        return f"}}\nelse {{\n{ctx.indent(f'throw __e{node.structural[0]};')}\n}}\n}}"

    def open_Finally(self, node, ctx):
        return "finally {"

    close_Finally = close_brace

    def signature(self, ctx, params=None):
        params = ctx.params() if params is None else params
        seen = set()
        head = []
        lines = []
        keywords = []
        keyword_rest = []
        rest = None
        trailing = []
        slot = None
        for position, param in enumerate(params):
            name = param.name
            if name in seen:
                name = f"__dup{position}"
            seen.add(name)
            default = f" = {param.default}" if param.default is not None else ""
            if param.role == "keyword":
                keywords.append(f"{self.key_name(param.key)}: {name}{default}")
            elif param.role == "keyword_rest":
                if keyword_rest:
                    lines.append(self.assign(name, "{}", True))
                else:
                    keyword_rest.append(f"...{name}")
            elif param.role == "rest" and rest is None:
                rest = name
                continue
            elif rest is not None:
                trailing.append((param, name))
                continue
            else:
                head.append(f"{name}{default}")
                continue
            if slot is None:
                slot = len(head) if rest is None else -1
                if rest is None:
                    head.append(None)
                else:
                    trailing.append((None, None))
        pattern = f"{{{', '.join(keywords + keyword_rest)}}}"
        if slot is not None and slot >= 0:
            head[slot] = f"{pattern} = {{}}"
            if rest is None:
                return f"({', '.join(head)})", lines
        if rest is not None:
            head.append(f"...{rest}")
        for param, name in reversed(trailing):
            if param is None:
                taken = f"{self.helper('__take')}({rest}, \"object\")"
                lines.append(f"var {pattern} = {taken} ?? {{}};")
            elif param.role == "block":
                taken = f"{self.helper('__take')}({rest}, \"function\")"
                lines.append(self.assign(name, taken, True))
            else:
                default = param.default if param.default is not None else "undefined"
                lines.append(self.assign(name, f"{rest}.length ? {rest}.pop() : {default}", True))
        return f"({', '.join(head)})", lines

    def words(self, program):
        if self._opaque_words[0] is not program:
            found = set()
            for node in program.nodes.values():
                if node.KIND == "Opaque":
                    found.update(node.attrs["names"])
                    found.update(re.findall(r"[\w$]+", node.attrs["text"]))
            self._opaque_words = (program, frozenset(found))
        return self._opaque_words[1]

    def open_Func(self, node, ctx):
        name = ctx.def_name()
        text, lines = self.signature(ctx)
        head = f"{'async ' if node.attrs['async'] else ''}function" \
            f"{'*' if node.attrs['generator'] else ''} {name}{text} {{"
        if name in self.words(ctx.program):
            head = f"var {name} = {head}"
        return self.block(ctx, head, *lines)

    def close_Func(self, node, ctx):
        return "};" if ctx.def_name() in self.words(ctx.program) else "}"

    def open_Closure(self, node, ctx):
        text, lines = self.signature(ctx)
        flag = "async " if node.attrs["async"] else ""
        if is_arrow(node):
            head = f"{flag}{text} => {{"
        else:
            head = f"{flag}function{'*' if node.attrs['generator'] else ''} {text} {{"
        head = f"{'var ' if ctx.first else ''}{ctx.name} = {head}"
        return self.block(ctx, head, *lines)

    def close_Closure(self, node, ctx):
        return "};"

    def open_Class(self, node, ctx):
        name = ctx.def_name()
        parent = ctx.parent_class()
        heritage = ""
        if parent is not None:
            text = parent.text
            if parent.kind == "builtin":
                text = self.reference(text, node)
                if node.origin == self.language and text != "undefined":
                    root = text.split(".")[0]
                    text = f'typeof {root} === "undefined" ? undefined : {text}'
            heritage = f" extends {self.helper('__parent')}({text})"
        lines = []
        for prop in ctx.props():
            static = prop.member != "instance"
            label = self.definition_key(prop.name, static, True)
            default = prop.default
            if default is None and node.origin != self.language:
                default = "null"
            value = f" = {default}" if default is not None else ""
            lines.append(f"{'static ' if static else ''}{label}{value};")
        return self.block(ctx, f"var {name} = class {name}{heritage} {{", *lines)

    def close_Class(self, node, ctx):
        return "};"

    def definition_key(self, name, static, prop=False):
        if name == "prototype" and static:
            return "prototype_"
        if name == "#constructor" or name == "constructor" and (prop or not static):
            return f"[{quote(name)}]"
        return self.key_name(name)

    def open_Method(self, node, ctx):
        klass = ctx._lifter.frame.node
        attrs = node.attrs
        params = ctx.params()
        lines = []
        if self.is_constructor(ctx, node, klass):
            head = "constructor"
            if self.is_derived(klass) and node.origin != self.language \
                    and node.nid not in self._super_calls:
                lines.append("super(...arguments);")
        else:
            special = attrs["async"] or attrs["generator"]
            accessor = {"getter": "get ", "setter": "set "}.get(attrs["role"], "")
            head = f"{'static ' if attrs['static'] else ''}"
            if special or not accessor:
                head += f"{'async ' if attrs['async'] else ''}{'*' if attrs['generator'] else ''}"
            else:
                head += accessor
                kept = params[:1] if accessor == "set " else []
                lines.extend(self.assign(p.name, p.default or "undefined", True)
                             for p in params[len(kept):]
                             if not kept or p.name != kept[0].name)
                params = [p._replace(role="positional") for p in kept]
            name = "__constructor" if attrs["role"] == "constructor" else attrs["name"]
            head += self.definition_key(name, attrs["static"])
            if accessor == "set " and not special and not params:
                return self.block(ctx, f"{head}(__value) {{", *lines)
        text, prologue = self.signature(ctx, params)
        return self.block(ctx, f"{head}{text} {{", *(prologue + lines))

    close_Method = close_brace

    def emit_Return(self, node, ctx):
        value = ctx.arg("value")
        return "return;" if value is None else f"return {value};"

    def jump(self, word, ctx):
        return f"{word} __{ctx.label};" if ctx.label else f"{word};"

    def emit_Break(self, node, ctx):
        return self.jump("break", ctx)

    def emit_Continue(self, node, ctx):
        return self.jump("continue", ctx)

    def emit_LabeledJump(self, node, ctx):
        return self.jump(node.attrs["jump"], ctx)

    def emit_Throw(self, node, ctx):
        return f"throw {ctx.arg('value')};"

    def expr_GenYield(self, node, ctx):
        value, key = ctx.arg("value"), ctx.arg("key")
        if node.attrs["delegate"]:
            return f"(yield* {value or '[]'})"
        if key is not None:
            return f"(yield [{key}, {value}])"
        return f"(yield {value})" if value is not None else "(yield)"

    def expr_Await(self, node, ctx):
        return f"(await {ctx.arg('value')})"

    def expr_TypeOf(self, node, ctx):
        return f"(typeof {ctx.arg('value')})"

    def expr_RegexLit(self, node, ctx):
        pattern, flags = node.attrs["pattern"], node.attrs["flags"]
        if node.origin == "ruby":
            flags = "m" + ("i" if "i" in flags else "") + ("s" if "m" in flags else "")
        flags = "".join(dict.fromkeys(f for f in flags if f in "dgimsuvy"))
        if "u" in flags and "v" in flags:
            flags = flags.replace("v", "")
        literal = re.sub(r"\\.|/", lambda m: "\\/" if m.group() == "/" else m.group(), pattern)
        if "v" not in flags and SAFE_REGEX.match(literal):
            return f"/{literal}/{flags}"
        return f"{self.helper('__regex')}({quote(pattern)}, {quote(flags)})"

    def expr_NativeHint(self, node, ctx):
        name = re.sub(r"[^A-Za-z0-9_]", "_", node.attrs["name"])
        self._natives.add(name)
        self.helper("__native")
        feeds = ", ".join([ctx.arg("function")] + ctx.args())
        call = f"__native_{name}"
        return f'(typeof {call} === "function" ? {call}({feeds}) : undefined)'

    def bindings(self, node, ctx):
        found = {}
        for position, (name, text) in enumerate(zip(node.attrs["names"], ctx.args("uses"))):
            feed = ctx.operand("uses", position)
            if not IDENTIFIER.match(name) or name in RESERVED or name in ("arguments", "eval") \
                    or name == text or name in found:
                continue
            if feed.KIND in ("Func", "Class") and ctx._lifter.names[feed.nid] == name:
                continue
            found[name] = text
        return found

    def inlinable(self, node, ctx, wrapped):
        found = survey(node.attrs["text"])
        if found is None:
            return None
        place = self.place(ctx)
        met = {
            "return": place.function and not wrapped,
            "yield": place.generator and not wrapped,
            "await": place.is_async and not wrapped,
            "super": place.method,
            "super_call": place.constructor is not None,
            "target": place.plain,
        }
        if any(not met[need] for need in found.needs) or place.strict and not found.strict_ok:
            return None
        if node.attrs["is_expr"] and (
                found.starts > 1 or found.first in STATEMENT_WORDS or found.first == "..."
                or found.last not in (")", "]", "}", "++", "--", ";")
                and not re.search(r"[\w$\"'`/.]\Z", found.last)):
            return None
        if "super_call" in found.needs:
            self._super_calls.add(place.constructor)
        return found

    def expression_text(self, text):
        tokens = tokenize(text)
        while tokens and tokens[-1].text == ";":
            tokens.pop()
        return text[tokens[0].start:tokens[-1].end] if tokens else "undefined"

    def attempt(self, text, keep=""):
        swallow = "if (!(error instanceof SyntaxError)) {\n" + self.indent + "throw error;\n}"
        return f"try {{\n{self.indent}{keep}eval({quote(text)});\n}}\n" \
            f"catch (error) {{\n{swallow}\n}}"

    def writes(self, text, name):
        tokens = tokenize(text)
        if tokens is None:
            return True
        for index, token in enumerate(tokens):
            before = tokens[index - 1].text if index else ""
            after = tokens[index + 1].text if index + 1 < len(tokens) else ""
            if token.text == "eval" or token.text in ("]", "}") and after in ("=", "of", "in"):
                return True
            if token.text == name and (after in ASSIGNING or after in ("++", "--", "of", "in")
                                       or before in ("++", "--", "var", "let", "const", "class",
                                                     "function", "*", "]")):
                return True
            if token.kind == "word" and "\\" in token.text:
                return True
        return False

    def emit_Opaque(self, node, ctx):
        bound = self.bindings(node, ctx)
        opening = [self.assign(name, text, True) for name, text in bound.items()]
        lines = []
        found = self.inlinable(node, ctx, False)
        text = node.attrs["text"]
        value = None
        if found is None:
            if node.attrs["is_expr"]:
                lines.append(self.assign(ctx.name, "undefined", ctx.first))
                lines.append(self.attempt(text, f"{ctx.name} = "))
            else:
                lines.append(self.attempt(text))
                value = "undefined"
        elif node.attrs["is_expr"]:
            lines.append(self.assign(ctx.name, f"({self.expression_text(text)})", ctx.first))
        else:
            value = "undefined"
            if found.hoisted:
                lines.append(found.hoisted)
            if found.text:
                lead = ";" if found.first[:1] in ("'", '"') else ""
                tail = "" if found.last in (";", "}") else "\n;"
                lines.append(f"{lead}{found.text}{tail}")
        back = [self.assign(target, name, False) for name, target in bound.items()
                if self.writes(text, name)]
        if back:
            body, back = ctx.indent(ctx.raw("\n".join(lines))), ctx.indent("\n".join(back))
            lines = [f"try {{\n{body}\n}} finally {{\n{back}\n}}"]
        if value is not None and ctx.used:
            lines.append(self.assign(ctx.name, value, ctx.first))
        return ctx.raw("\n".join(opening + lines))

    def expr_Opaque(self, node, ctx):
        bound = self.bindings(node, ctx)
        found = self.inlinable(node, ctx, bool(bound))
        text = node.attrs["text"]
        back = "".join(f"{target} = {name}; " for name, target in bound.items()
                       if self.writes(text, name))
        names = ", ".join(bound)
        feeds = ", ".join(bound.values())
        if found is not None and node.attrs["is_expr"]:
            inner = f"({self.expression_text(text)})"
            if not bound:
                return ctx.raw(inner)
            body = f"try {{ return {inner}; }} finally {{ {back}}}"
        else:
            body = f"try {{ return eval({quote(text)}); }} catch (error) {{ " \
                f"if (!(error instanceof SyntaxError)) {{ throw error; }} }} finally {{ {back}}}"
        return ctx.raw(f"(({names}) => {{ {body} }})({feeds})")


def lift_program(program, pool=None, resolver=None):
    return base.lift(program, "js", Emitter(), pool, resolver)


def main(argv):
    if len(argv) != 1:
        print("usage: python3 -m lifting.js <program.json>", file=sys.stderr)
        return 2
    sys.stdout.write(lift_program(Program.load(argv[0])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

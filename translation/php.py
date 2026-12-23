import argparse
import base64
import json
import os
import random
import re
import subprocess
import sys
import tempfile
from collections import Counter, namedtuple

from nodes.dialect_php import MAGIC, SUPERGLOBALS
from nodes.validate import validate
from translation.builder import Builder
from translation.errors import TranslationError

HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "parsers", "php", "parse.php")
PARSE_TIMEOUT = 30
RECURSION = 60000
MAX_PASSES = 400

ABSTRACT = 16
FINAL = 32
STATIC = 8
VISIBILITY = {2: "protected", 4: "private"}

BINARY = {
    "Plus": "add", "Minus": "sub", "Mul": "mul", "Div": "div", "Mod": "mod", "Pow": "pow",
    "Concat": "concat", "BitwiseAnd": "bit_and", "BitwiseOr": "bit_or", "BitwiseXor": "bit_xor",
    "ShiftLeft": "shl", "ShiftRight": "shr", "Equal": "eq", "NotEqual": "ne",
    "Identical": "strict_eq", "NotIdentical": "strict_ne", "Smaller": "lt",
    "SmallerOrEqual": "le", "Greater": "gt", "GreaterOrEqual": "ge", "Spaceship": "cmp",
    "LogicalXor": "xor", "BooleanAnd": "and", "LogicalAnd": "and", "BooleanOr": "or",
    "LogicalOr": "or", "Coalesce": "coalesce",
}
CASTS = {"Array": "array", "Bool": "bool", "Double": "float", "Int": "int", "Object": "object",
         "String": "str"}
UPDATES = {"Expr_PreInc": "pre_inc", "Expr_PreDec": "pre_dec", "Expr_PostInc": "post_inc",
           "Expr_PostDec": "post_dec"}
INCLUDES = {1: "include", 2: "include_once", 3: "require", 4: "require_once"}
CONSTANTS = {"PHP_INT_MAX": "INT_MAX", "PHP_INT_MIN": "INT_MIN", "PHP_FLOAT_MAX": "FLOAT_MAX",
             "PHP_FLOAT_EPSILON": "FLOAT_EPSILON", "NAN": "NAN", "INF": "INF"}
WORDS = {"true": True, "false": False, "null": None}

ROUTINES = ("Stmt_Function", "Stmt_ClassMethod", "Expr_Closure", "Expr_ArrowFunction")
CLASS_LIKE = ("Stmt_Class", "Stmt_Interface", "Stmt_Trait", "Stmt_Enum")
CHAIN = ("Expr_Variable", "Static_Alias", "Expr_ArrayDimFetch", "Expr_PropertyFetch",
         "Expr_NullsafePropertyFetch", "Expr_StaticPropertyFetch", "Expr_MethodCall",
         "Expr_NullsafeMethodCall")
LAZY = {"Expr_BinaryOp_BooleanAnd", "Expr_BinaryOp_BooleanOr", "Expr_BinaryOp_LogicalAnd",
        "Expr_BinaryOp_LogicalOr", "Expr_BinaryOp_Coalesce"}
RISKY = {"Expr_BinaryOp_Div", "Expr_BinaryOp_Mod", "Expr_BinaryOp_ShiftLeft",
         "Expr_BinaryOp_ShiftRight", "Expr_BinaryOp_Pipe"}
PURE = {"Scalar_Int", "Scalar_Float", "Scalar_String", "Scalar_InterpolatedString",
        "InterpolatedStringPart", "Expr_Variable", "Expr_Array", "ArrayItem", "Expr_BooleanNot",
        "Expr_BitwiseNot", "Expr_UnaryMinus", "Expr_UnaryPlus", "Expr_Isset", "Expr_Empty",
        "Expr_Ternary", "Identifier"}
WRITERS = {"Expr_Assign", "Expr_AssignRef", "Expr_List"} | set(UPDATES)
LOST_INTERFACES = {"traversable", "iterator", "iteratoraggregate", "arrayaccess", "countable",
                   "serializable", "stringable", "jsonserializable", "outeriterator",
                   "recursiveiterator", "seekableiterator", "splobserver", "splsubject"}
CALLBACK_TAKERS = {
    "array_map", "array_filter", "array_walk", "array_walk_recursive", "array_reduce", "usort",
    "uasort", "uksort", "call_user_func", "call_user_func_array", "is_callable",
    "register_shutdown_function", "set_error_handler", "set_exception_handler", "ob_start",
    "spl_autoload_register", "iterator_apply", "preg_replace_callback", "array_udiff",
    "array_uintersect", "array_diff_ukey", "array_intersect_ukey", "forward_static_call",
    "register_tick_function"}

PLACES = ("Expr_ArrayDimFetch", "Expr_PropertyFetch", "Expr_StaticPropertyFetch", "Static_Alias")
REFERENCE_TAKERS = {
    **{name: (0,) for name in (
        "sort", "rsort", "usort", "uasort", "uksort", "ksort", "krsort", "asort", "arsort",
        "array_push", "array_pop", "array_shift", "array_unshift", "array_splice", "array_walk",
        "array_walk_recursive", "array_multisort", "shuffle", "natsort", "natcasesort", "end",
        "reset", "next", "prev", "settype")},
    "preg_match": (2,), "preg_match_all": (2,), "similar_text": (2,), "str_replace": (3,),
}

Place = namedtuple("Place", "kind name base keys append obj key member",
                   defaults=(None, None, (), False, None, None, "instance"))
Known = namedtuple("Known", "name nid node")


class Unsupported(Exception):
    pass


class Restart(Exception):
    pass


class Memory:
    def __init__(self):
        self.forced = {}
        self.missing = {}
        self.skipped = set()
        self.faults = Counter()
        self.opaques = Counter()


class Frame:
    def __init__(self, key):
        self.key = key
        self.targets = []


def parse(path):
    command = ["php", "-d", "display_errors=stderr", "-d", "memory_limit=1G", HELPER, path]
    try:
        done = subprocess.run(command, capture_output=True, timeout=PARSE_TIMEOUT,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as error:
        raise TranslationError("the parser timed out") from error
    except OSError as error:
        raise TranslationError(f"cannot run the parser: {error.strerror}") from error
    if done.returncode != 0:
        lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise TranslationError(f"parse error: {lines[0] if lines else 'no message'}")
    try:
        return json.loads(done.stdout)
    except ValueError as error:
        raise TranslationError("the parser printed invalid JSON") from error


def value_of(value):
    if isinstance(value, dict):
        if "base64" in value:
            return base64.b64decode(value["base64"])
        if "float" in value:
            return float(value["float"])
    return value


def text_of(value):
    value = value_of(value)
    return value.decode("latin-1") if isinstance(value, bytes) else value


def label(node):
    return text_of(node["name"])


def is_node(value, *kinds):
    return isinstance(value, dict) and value.get("nodeType") in kinds


def is_name(value):
    return is_node(value, "Name", "Name_FullyQualified", "Name_Relative")


def simple_variable(node):
    return is_node(node, "Expr_Variable") and (
        isinstance(node["name"], str) or "base64" in node["name"])


def children(node):
    for value in node.values():
        if isinstance(value, dict):
            if "nodeType" in value:
                yield value
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict) and "nodeType" in item:
                    yield item


def walk(node, stop=()):
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        if current is node or current["nodeType"] not in stop:
            stack.extend(reversed(list(children(current))))


def last_part(name):
    return name.rsplit("\\", 1)[-1]


def written_names(target):
    if target is None:
        return
    kind = target["nodeType"]
    if kind in ("Expr_List", "Expr_Array"):
        for item in target["items"]:
            if item is not None:
                yield from written_names(item["value"])
    elif kind in ("Expr_ArrayDimFetch", "Expr_PropertyFetch"):
        yield from written_names(target["var"])
    elif kind == "Expr_Variable" and simple_variable(target):
        yield label(target)


def literal_key(node):
    if is_node(node, "Scalar_Int"):
        return node["value"]
    if is_node(node, "Expr_UnaryMinus") and is_node(node["expr"], "Scalar_Int"):
        return -node["expr"]["value"]
    if is_node(node, "Scalar_String"):
        value = value_of(node["value"])
        if isinstance(value, bytes):
            return None
        if re.fullmatch(r"0|-?[1-9][0-9]{0,17}", value):
            return int(value)
        return value
    return None


def rewrite_statics(node, names, key):
    kind = node["nodeType"]
    if kind == "Expr_Variable" and simple_variable(node) and label(node) in names:
        node["nodeType"] = "Static_Alias"
        node["key"] = key
        return
    if kind == "Expr_Closure":
        node["aliased"] = {label(u["var"]): key for u in node["uses"] if label(u["var"]) in names}
        return
    if kind in ("Stmt_Function", "Stmt_Class", "Stmt_Static"):
        return
    if kind == "Expr_ArrowFunction":
        names = names - {label(p["var"]) for p in node["params"]}
    for child in children(node):
        rewrite_statics(child, names, key)


def normalize(statements):
    key = 0
    for statement in statements:
        for node in walk(statement):
            if node["nodeType"] not in ROUTINES or not node.get("stmts"):
                continue
            found = {}
            for inner in node["stmts"]:
                for item in walk(inner, ROUTINES + CLASS_LIKE):
                    if item["nodeType"] == "Stmt_Static":
                        for var in item["vars"]:
                            found[label(var["var"])] = var["default"]
            if found:
                key += 1
                node["statics"] = found
                node["key"] = key
                for inner in node["stmts"]:
                    rewrite_statics(inner, set(found), key)


class Lowering:
    def __init__(self, statements, source, memory):
        self.statements = statements
        self.source = source
        self.memory = memory
        self.b = Builder("php")
        self.frames = [Frame(0)]
        self.classes = []
        self.emitted = set()
        self.created = {}
        self.placed = set()
        self.static_classes = {}
        self.functions = {}
        self.types = {}
        self.constants = {}
        self.aliases = {}
        self.pure_memo = {}
        self.effect_memo = {}
        self.fixed = 0
        self.quiet = False
        self.anonymous = 0
        self.stopped = False
        memory.opaques = Counter()

    @property
    def frame(self):
        return self.frames[-1]

    def run(self):
        self.survey(self.statements)
        for node in list(self.functions.values()) + list(self.types.values()):
            if node["nodeType"] in ("Stmt_Function", "Stmt_Class"):
                self.definition(node)
        self.declare_missing(0)
        self.block(self.statements)
        unplaced = set(self.created) - self.placed
        if unplaced:
            self.memory.skipped |= unplaced
            raise Restart
        if self.memory.missing.pop("fresh", False):
            raise Restart
        if not self.b.program.root.items:
            raise TranslationError("the program is empty")
        program = self.b.finish()
        program.prune()
        problems = validate(program)
        if problems:
            raise TranslationError("invalid SeqIR", problems)
        return program

    def survey(self, statements):
        for statement in statements:
            for node in walk(statement):
                kind = node["nodeType"]
                if kind in CLASS_LIKE and node["name"] is not None:
                    self.types.setdefault(label(node["name"]).lower(), node)
                elif kind == "Stmt_Function":
                    self.functions.setdefault(label(node["name"]).lower(), node)
                elif kind == "Stmt_Const":
                    for item in node["consts"]:
                        self.constants[label(item["name"])] = item["value"]
                elif kind in ("Stmt_Use", "Stmt_GroupUse"):
                    prefix = label(node["prefix"]) + "\\" if kind == "Stmt_GroupUse" else ""
                    for item in node["uses"]:
                        full = prefix + label(item["name"])
                        short = label(item["alias"]) if item["alias"] else last_part(full)
                        self.aliases[short.lower()] = full

    def usable(self, node):
        return id(node) not in self.memory.forced and id(node) not in self.memory.skipped

    def definition(self, node):
        if id(node) in self.created:
            return self.created[id(node)]
        if not self.usable(node):
            return None
        name = label(node["name"])
        if node["nodeType"] == "Stmt_Function":
            nid = self.b.control("Func", name=name, by_ref=node["byRef"],
                                 generator=self.is_generator(node))
            if self.b.lookup_func(name) is None:
                self.b.declare_func(name, nid)
        else:
            if self.class_problem(node):
                return None
            nid = self.class_control(node, name)
        self.created[id(node)] = nid
        return nid

    def class_control(self, node, name):
        self.created[id(node)] = None
        parent, links = None, ()
        if node["extends"] is not None:
            known = self.resolve_class(node["extends"])
            parent = known.name
            if known.nid is not None:
                links = (known.nid,)
        del self.created[id(node)]
        props, _ = self.properties(node)
        nid = self.b.control("Class", (), links, name=name, parent=parent, props=props,
                             abstract=bool(node["flags"] & ABSTRACT),
                             final=bool(node["flags"] & FINAL))
        if self.b.lookup_class(name) is None:
            self.b.declare_class(name, nid)
        return nid

    def trait_members(self, node, seen=()):
        members = []
        for member in node["stmts"]:
            if member["nodeType"] != "Stmt_TraitUse":
                members.append(member)
                continue
            if member["adaptations"]:
                return None
            for name in member["traits"]:
                trait = self.types.get(last_part(self.full_name(name)).lower())
                if not is_node(trait, "Stmt_Trait") or id(trait) in seen:
                    return None
                inner = self.trait_members(trait, seen + (id(trait),))
                if inner is None:
                    return None
                members.extend(m for m in inner if not (
                    m["nodeType"] == "Stmt_ClassMethod" and m["flags"] & ABSTRACT))
        own = {id(m) for m in node["stmts"]}
        return sorted(members, key=lambda m: id(m) not in own)

    def class_problem(self, node):
        members = self.trait_members(node)
        if members is None:
            return "Stmt_TraitUse"
        for member in members:
            if member.get("hooks") or any(p.get("hooks") for p in member.get("params") or ()):
                return "PropertyHook"
        return None

    def members(self, node, kind):
        return [m for m in self.trait_members(node) if m["nodeType"] == kind]

    def methods(self, node):
        found = {}
        for method in self.members(node, "Stmt_ClassMethod"):
            found.setdefault(label(method["name"]).lower(), method)
        return found

    def properties(self, node):
        entries = {}

        def add(name, member, flags, default):
            entries.setdefault((name, member == "const"),
                               (name, member, VISIBILITY.get(flags & 6, "public"), default))

        for group in self.members(node, "Stmt_ClassConst"):
            for item in group["consts"]:
                add(label(item["name"]), "const", group["flags"], item["value"])
        for group in self.members(node, "Stmt_Property"):
            member = "static" if group["flags"] & STATIC else "instance"
            for item in group["props"]:
                add(label(item["name"]), member, group["flags"], item["default"])
        maker = self.methods(node).get("__construct")
        for param in maker["params"] if maker else ():
            if param["flags"]:
                add(label(param["var"]), "instance", param["flags"], None)
        props, defaults = [], []
        for name, member, visibility, default in entries.values():
            props.append({"name": name, "member": member, "visibility": visibility,
                          "default": None if default is None else len(defaults)})
            if default is not None:
                defaults.append(default)
        return props, defaults

    def is_generator(self, node):
        return any(item["nodeType"] in ("Expr_Yield", "Expr_YieldFrom")
                   for inner in node["stmts"] or () for item in walk(inner, ROUTINES + CLASS_LIKE)
                   if item["nodeType"] not in ROUTINES + CLASS_LIKE)

    def slice(self, node):
        return self.source[node["start"]:node["end"] + 1].decode("utf-8", "replace")

    def emit(self, nid):
        if self.b.node(nid).CATEGORY != "control":
            self.emitted.add(nid)
            self.b.emit(nid)
        return nid

    def bind(self, name, nid):
        if nid in self.emitted:
            nid = self.b.data("Assign", (nid,))
        return self.b.bind(name, nid)

    def hold(self, nid):
        name = self.b.temp()
        if nid in self.emitted:
            nid = self.b.data("Assign", (nid,))
        self.b.bind(name, nid, local=True)
        return name

    def declare_missing(self, key):
        for name in self.memory.missing.get(key, ()):
            if self.b.lookup(name) is None:
                self.b.declare(name, local=True)

    def read(self, name):
        found = self.b.lookup(name)
        if found is not None:
            return found
        if self.frame.targets and not name.startswith("%"):
            names = self.memory.missing.setdefault(self.frame.key, [])
            if name not in names:
                names.append(name)
                self.memory.missing["fresh"] = True
        self.b.declare(name)
        return self.b.lookup(name)

    def self_ref(self):
        return self.b.data("VarRef", scope="self", name="self")

    def named_constant(self, name):
        return self.b.data("VarRef", scope="constant", name=name)

    def is_pure(self, node):
        if id(node) not in self.pure_memo:
            self.pure_memo[id(node)] = self.compute_pure(node)
        return self.pure_memo[id(node)]

    def compute_pure(self, node):
        kind = node["nodeType"]
        if kind == "Expr_ConstFetch":
            name = label(node["name"])
            return name.lower() in WORDS or name in CONSTANTS
        if kind == "Expr_Variable":
            return simple_variable(node)
        if kind == "ArrayItem" and (node["byRef"] or node["unpack"]):
            return False
        known = kind in PURE or kind.startswith("Scalar_MagicConst") \
            or (kind.startswith("Expr_BinaryOp") and kind not in RISKY) \
            or (kind.startswith("Expr_Cast") and kind != "Expr_Cast_Object")
        return known and all(self.is_pure(child) for child in children(node))

    def effects(self, node):
        if id(node) not in self.effect_memo:
            self.effect_memo[id(node)] = self.compute_effects(node)
        return self.effect_memo[id(node)]

    def compute_effects(self, node):
        kind = node["nodeType"]
        if kind in ROUTINES + CLASS_LIKE:
            return False, frozenset()
        hoists, names = False, set()
        if kind in WRITERS or kind.startswith("Expr_AssignOp"):
            hoists = True
            names.update(written_names(node if kind == "Expr_List" else node["var"]))
        elif kind in ("Expr_Match", "Expr_Throw"):
            hoists = True
        elif kind in LAZY:
            hoists = not self.is_pure(node["right"])
        elif kind == "Expr_Ternary":
            hoists = not self.is_pure(node["else"]) \
                or (node["if"] is not None and not self.is_pure(node["if"]))
        for child in children(node):
            inner, written = self.effects(child)
            hoists = hoists or inner
            names |= written
        return hoists, frozenset(names)

    def shares(self, name, entry):
        found = self.b.lookup(name)
        return found is not None and self.b.node(found).var == entry.var

    def freeze(self, nid, node, hoists, names, copy=True):
        entry = self.b.node(nid)
        if not hoists or entry.CATEGORY != "data":
            return nid
        if copy and any(self.shares(name, entry) for name in names):
            return self.emit(self.b.data("Assign", (nid,)))
        if simple_variable(node) or entry.KIND == "Literal":
            return nid
        return self.emit(nid)

    def sequence(self, nodes, copy=True):
        later = []
        hoists, names = False, frozenset()
        for node in reversed(nodes):
            later.append((hoists, names))
            inner, written = self.effects(node)
            hoists, names = hoists or inner, names | written
        later.reverse()
        return [self.freeze(self.expr(node), node, *after, copy=copy)
                for node, after in zip(nodes, later)]

    def constant(self, node):
        self.fixed += 1
        try:
            return self.expr(node)
        finally:
            self.fixed -= 1

    def mentioned(self, node):
        names, statics = {}, {}

        def visit(current):
            kind = current["nodeType"]
            if kind in ("Stmt_Function",) + CLASS_LIKE:
                return
            if kind == "Expr_Closure":
                for use in current["uses"]:
                    names[label(use["var"])] = True
                return
            if kind == "Expr_Variable" and simple_variable(current):
                names[label(current)] = True
            elif kind == "Static_Alias":
                statics[label(current)] = current
            for child in children(current):
                visit(child)

        visit(node)
        for name, alias in statics.items():
            self.bind(name, self.load(self.place(alias)))
            names[name] = True
        kept = [n for n in names if n != "this" and n not in SUPERGLOBALS]
        for name in kept:
            self.read(name)
        return kept

    def opaque(self, node, is_expr, cause=None):
        self.memory.opaques[cause or node["nodeType"]] += 1
        return self.b.opaque(self.slice(node), uses=self.mentioned(node), is_expr=is_expr)

    def full_name(self, name):
        text = label(name)
        if name["nodeType"] == "Name":
            head, _, rest = text.partition("\\")
            full = self.aliases.get(head.lower())
            if full is not None:
                return f"{full}\\{rest}" if rest else full
        return text

    def resolve_class(self, name):
        text = label(name)
        word = text.lower()
        if word in ("self", "static", "parent"):
            if not self.classes:
                return Known(word, None, None)
            current = self.classes[-1]
            if word != "parent":
                return current
            if current.node["extends"] is None:
                raise Unsupported("parent of a class without one")
            return self.resolve_class(current.node["extends"])
        full = self.full_name(name).lstrip("\\")
        node = self.types.get(last_part(full).lower())
        if node is None:
            return Known(full, None, None)
        short = label(node["name"])
        nid = self.definition(node) if node["nodeType"] == "Stmt_Class" else None
        return Known(short, nid, node)

    def class_operand(self, node):
        if not is_name(node):
            return self.expr(node)
        known = self.resolve_class(node)
        if self.fixed or known.nid is None:
            return self.named_constant(known.name)
        return known.nid

    def class_value(self, node):
        if not is_name(node):
            return self.expr(node)
        known = self.resolve_class(node)
        return self.b.literal(known.name) if known.nid is None else known.nid

    def resolve_function(self, name):
        text = self.full_name(name).lstrip("\\")
        node = self.functions.get(last_part(text).lower())
        if node is not None and self.definition(node) is not None:
            return label(node["name"]), node
        return text, None

    def block(self, statements):
        for statement in statements or ():
            if self.stopped:
                return
            self.statement(statement)

    def statement(self, node):
        cause = self.memory.forced.get(id(node))
        if cause is not None:
            self.opaque(node, False, cause)
            return
        handler = getattr(self, "do_" + node["nodeType"][5:], None)
        if handler is None:
            self.opaque(node, False)
            return
        try:
            handler(node)
        except (Restart, RecursionError):
            raise
        except Unsupported as reason:
            self.memory.forced[id(node)] = str(reason)
            raise Restart from reason
        except Exception as error:
            self.memory.faults[f"{type(error).__name__}: {error}"] += 1
            self.memory.forced[id(node)] = f"fault {type(error).__name__}"
            raise Restart from error

    def do_Nop(self, node):
        return

    do_Use = do_GroupUse = do_Label = do_Nop

    def do_Goto(self, node):
        if self.frame.targets:
            self.b.jump("Break", level=len(self.frame.targets))

    def do_Expression(self, node):
        inner = node["expr"]
        if inner["nodeType"] in LAZY and inner["nodeType"] != "Expr_BinaryOp_Coalesce":
            nid = self.logical(inner, boolean=True)
        else:
            nid = self.expr(inner)
        if not self.is_literal(nid) or is_node(inner, "Scalar_Int", "Scalar_String"):
            self.emit(nid)

    def is_literal(self, nid):
        return self.b.node(nid).KIND == "Literal"

    def do_Echo(self, node):
        self.emit(self.b.data("Print", self.sequence(node["exprs"])))

    def do_InlineHTML(self, node):
        text = value_of(node["value"])
        if text.strip():
            self.emit(self.b.data("Print", (self.b.literal(text),)))

    def do_Block(self, node):
        self.block(node["stmts"])

    do_Namespace = do_Block

    def do_Declare(self, node):
        if node["stmts"] is not None:
            self.block(node["stmts"])
        elif any(label(d["key"]).lower() == "ticks" for d in node["declares"]):
            self.opaque(node, False)

    def do_HaltCompiler(self, node):
        self.stopped = True

    def do_Const(self, node):
        for item in node["consts"]:
            value = self.expr(item["value"])
            self.emit(self.b.call("define", (self.b.literal(label(item["name"])), value)))

    def do_If(self, node):
        head = self.b.control("If", (self.condition(node["cond"]),))
        with self.b.body(head):
            self.block(node["stmts"])
        self.alternatives(head, node["elseifs"], node["else"])

    def alternatives(self, head, elseifs, otherwise):
        for position, branch in enumerate(elseifs):
            if self.effects(branch["cond"])[0]:
                with self.b.body(self.b.control("Else", (), (head,))):
                    inner = self.b.control("If", (self.condition(branch["cond"]),))
                    with self.b.body(inner):
                        self.block(branch["stmts"])
                    self.alternatives(inner, elseifs[position + 1:], otherwise)
                return
            link = self.b.control("ElseIf", (), (head,))
            with self.b.body(link):
                with self.b.body(link, role="cond"):
                    test = self.condition(branch["cond"])
                self.b.set_operands(link, (test,))
                self.block(branch["stmts"])
        if otherwise is not None:
            with self.b.body(self.b.control("Else", (), (head,))):
                self.block(otherwise["stmts"])

    def condition(self, node):
        if node["nodeType"] in LAZY and node["nodeType"] != "Expr_BinaryOp_Coalesce":
            return self.logical(node, boolean=True)
        return self.expr(node)

    def do_While(self, node):
        head = self.b.control("While")
        self.frame.targets.append("loop")
        with self.b.body(head):
            with self.b.body(head, role="cond"):
                test = self.condition(node["cond"])
            self.b.set_operands(head, (test,))
            self.block(node["stmts"])
        self.frame.targets.pop()

    def do_Do(self, node):
        head = self.b.control("DoWhile")
        self.frame.targets.append("loop")
        with self.b.body(head):
            self.block(node["stmts"])
            with self.b.body(head, role="cond"):
                test = self.condition(node["cond"])
            self.b.set_operands(head, (test,))
        self.frame.targets.pop()

    def do_For(self, node):
        head = self.b.control("For")
        with self.b.body(head):
            with self.b.body(head, role="init"):
                for item in node["init"]:
                    self.emit(self.expr(item))
            self.frame.targets.append("loop")
            if node["cond"]:
                with self.b.body(head, role="cond"):
                    for item in node["cond"][:-1]:
                        self.emit(self.expr(item))
                    test = self.condition(node["cond"][-1])
                self.b.set_operands(head, (test,))
            self.block(node["stmts"])
            if node["loop"]:
                with self.b.body(head, role="step"):
                    for item in node["loop"]:
                        self.emit(self.expr(item))
        self.frame.targets.pop()

    def do_Foreach(self, node):
        by_ref = node["byRef"]
        place = None
        if by_ref and node["expr"]["nodeType"] in CHAIN and not simple_variable(node["expr"]) \
                and "Call" not in node["expr"]["nodeType"]:
            place = self.place(node["expr"])
            held = self.hold(self.load(place))
            iterable = self.read(held)
        else:
            iterable = self.expr(node["expr"])
        head = self.b.control("ForEach", (iterable,), by_ref=by_ref)
        self.frame.targets.append("loop")
        with self.b.body(head):
            pending = []
            for role, target in (("key", node["keyVar"]), ("value", node["valueVar"])):
                if target is None:
                    continue
                if simple_variable(target) and self.plain_name(label(target)):
                    self.b.param(head, label(target), role=role)
                else:
                    name = self.b.temp()
                    self.b.param(head, name, role=role)
                    pending.append((target, name))
            for target, name in pending:
                self.emit(self.assign(target, self.read(name)))
            self.block(node["stmts"])
        self.frame.targets.pop()
        if place is not None:
            self.store(place, self.read(held))

    def plain_name(self, name):
        return name != "this" and name not in SUPERGLOBALS

    def do_Switch(self, node):
        head = self.b.control("Switch", (self.expr(node["cond"]),))
        self.frame.targets.append("switch")
        with self.b.body(head):
            for case in node["cases"]:
                if case["cond"] is None:
                    branch = self.b.control("Default", (), (head,))
                else:
                    branch = self.b.control("Case", (self.expr(case["cond"]),), (head,))
                with self.b.body(branch):
                    self.block(case["stmts"])
        self.frame.targets.pop()

    def do_Break(self, node):
        self.leave("Break", node)

    def do_Continue(self, node):
        self.leave("Continue", node)

    def leave(self, kind, node):
        level = 1 if node["num"] is None else node["num"]["value"]
        targets = self.frame.targets
        if not targets:
            raise Unsupported("jump outside a loop")
        level = max(1, min(level, len(targets)))
        if targets[-level] == "switch":
            kind = "Break"
        self.b.jump(kind, level=level)

    def do_Return(self, node):
        self.b.jump("Return", () if node["expr"] is None else (self.expr(node["expr"]),))

    def do_TryCatch(self, node):
        head = self.b.control("Try")
        with self.b.body(head):
            self.block(node["stmts"])
        for clause in node["catches"]:
            types = [self.resolve_class(t).name for t in clause["types"]]
            caught = self.b.control("Catch", (), (head,), types=types)
            with self.b.body(caught):
                target = clause["var"]
                if target is None or simple_variable(target):
                    self.b.param(caught, None if target is None else label(target),
                                 role="exception")
                else:
                    name = self.b.temp()
                    self.b.param(caught, name, role="exception")
                    self.assign(target, self.read(name))
                self.block(clause["stmts"])
        if node["finally"] is not None:
            with self.b.body(self.b.control("Finally", (), (head,))):
                self.block(node["finally"]["stmts"])

    def do_Unset(self, node):
        places = [self.place(target) for target in node["vars"]]
        for place in places:
            if place.kind == "dim":
                if place.append or None in place.keys:
                    raise Unsupported("Stmt_Unset")
                if place.base.kind in ("prop", "varvar"):
                    held = self.hold(self.load(place.base))
                    self.emit(self.b.data("Unset", (self.read(held), *place.keys)))
                    self.store(place.base, self.read(held))
                elif place.base.kind == "super":
                    raise Unsupported("Stmt_Unset")
                else:
                    self.emit(self.b.data("Unset", (self.load(place.base), *place.keys)))
            elif place.kind == "prop" and place.member == "static":
                self.store(place, self.b.literal(None))
            elif place.kind == "prop" and place.name is not None:
                self.emit(self.b.data("Unset", (place.obj,), name=place.name))
            elif place.kind == "var":
                self.emit(self.b.data("Unset", (self.read(place.name),)))
            else:
                raise Unsupported("Stmt_Unset")

    def do_Global(self, node):
        for var in node["vars"]:
            if not simple_variable(var):
                raise Unsupported("Stmt_Global")
        if len(self.frames) == 1:
            return
        for var in node["vars"]:
            name = label(var)
            outer = self.b.lookup_outer(name) if self.b.lookup(name) is None else None
            if outer is None or not self.rebuildable(outer):
                outer = self.b.data("Index", (self.b.data("Superglobal", name="GLOBALS"),
                                              self.b.literal(name)))
            self.b.bind(name, self.b.data("RefAssign", (outer,)))

    def rebuildable(self, nid):
        allowed = {"Literal", "ArrayLit", "MapLit", "BinaryOp", "UnaryOp", "Convert", "StrInterp",
                   "Index", "Assign", "New"}
        stack, seen = [nid], set()
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            entry = self.b.node(current)
            if entry.KIND not in allowed or entry.structural:
                return False
            stack.extend(self.b.program.operand_nids(entry))
        return True

    def do_Static(self, node):
        if len(self.frames) == 1:
            for var in node["vars"]:
                default = var["default"]
                value = self.b.literal(None) if default is None else self.expr(default)
                self.bind(label(var["var"]), value)

    def do_Function(self, node):
        nid = self.placement(node)
        name = label(node["name"])
        self.b.declare_func(name, nid)
        self.functions[name.lower()] = node
        self.place_statics(node)
        self.routine(nid, node, node["stmts"])

    def placement(self, node):
        if id(node) in self.placed:
            self.created.pop(id(node), None)
        nid = self.definition(node)
        if nid is None:
            raise Unsupported(node["nodeType"])
        self.placed.add(id(node))
        return nid

    def do_Class(self, node):
        problem = self.class_problem(node)
        if problem:
            raise Unsupported(problem)
        nid = self.placement(node)
        name = label(node["name"])
        self.b.declare_class(name, nid)
        self.types[name.lower()] = node
        self.fill_class(node, nid, name)

    def fill_class(self, node, nid, name):
        methods = self.methods(node)
        self.classes.append(Known(name, nid, node))
        for method in methods.values():
            self.place_statics(method)
        self.b.set_operands(nid, [self.constant(d) for d in self.properties(node)[1]])
        with self.b.body(nid):
            for word, method in methods.items():
                maker = word == "__construct"
                flags = method["flags"]
                head = self.b.control(
                    "Method", (), (nid,), name="__constructor" if maker else label(method["name"]),
                    role="constructor" if maker else "method", static=bool(flags & STATIC),
                    abstract=bool(flags & ABSTRACT), generator=self.is_generator(method),
                    visibility=VISIBILITY.get(flags & 6, "public"))
                self.routine(head, method, method["stmts"] or ())
        self.classes.pop()

    def place_statics(self, node):
        if not node.get("statics"):
            return
        props, defaults = [], []
        for name, default in node["statics"].items():
            props.append({"name": name, "member": "static", "visibility": "public",
                          "default": None if default is None else len(defaults)})
            if default is not None:
                defaults.append(self.constant(default))
        nid = self.b.control("Class", defaults, name=f"Statics{node['key']}", props=props)
        self.static_classes[node["key"]] = nid
        with self.b.body(nid):
            pass

    def routine(self, nid, node, statements, lexical=True, uses=(), result=None):
        frame = Frame(id(node))
        self.frames.append(frame)
        with self.b.body(nid, lexical=lexical):
            for param in node["params"]:
                default = param["default"]
                self.b.param(
                    nid, label(param["var"]),
                    None if default is None else self.constant(default),
                    role="rest" if param["variadic"] else "positional", by_ref=param["byRef"],
                    type=self.type_text(param["type"]))
            for use in uses:
                self.b.capture(label(use["var"]), by_ref=use["byRef"])
            if result is not None:
                own = {label(p["var"]) for p in node["params"]}
                for name in sorted(self.effects(result)[1] - own):
                    if self.b.lookup(name) is not None:
                        self.b.capture(name)
            self.declare_missing(frame.key)
            for param in node["params"]:
                if param["flags"]:
                    name = label(param["var"])
                    self.emit(self.b.data("PropSet", (self.self_ref(), self.read(name)), name=name))
            self.block(statements)
            if result is not None:
                value = self.expr(result)
                self.b.jump("Return", (value,))
        self.frames.pop()

    def type_text(self, node):
        if node is None:
            return None
        kind = node["nodeType"]
        if kind == "Identifier":
            return label(node)
        if kind == "NullableType":
            inner = self.type_text(node["type"])
            return None if inner is None else f"?{inner}"
        if kind in ("UnionType", "IntersectionType"):
            parts = [self.type_text(t) for t in node["types"]]
            if None in parts:
                return None
            if kind == "UnionType":
                parts = [f"({p})" if "&" in p else p for p in parts]
            return ("|" if kind == "UnionType" else "&").join(parts)
        known = self.resolve_class(node)
        if known.name.lower() in LOST_INTERFACES or known.name in ("self", "static", "parent"):
            return None
        if known.node is not None and known.nid is None:
            return None
        return known.name

    def expr(self, node):
        kind = node["nodeType"]
        quiet = self.quiet
        if kind not in CHAIN:
            self.quiet = False
        try:
            if kind in UPDATES:
                return self.update(node)
            if kind in LAZY:
                return self.logical(node)
            family, _, member = kind.rpartition("_")
            if family == "Expr_BinaryOp" and member in BINARY:
                return self.binary(node, BINARY[member])
            if family == "Expr_AssignOp":
                return self.assign_op(node, BINARY[member])
            if family == "Expr_Cast":
                return self.cast(node, member)
            if family == "Scalar_MagicConst":
                return self.magic(node, member)
            handler = getattr(self, "on_" + member, None)
            if handler is None:
                return self.opaque(node, True)
            return handler(node)
        finally:
            self.quiet = quiet

    def loud(self, node):
        quiet, self.quiet = self.quiet, False
        nid = self.expr(node)
        self.quiet = quiet
        return nid

    def hushed(self, node):
        quiet, self.quiet = self.quiet, True
        nid = self.expr(node)
        self.quiet = quiet
        return nid

    def on_Int(self, node):
        return self.b.literal(node["value"])

    def on_Float(self, node):
        return self.b.literal(float(value_of(node["value"])))

    def on_String(self, node):
        return self.b.literal(value_of(node["value"]))

    def magic(self, node, member):
        name = f"__{member.upper()}__"
        if name not in MAGIC:
            return self.opaque(node, True)
        return self.b.data("MagicConst", name=name)

    def on_InterpolatedString(self, node):
        return self.interpolate(node["parts"])

    def interpolate(self, parts):
        dynamic = [p for p in parts if p["nodeType"] != "InterpolatedStringPart"]
        values = self.sequence(dynamic, copy=False)
        texts = [value_of(p["value"]) if p["nodeType"] == "InterpolatedStringPart" else None
                 for p in parts]
        if not any(isinstance(t, bytes) for t in texts):
            return self.b.data("StrInterp", values, parts=texts)
        joined = self.b.literal("")
        feed = iter(values)
        for text in texts:
            piece = next(feed) if text is None else self.b.literal(text)
            joined = self.b.data("BinaryOp", (joined, piece), op="concat")
        return joined

    def on_ShellExec(self, node):
        return self.b.call("shell_exec", (self.interpolate(node["parts"]),))

    def on_ConstFetch(self, node):
        name = last_part(self.full_name(node["name"]))
        if name.lower() in WORDS:
            return self.b.literal(WORDS[name.lower()])
        if name in CONSTANTS:
            return self.b.special(CONSTANTS[name])
        if self.fixed and name in self.constants and self.fixed < 20:
            return self.constant(self.constants[name])
        return self.named_constant(name)

    def constant_value(self, node, name, depth=0):
        if not is_node(node, "Stmt_Class", "Stmt_Interface") or depth > 20 \
                or self.trait_members(node) is None:
            return None
        for group in self.members(node, "Stmt_ClassConst"):
            for item in group["consts"]:
                if label(item["name"]) == name:
                    return item["value"]
        above = node["extends"] or []
        above = above if isinstance(above, list) else [above]
        for parent in above + (node.get("implements") or []):
            known = self.types.get(last_part(self.full_name(parent)).lower())
            value = self.constant_value(known, name, depth + 1)
            if value is not None:
                return value
        return None

    def on_ClassConstFetch(self, node):
        target, member = node["class"], node["name"]
        if not is_node(member, "Identifier"):
            return self.opaque(node, True)
        name = label(member)
        if name.lower() == "class":
            if not is_name(target):
                return self.b.call("get_class", (self.expr(target),))
            word = label(target).lower()
            if word == "static" and self.classes:
                return self.b.call("get_called_class")
            known = self.resolve_class(target)
            if word == "self" or (word == "static" and not self.classes):
                return self.b.data("MagicConst", name="__CLASS__")
            return self.b.literal(known.name)
        if self.fixed and self.fixed < 20 and is_name(target):
            known = self.resolve_class(target)
            value = self.constant_value(known.node, name)
            if value is not None:
                return self.constant(value)
        return self.b.data("PropGet", (self.class_operand(target),), name=name, member="const")

    def on_Variable(self, node):
        if not simple_variable(node):
            return self.b.data("VarVar", (self.loud(node["name"]),))
        return self.load(self.place(node))

    def on_Alias(self, node):
        return self.load(self.place(node))

    on_StaticPropertyFetch = on_Alias

    def on_ArrayDimFetch(self, node):
        if node["dim"] is None:
            raise Unsupported("append used as a value")
        base = self.expr(node["var"])
        hoists, names = self.effects(node["dim"])
        base = self.freeze(base, node["var"], hoists, names, copy=False)
        return self.b.data("Index", (base, self.loud(node["dim"])))

    def is_safe(self, node):
        while node["nodeType"] in CHAIN and "var" in node:
            if "Nullsafe" in node["nodeType"]:
                return True
            node = node["var"]
        return False

    def on_PropertyFetch(self, node):
        safe = self.quiet or self.is_safe(node)
        obj = self.expr(node["var"])
        if is_node(node["name"], "Identifier"):
            return self.b.data("PropGet", (obj,), name=label(node["name"]), safe=safe)
        return self.b.data("PropGet", (obj, self.loud(node["name"])), safe=safe)

    on_NullsafePropertyFetch = on_PropertyFetch

    def binary(self, node, op):
        return self.b.data("BinaryOp", self.sequence((node["left"], node["right"]), copy=False),
                           op=op)

    def logical(self, node, boolean=False):
        op = BINARY[node["nodeType"].rpartition("_")[2]]
        left, right = node["left"], node["right"]
        start = self.hushed if op == "coalesce" else self.expr
        if boolean:
            start = self.condition
        if self.fixed or self.is_pure(right):
            return self.b.data("BinaryOp", (start(left), self.expr(right)), op=op)
        rest = self.condition if boolean else self.expr
        nid = self.b.short_circuit(op, start(left), lambda: rest(right))
        if op == "coalesce" or boolean:
            return nid
        return self.b.data("Convert", (nid,), to="bool")

    def on_Ternary(self, node):
        test, then, otherwise = node["cond"], node["if"], node["else"]
        simple = self.fixed or self.is_pure(otherwise)
        if then is None:
            value = self.expr(test)
            if simple:
                return self.b.data("Ternary", (value, value, self.expr(otherwise)))
            return self.b.short_circuit("or", value, lambda: self.expr(otherwise))
        if self.fixed or (simple and self.is_pure(then)):
            return self.b.data("Ternary", (self.condition(test), self.expr(then),
                                           self.expr(otherwise)))
        return self.b.select(self.condition(test), lambda: self.expr(then),
                             lambda: self.expr(otherwise))

    def on_Match(self, node):
        name = self.b.temp()
        subject = self.expr(node["cond"])
        self.b.declare(name, local=True)
        head = self.b.control("Switch", (subject,))
        self.frame.targets.append("switch")
        with self.b.body(head):
            handled = False
            for arm in node["arms"]:
                if arm["conds"] is None:
                    handled = True
                    branch = self.b.control("Default", (), (head,))
                else:
                    for test in arm["conds"][:-1]:
                        with self.b.body(self.b.control("Case", (self.expr(test),), (head,))):
                            pass
                    branch = self.b.control("Case", (self.expr(arm["conds"][-1]),), (head,))
                with self.b.body(branch):
                    self.bind(name, self.expr(arm["body"]))
                    self.b.jump("Break")
            if not handled:
                with self.b.body(self.b.control("Default", (), (head,))):
                    error = self.b.new("UnhandledMatchError", (self.b.literal("Unhandled match case"),))
                    self.b.jump("Throw", (error,))
        self.frame.targets.pop()
        return self.b.lookup(name)

    def on_BooleanNot(self, node):
        return self.b.data("UnaryOp", (self.condition(node["expr"]),), op="not")

    def on_BitwiseNot(self, node):
        return self.b.data("UnaryOp", (self.expr(node["expr"]),), op="bit_not")

    def on_UnaryPlus(self, node):
        return self.b.data("UnaryOp", (self.expr(node["expr"]),), op="pos")

    def on_UnaryMinus(self, node):
        inner = node["expr"]
        if inner["nodeType"] in ("Scalar_Int", "Scalar_Float"):
            return self.b.literal(-value_of(inner["value"]))
        return self.b.data("UnaryOp", (self.expr(inner),), op="neg")

    def cast(self, node, member):
        value = self.expr(node["expr"])
        if member == "Void":
            return value
        if member not in CASTS:
            return self.b.literal(None)
        return self.b.data("Convert", (value,), to=CASTS[member])

    def on_Array(self, node):
        items = [i for i in node["items"] if i is not None]
        if any(i["byRef"] for i in items):
            if self.fixed:
                raise Unsupported("reference in a constant")
            return self.opaque(node, True, "ArrayItem by reference")
        if all(i["key"] is None for i in items):
            values = self.sequence([i["value"] for i in items])
            return self.b.data("ArrayLit", [
                self.b.data("Spread", (v,)) if i["unpack"] else v for i, v in zip(items, values)])
        keys = self.automatic_keys(items)
        if keys is None:
            return self.build_array(items)
        wanted = [part for item, key in zip(items, keys)
                  for part in ((item["key"], item["value"]) if key is None else (item["value"],))]
        feed = iter(self.sequence(wanted))
        entries = []
        for key in keys:
            entries.append(next(feed) if key is None else self.b.literal(key))
            entries.append(next(feed))
        return self.b.data("MapLit", entries)

    def automatic_keys(self, items):
        following = 0
        keys = []
        for position, item in enumerate(items):
            if item["unpack"]:
                return None
            if item["key"] is None:
                if following is None:
                    if not self.fixed:
                        return None
                    following = position
                keys.append(following)
                following += 1
                continue
            keys.append(None)
            key = literal_key(item["key"])
            if key is None:
                following = None
            elif isinstance(key, int) and following is not None:
                following = max(following, key + 1)
        return keys

    def build_array(self, items):
        if self.fixed:
            raise Unsupported("spread in a constant")
        name = self.hold(self.b.data("ArrayLit"))
        for item in items:
            if item["unpack"]:
                spread = self.b.data("Spread", (self.expr(item["value"]),))
                more = self.b.data("ArrayLit", (spread,))
                self.bind(name, self.b.call("array_merge", (self.read(name), more)))
            elif item["key"] is None:
                value = self.expr(item["value"])
                self.emit(self.b.data("IndexStore", (self.read(name), value), append=True))
            else:
                key, value = self.sequence((item["key"], item["value"]))
                self.emit(self.b.data("IndexStore", (self.read(name), value, key)))
        return self.read(name)

    def on_Isset(self, node):
        return self.b.data("Isset", [self.hushed(v) for v in node["vars"]])

    def on_Empty(self, node):
        return self.b.data("Empty", (self.hushed(node["expr"]),))

    def on_ErrorSuppress(self, node):
        return self.b.data("ErrorSuppress", (self.expr(node["expr"]),))

    def on_Print(self, node):
        return self.b.data("Print", (self.expr(node["expr"]),))

    def on_Clone(self, node):
        return self.b.call("__clone", (self.expr(node["expr"]),))

    def on_Eval(self, node):
        return self.b.call("eval", (self.expr(node["expr"]),))

    def on_Exit(self, node):
        return self.b.call("exit", () if node["expr"] is None else (self.expr(node["expr"]),))

    def on_Include(self, node):
        return self.b.call(INCLUDES[node["type"]], (self.expr(node["expr"]),))

    def on_Instanceof(self, node):
        value = self.expr(node["expr"])
        return self.b.call("__instanceof", (value, self.class_operand(node["class"])))

    def on_Throw(self, node):
        self.b.jump("Throw", (self.expr(node["expr"]),))
        return self.b.literal(None)

    def on_Yield(self, node):
        if node["value"] is None:
            return self.b.data("GenYield")
        if node["key"] is None:
            return self.b.data("GenYield", (self.expr(node["value"]),))
        key, value = self.sequence((node["key"], node["value"]))
        return self.b.data("GenYield", (value, key))

    def on_YieldFrom(self, node):
        return self.b.data("GenYield", (self.expr(node["expr"]),), delegate=True)

    def on_Closure(self, node):
        for name, key in (node.get("aliased") or {}).items():
            self.bind(name, self.b.data("PropGet", (self.static_classes[key],), name=name,
                                        member="static"))
        for use in node["uses"]:
            self.read(label(use["var"]))
        self.place_statics(node)
        head = self.b.control("Closure", by_ref=node["byRef"], generator=self.is_generator(node))
        self.routine(head, node, node["stmts"], lexical=False, uses=node["uses"])
        return head

    def on_ArrowFunction(self, node):
        body = node["expr"]
        yields = any(i["nodeType"] in ("Expr_Yield", "Expr_YieldFrom")
                     for i in walk(body, ROUTINES))
        head = self.b.control("Closure", arrow=not yields, by_ref=node["byRef"], generator=yields)
        self.routine(head, node, (), result=body)
        return head

    def arrange(self, args, params):
        if params is None or not any(a.get("name") for a in args) \
                or any(a["unpack"] for a in args) or any(p["variadic"] for p in params):
            return args
        slots = {label(p["var"]): p for p in params}
        order = list(slots)
        chosen = {}
        for position, arg in enumerate(args):
            name = label(arg["name"]) if arg["name"] else \
                order[position] if position < len(order) else None
            if name not in slots or name in chosen:
                return args
            chosen[name] = arg
        last = max(order.index(n) for n in chosen)
        placed = []
        for name in order[:last + 1]:
            arg = chosen.get(name)
            if arg is None:
                if slots[name]["default"] is None:
                    return args
                arg = {"nodeType": "Arg", "value": slots[name]["default"], "unpack": False}
            placed.append({**arg, "name": None})
        return placed

    def arguments(self, args, params=None, callee=None, before=None):
        if any(a["nodeType"] != "Arg" for a in args):
            raise Unsupported("partial application")
        args = self.arrange(args, params)
        sources = ([] if before is None else [before]) + [a["value"] for a in args]
        values = self.sequence(sources)
        head = values[:len(values) - len(args)]
        values = values[len(head):]
        if callee in CALLBACK_TAKERS:
            for position, arg in enumerate(args):
                if is_node(arg["value"], "Scalar_String"):
                    known = self.functions.get(text_of(arg["value"]["value"]).lower())
                    nid = None if known is None else self.definition(known)
                    if nid is not None:
                        values[position] = nid
        values = [self.b.data("Spread", (v,)) if a["unpack"] else v
                  for a, v in zip(args, values)]
        names = [label(a["name"]) if a.get("name") else None for a in args]
        return head + values, names if any(names) else []

    def is_partial(self, node):
        return any(a["nodeType"] == "VariadicPlaceholder" for a in node["args"])

    def partial(self, target):
        return self.b.static_call("Closure", "fromCallable", (target,))

    def on_FuncCall(self, node):
        name = node["name"]
        if not is_name(name):
            if self.is_partial(node):
                return self.partial(self.expr(name))
            values, names = self.arguments(node["args"], before=name)
            return self.b.data("Call", values, dynamic=True, arg_names=names)
        text, known = self.resolve_function(name)
        if self.is_partial(node):
            return self.partial(self.b.literal(text) if known is None else self.definition(known))
        if text.lower() == "compact" and node["args"] and all(
                is_node(a["value"], "Scalar_String") and not a["unpack"] for a in node["args"]):
            entries = []
            for arg in node["args"]:
                word = text_of(arg["value"]["value"])
                value = self.self_ref() if word == "this" else self.read(word)
                entries += [self.b.literal(word), value]
            return self.b.data("MapLit", entries)
        params = known["params"] if known else None
        args, returned = self.lend(self.arrange(node["args"], params), params, text.lower())
        values, names = self.arguments(args, None, text.lower())
        nid = self.b.call(text, values, arg_names=names)
        if returned:
            self.emit(nid)
        for place, held in returned:
            self.store(place, self.read(held))
        return nid

    def lend(self, args, params, name):
        borrowed = {i for i, p in enumerate(params or ()) if p["byRef"]}
        if params is None:
            borrowed = set(REFERENCE_TAKERS.get(name, ()))
        lent, returned = [], []
        for position, arg in enumerate(args):
            target = arg["value"]
            if position in borrowed and not arg["unpack"] and not arg.get("name") \
                    and target["nodeType"] in PLACES:
                place = self.place(target)
                empty = place.kind == "dim" and place.append
                held = self.hold(self.b.literal(None) if empty else self.load(place))
                returned.append((place, held))
                arg = {**arg, "value": {"nodeType": "Expr_Variable", "name": held}}
            lent.append(arg)
        return lent, returned

    def method_params(self, name):
        found = [m for t in self.types.values() if t["nodeType"] == "Stmt_Class"
                 and not self.class_problem(t) for m in (self.methods(t).get(name.lower()),) if m]
        return found[0]["params"] if len(found) == 1 else None

    def on_MethodCall(self, node):
        name = node["name"]
        named = is_node(name, "Identifier")
        if self.is_partial(node):
            obj = self.expr(node["var"])
            method = self.b.literal(label(name)) if named else self.loud(name)
            return self.partial(self.b.data("ArrayLit", (obj, method)))
        if not named:
            obj, method = self.sequence((node["var"], name))
            values, names = self.arguments(node["args"])
            return self.b.data("Call", (self.b.data("ArrayLit", (obj, method)), *values),
                               dynamic=True, arg_names=names)
        values, names = self.arguments(node["args"], self.method_params(label(name)),
                                       before=node["var"])
        return self.b.data("MethodCall", values, name=label(name),
                           safe=self.quiet or self.is_safe(node), arg_names=names)

    on_NullsafeMethodCall = on_MethodCall

    def on_StaticCall(self, node):
        target, name = node["class"], node["name"]
        named = is_node(name, "Identifier")
        if not is_name(target) or not named or self.is_partial(node):
            if is_name(target) and label(target).lower() == "parent":
                raise Unsupported("dynamic parent call")
            method = self.b.literal(label(name)) if named else self.expr(name)
            pair = self.b.data("ArrayLit", (self.class_value(target), method))
            if self.is_partial(node):
                return self.partial(pair)
            values, names = self.arguments(node["args"])
            return self.b.data("Call", (pair, *values), dynamic=True, arg_names=names)
        method = label(name)
        if label(target).lower() == "parent":
            maker = method.lower() == "__construct"
            above = self.resolve_class(target).node
            found = self.methods(above).get(method.lower()) if is_node(above, "Stmt_Class") \
                and not self.class_problem(above) else None
            values, names = self.arguments(node["args"], found["params"] if found else None)
            return self.b.data("StaticCall", values, cls="__super",
                               name="__constructor" if maker else method, arg_names=names)
        known = self.resolve_class(target)
        params = None
        if is_node(known.node, "Stmt_Class") and known.nid is not None:
            found = self.methods(known.node).get(method.lower())
            params = found["params"] if found else None
        values, names = self.arguments(node["args"], params)
        links = () if known.nid is None else (known.nid,)
        return self.b.data("StaticCall", values, links, cls=known.name, name=method,
                           arg_names=names)

    def on_New(self, node):
        target = node["class"]
        if is_node(target, "Stmt_Class"):
            if self.class_problem(target):
                return self.opaque(node, True, self.class_problem(target))
            self.anonymous += 1
            name = f"Anonymous{self.anonymous}"
            nid = self.class_control(target, name)
            known = Known(name, nid, target)
            self.fill_class(target, nid, name)
        elif is_name(target):
            known = self.resolve_class(target)
        else:
            values, names = self.arguments(node["args"], before=target)
            return self.b.data("New", values, dynamic=True, arg_names=names)
        params = None
        if known.nid is not None:
            maker = self.methods(known.node).get("__construct")
            params = maker["params"] if maker else None
        values, names = self.arguments(node["args"], params)
        links = () if known.nid is None else (known.nid,)
        return self.b.data("New", values, links, cls=known.name, arg_names=names)

    def place(self, node, later=(False, frozenset())):
        kind = node["nodeType"]
        if kind == "Expr_Variable":
            if not simple_variable(node):
                key = self.freeze(self.loud(node["name"]), node["name"], *later)
                return Place("varvar", key=key)
            name = label(node)
            if name == "this":
                return Place("value", obj=self.self_ref())
            if name in SUPERGLOBALS:
                return Place("super", name=name)
            if name in ("argv", "argc") and self.b.lookup(name) is None and len(self.frames) == 1:
                server = self.b.data("Superglobal", name="_SERVER")
                return Place("value", obj=self.b.data("Index", (server, self.b.literal(name))))
            return Place("var", name=name)
        if kind == "Static_Alias":
            return Place("prop", name=label(node), obj=self.static_classes[node["key"]],
                         member="static")
        if kind == "Expr_ArrayDimFetch":
            dims = []
            while node["nodeType"] == "Expr_ArrayDimFetch":
                dims.append(node["dim"])
                node = node["var"]
            dims.reverse()
            base = self.place(node, later)
            wanted = [d for d in dims if d is not None]
            quiet, self.quiet = self.quiet, False
            feed = iter([self.freeze(nid, dim, *later)
                         for nid, dim in zip(self.sequence(wanted), wanted)])
            self.quiet = quiet
            keys = [None if d is None else next(feed) for d in dims]
            append = keys[-1] is None
            return Place("dim", base=base, keys=tuple(keys[:-1] if append else keys),
                         append=append)
        if kind in ("Expr_PropertyFetch", "Expr_StaticPropertyFetch"):
            static = kind == "Expr_StaticPropertyFetch"
            if static:
                obj = self.class_operand(node["class"])
            else:
                obj = self.freeze(self.expr(node["var"]), node["var"], *later)
            member = "static" if static else "instance"
            if is_node(node["name"], "Identifier", "VarLikeIdentifier"):
                return Place("prop", name=label(node["name"]), obj=obj, member=member)
            key = self.freeze(self.loud(node["name"]), node["name"], *later)
            return Place("prop", obj=obj, key=key, member=member)
        if kind in ("Expr_List", "Expr_Array", "Expr_NullsafePropertyFetch"):
            raise Unsupported(f"{kind} as a target")
        return Place("value", obj=self.expr(node))

    def load(self, place):
        if place.kind == "var":
            return self.read(place.name)
        if place.kind == "super":
            return self.b.data("Superglobal", name=place.name)
        if place.kind == "varvar":
            return self.b.data("VarVar", (place.key,))
        if place.kind == "value":
            return place.obj
        if place.kind == "prop":
            operands = (place.obj,) if place.key is None else (place.obj, place.key)
            return self.b.data("PropGet", operands, name=place.name, member=place.member,
                               safe=self.quiet)
        if place.append or None in place.keys:
            raise Unsupported("append used as a value")
        value = self.load(place.base)
        for key in place.keys:
            value = self.b.data("Index", (value, key))
        return value

    def store(self, place, value, op=None):
        if place.kind == "var":
            if op is None:
                return self.bind(place.name, value)
            return self.b.bind(place.name, self.b.data("Assign", (value, self.read(place.name)),
                                                       op=op))
        if place.kind == "varvar":
            if op is not None:
                value = self.b.data("BinaryOp", (self.load(place), value), op=op)
            return self.emit(self.b.data("VarVar", (place.key, value)))
        if place.kind == "prop":
            operands = (place.obj, value) if place.key is None else (place.obj, value, place.key)
            return self.emit(self.b.data("PropSet", operands, name=place.name,
                                         member=place.member, op=op))
        if place.kind != "dim":
            raise Unsupported("assignment to a value")
        if place.base.kind in ("prop", "varvar"):
            held = self.hold(self.load(place.base))
            nid = self.store_index(self.read(held), place, value, op)
            self.store(place.base, self.read(held))
            return nid
        return self.store_index(self.load(place.base), place, value, op)

    def store_index(self, base, place, value, op):
        keys, append = list(place.keys), place.append
        if None in keys:
            if op is not None:
                raise Unsupported("compound assignment through an append")
            cut = keys.index(None)
            if append:
                value = self.b.data("ArrayLit", (value,))
            for key in reversed(keys[cut + 1:]):
                value = self.b.data("ArrayLit", (value,)) if key is None \
                    else self.b.data("MapLit", (key, value))
            keys, append = keys[:cut], True
        return self.emit(self.b.data("IndexStore", (base, value, *keys), append=append, op=op))

    def on_Assign(self, node):
        target, source = node["var"], node["expr"]
        if target["nodeType"] in ("Expr_List", "Expr_Array"):
            return self.destructure(target, self.expr(source))
        place = self.place(target, self.effects(source))
        return self.store(place, self.expr(source))

    def assign(self, target, value):
        if target["nodeType"] in ("Expr_List", "Expr_Array"):
            return self.destructure(target, value)
        return self.store(self.place(target), value)

    def assign_op(self, node, op):
        target, source = node["var"], node["expr"]
        place = self.place(target, self.effects(source))
        if op == "coalesce" and not self.is_pure(source):
            quiet, self.quiet = self.quiet, True
            present = self.b.data("Isset", (self.load(place),))
            self.quiet = quiet
            missing = self.b.data("UnaryOp", (present,), op="not")
            with self.b.body(self.b.control("If", (missing,))):
                self.store(place, self.expr(source))
            return self.load(place)
        if op == "coalesce" and place.kind == "dim" and place.append:
            raise Unsupported("append used as a value")
        return self.store(place, self.expr(source), op)

    def on_AssignRef(self, node):
        target, source = node["var"], node["expr"]
        if not simple_variable(target) or not self.plain_name(label(target)):
            return self.opaque(node, True)
        return self.b.bind(label(target), self.b.data("RefAssign", (self.expr(source),)))

    def update(self, node):
        op = UPDATES[node["nodeType"]]
        place = self.place(node["var"])
        if place.kind == "var":
            return self.b.data("UpdateOp", (self.read(place.name),), op=op)
        held = self.hold(self.load(place))
        nid = self.emit(self.b.data("UpdateOp", (self.read(held),), op=op))
        self.store(place, self.read(held))
        return nid

    def destructure(self, target, source):
        items = [(position, item) for position, item in enumerate(target["items"])
                 if item is not None]
        keys = [position if item["key"] is None else literal_key(item["key"])
                for position, item in items]
        if any(item["byRef"] for _, item in items):
            raise Unsupported("destructuring by reference")
        written = set(written_names(target))
        own = self.b.node(source)
        if any(self.b.lookup(n) is not None and self.b.node(self.b.lookup(n)).var == own.var
               for n in written):
            source = self.read(self.hold(source))
        if None in keys:
            source = self.read(self.hold(source))
            for position, item in items:
                key = self.b.literal(position) if item["key"] is None else self.expr(item["key"])
                self.assign(item["value"], self.b.data("Index", (source, key)))
            return source
        if own.CATEGORY == "data":
            self.emit(source)
        operands, pending = [source], []
        for _, item in items:
            inner = item["value"]
            if simple_variable(inner) and self.plain_name(label(inner)):
                name = label(inner)
                if self.b.lookup(name) is None:
                    self.b.declare(name)
            else:
                name = self.b.temp()
                self.b.declare(name, local=True)
                pending.append((inner, name))
            operands.append(self.b.lookup(name))
        if items:
            self.emit(self.b.data("Destructure", operands, keys=keys))
        for inner, name in pending:
            self.assign(inner, self.b.lookup(name))
        return source


def lower(statements, source):
    normalize(statements)
    memory = Memory()
    for _ in range(MAX_PASSES):
        try:
            return Lowering(statements, source, memory).run(), memory
        except Restart:
            continue
    raise TranslationError("too many statements failed to translate")


def translate_with_report(path):
    try:
        with open(path, "rb") as handle:
            source = handle.read()
    except OSError as error:
        raise TranslationError(f"cannot read the file: {error.strerror}") from error
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(limit, RECURSION))
    try:
        return lower(parse(path), source)
    except RecursionError as error:
        raise TranslationError("the program is nested too deeply") from error
    finally:
        sys.setrecursionlimit(limit)


def translate(path):
    return translate_with_report(path)[0]


def debug_text(program):
    from lifting.base import lift
    from testing.tests.debug_emitter import DebugEmitter
    return lift(program, "php", DebugEmitter("php"))


def file_section(path):
    with open(path, "rb") as handle:
        data = handle.read()
    match = re.search(rb"^--FILE(?:EOF)?--\r?\n(.*?)(?=^--[A-Z_]+--\r?$|\Z)", data,
                      re.DOTALL | re.MULTILINE)
    return match.group(1) if match else None


def candidates(directory):
    found = []
    for folder, _, names in os.walk(directory):
        found.extend(os.path.join(folder, n) for n in names if n.endswith((".php", ".phpt")))
    return sorted(found)


def measure(directory, sample, seed):
    paths = candidates(directory)
    if len(paths) > sample:
        paths = random.Random(seed).sample(paths, sample)
    rejected, crashes, faults, causes, lifts = (Counter() for _ in range(5))
    where = {}
    translated = total = opaque = 0
    with tempfile.TemporaryDirectory() as scratch:
        for path in paths:
            source = path
            if path.endswith(".phpt"):
                source = os.path.join(scratch, "seed.php")
                with open(source, "wb") as handle:
                    handle.write(file_section(path) or b"")
            try:
                program, memory = translate_with_report(source)
            except TranslationError as error:
                message = re.sub(r" on line \d+.*|\d+", "", str(error)).strip()
                rejected[message] += 1
                where.setdefault(message, path)
                continue
            except Exception as error:
                message = f"{type(error).__name__}: {error}"
                crashes[message] += 1
                where.setdefault(message, path)
                continue
            translated += 1
            total += len(program.nodes)
            opaque += sum(1 for n in program.nodes.values() if n.KIND == "Opaque")
            causes.update(memory.opaques)
            faults.update(memory.faults)
            for message in memory.faults:
                where.setdefault(message, path)
            try:
                debug_text(program)
            except Exception as error:
                message = f"{type(error).__name__}: {error}"
                lifts[message] += 1
                where.setdefault(message, path)
    tried = len(paths)
    print(f"files tried            {tried}")
    print(f"translated and valid   {translated} ({100 * translated / max(tried, 1):.1f}%)")
    print(f"TranslationError       {sum(rejected.values())}")
    print(f"uncaught exceptions    {sum(crashes.values())}")
    print(f"contained faults       {sum(faults.values())}")
    print(f"debug lift failures    {sum(lifts.values())}")
    print(f"mean nodes per program {total / max(translated, 1):.1f}")
    print(f"Opaque nodes           {opaque} of {total} ({100 * opaque / max(total, 1):.2f}%)")
    for title, table in (("TranslationError by message", rejected),
                         ("uncaught exceptions by type", crashes),
                         ("contained faults by type", faults),
                         ("debug lift failures by type", lifts),
                         ("top causes of Opaque", causes)):
        if table:
            print(f"{title}:")
            for message, count in table.most_common(15):
                example = f"  [{where[message]}]" if message in where else ""
                print(f"  {count:5d}  {message[:160]}{example}")
    return 0 if not crashes else 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="translation.php")
    parser.add_argument("file", nargs="?")
    parser.add_argument("--lift-debug", action="store_true")
    parser.add_argument("--measure", metavar="DIR")
    parser.add_argument("--sample", type=int, default=300)
    parser.add_argument("--seed", type=int, default=1)
    options = parser.parse_args(argv)
    if options.measure:
        return measure(options.measure, options.sample, options.seed)
    if options.file is None:
        parser.error("a file or --measure is required")
    try:
        program = translate(options.file)
    except TranslationError as error:
        print(f"TranslationError: {error}", file=sys.stderr)
        return 1
    print(debug_text(program) if options.lift_debug else program.dumps())
    return 0


if __name__ == "__main__":
    sys.exit(main())

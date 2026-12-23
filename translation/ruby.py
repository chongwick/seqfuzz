import argparse
import json
import os
import random
import re
import subprocess
import sys
from collections import Counter, namedtuple

from translation.builder import Builder
from translation.errors import TranslationError

PARSER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "parsers", "ruby", "parse.rb")
PARSE_TIMEOUT = 30
MAX_RESTARTS = 400
RECURSION = 20000

BINARY = {
    "+": "add", "-": "sub", "*": "mul", "/": "div", "%": "mod", "**": "pow",
    "==": "eq", "!=": "ne", "<": "lt", "<=": "le", ">": "gt", ">=": "ge", "<=>": "cmp",
    "<<": "shl", ">>": "shr", "&": "bit_and", "|": "bit_or", "^": "bit_xor",
}
UNARY = {"!": "not", "~": "bit_not", "-@": "neg", "+@": "pos"}
VARIABLES = ("LocalVariable", "InstanceVariable", "ClassVariable", "GlobalVariable", "Constant")
VARIABLE_NODE = re.compile(
    rf"({'|'.join(VARIABLES)})(Read|Write|OperatorWrite|OrWrite|AndWrite|Target)Node$")
REGEX_FLAGS = (("ignore_case", "i"), ("extended", "x"), ("multi_line", "m"), ("ascii_8bit", "n"),
               ("euc_jp", "e"), ("windows_31j", "s"), ("utf_8", "u"))
REGEX_OPTIONS = {"ignore_case": 1, "extended": 2, "multi_line": 4}
PURE_READS = {
    "LocalVariableReadNode", "InstanceVariableReadNode", "GlobalVariableReadNode",
    "ConstantReadNode", "ItLocalVariableReadNode", "SelfNode", "NilNode", "TrueNode", "FalseNode",
    "IntegerNode", "FloatNode", "StringNode", "SymbolNode", "RegularExpressionNode",
    "SourceLineNode", "SourceFileNode",
}
CONSTANT_LEAVES = {"NilNode", "TrueNode", "FalseNode", "IntegerNode", "FloatNode", "StringNode",
                   "SymbolNode", "RegularExpressionNode"}
SCOPES = {"DefNode", "ClassNode", "ModuleNode", "SingletonClassNode"}
STATEMENT_ONLY = SCOPES | {"AliasMethodNode", "AliasGlobalVariableNode", "UndefNode",
                           "PreExecutionNode", "PostExecutionNode"}
JUMPS = {"ReturnNode", "BreakNode", "NextNode", "RedoNode", "RetryNode"}
OPAQUE_TYPES = {
    "CaseMatchNode", "MatchPredicateNode", "MatchRequiredNode", "FlipFlopNode", "XStringNode",
    "InterpolatedXStringNode", "MatchLastLineNode", "InterpolatedMatchLastLineNode",
    "ModuleNode", "SingletonClassNode", "AliasMethodNode", "AliasGlobalVariableNode", "UndefNode",
    "PreExecutionNode", "PostExecutionNode",
}
EMITTING = OPAQUE_TYPES | JUMPS | SCOPES | {
    "IfNode", "UnlessNode", "CaseNode", "WhileNode", "UntilNode", "ForNode", "BeginNode",
    "RescueModifierNode", "MultiWriteNode", "BlockNode", "MatchWriteNode", "ConstantPathWriteNode",
}
OPAQUE_CALLS = {"require", "require_relative", "load", "autoload"}
PRINTS = {"puts": True, "print": False, "p": True, "pp": True}
EMITTING_CALLS = OPAQUE_CALLS | set(PRINTS) | {"raise", "fail", "loop", "assert_raise",
                                               "assert_raises"}
VOID_BLOCKS = {"each", "each_with_index", "times", "upto", "downto", "step", "each_pair",
               "each_key", "each_value", "each_char", "each_byte", "each_line", "each_index",
               "reverse_each", "each_slice", "each_cons", "each_entry"}
DEFINING_CALLS = {"new", "class_eval", "module_eval", "instance_eval", "class_exec",
                  "module_exec", "instance_exec", "define", "tap"}
KERNEL = {
    "format", "sprintf", "rand", "srand", "sleep", "eval", "binding", "gets", "Integer", "Float",
    "String", "Array", "Hash", "Rational", "Complex", "catch", "throw", "warn", "exit", "abort",
    "at_exit", "caller", "printf", "putc", "system", "block_given?", "__method__", "__dir__",
    "open", "select", "test", "trap", "fork", "exec", "proc", "lambda", "local_variables",
    "set_trace_func", "readline", "readlines",
}
SCRIPT_ERRORS = {"Exception", "ScriptError", "SyntaxError", "LoadError", "NotImplementedError",
                 "NoMemoryError", "SecurityError", "SystemExit", "Interrupt", "SignalException",
                 "SystemStackError"}
EXPECTATIONS = {"should": False, "should_not": True}
RAISERS = {"raise", "raise_error", "raise_consistent_error"}
MATCHERS = {
    "be_nil": "nil?", "be_empty": "empty?", "be_nan": "nan?", "be_true": "true", "be_false": "false",
    "be_kind_of": "is_a?", "be_an_instance_of": "is_a?", "instance_of?": "is_a?",
    "kind_of?": "is_a?", "equal": "equal?", "eql": "eql?", "include": "include?", "match": "=~",
    "respond_to": "respond_to?", "start_with": "start_with?", "end_with": "end_with?",
    "be_close": "close", "be_infinity": "infinite?", "be_ancestor_of": None,
}
SHARED_BODIES = {
    "describe", "context", "it", "specify", "before", "ruby_version_is", "ruby_bug", "platform_is",
    "platform_is_not", "guard", "guard_not", "not_supported_on", "suppress_warning",
    "suppress_keyword_warning", "with_feature", "conflicts_with", "quarantine!", "big_endian",
    "little_endian", "as_user", "as_superuser", "kernel_version_is",
}
SPEC_NUMBERS = {
    "nan_value": float("nan"), "infinity_value": float("inf"), "bignum_value": 1 << 64,
    "fixnum_max": (1 << 62) - 1, "fixnum_min": -(1 << 62), "max_long": (1 << 63) - 1,
    "min_long": -(1 << 63), "max_int": (1 << 31) - 1, "min_int": -(1 << 31),
    "max_uint": (1 << 32) - 1,
}
GUARDED_ASSERTIONS = {
    "assert_raise", "assert_raises", "assert_nothing_raised", "assert_raise_with_message",
    "assert_raise_kind_of", "assert_throw", "assert_warning", "assert_warn", "assert_no_warning",
    "assert_deprecated_warning", "assert_deprecated_warn", "assert_block", "assert_in_out_err",
    "pend", "omit", "skip", "assert_no_memory_leak", "refute_raises", "assert_nothing_thrown",
}
SYNTAX_ASSERTIONS = {"assert_syntax_error", "assert_valid_syntax"}
DROPPED_ASSERTIONS = {"flunk", "pend", "omit", "skip", "pass"}
COMPARED_ASSERTIONS = {
    "same": ("equal?", 1, 0), "equal": ("==", 1, 0), "kind_of": ("is_a?", 1, 0),
    "instance_of": ("is_a?", 1, 0), "include": ("include?", 0, 1), "includes": ("include?", 0, 1),
    "match": ("match?", 1, 0), "respond_to": ("respond_to?", 0, 1),
    "not_equal": ("==", 1, 0), "in_epsilon": ("close", 1, 0), "in_delta": ("close", 1, 0),
}
PLAIN_ASSERTIONS = {"empty": "empty?", "nil": "nil?", "true": "true", "false": "false"}
ASSERTION = re.compile(r"(assert|refute)_(not_|no_)?(\w+)$")
WORD = re.compile(r"[A-Za-z_]\w*")
VISIBILITIES = ("public", "protected", "private")
ATTRIBUTE_MACROS = ("attr_accessor", "attr_reader", "attr_writer", "attr")
PURE_KINDS = {"Literal", "Symbol", "VarRef", "RegexLit", "Func", "Class", "Closure"}
STREAM_GLOBAL = re.compile(r"\$([^A-Za-z_]|\d|-.|stdout|stderr|stdin|VERBOSE|DEBUG|PROGRAM_NAME"
                           r"|LOAD_PATH|LOADED_FEATURES|FILENAME)")

Result = namedtuple("Result", "program causes internal restarts")


class Unsupported(Exception):
    def __init__(self, node, reason):
        super().__init__(reason)
        self.node = node


class Restart(Exception):
    pass


class Frame:
    def __init__(self, kind, parent=None, cls=None, static=False):
        self.kind = kind
        self.parent = parent
        self.cls = cls
        self.static = static
        self.targets = []
        self.caught = []
        self.params = []
        self.name = None

    def method(self):
        frame = self
        while frame is not None and frame.kind in ("block", "closure"):
            frame = frame.parent
        return frame

    def exception(self):
        frame = self
        while frame is not None:
            if frame.caught:
                return frame.caught[-1]
            frame = frame.parent if frame.kind in ("block", "closure") else None
        return None


class ClassInfo:
    def __init__(self, name, ir_name, outer):
        self.name = name
        self.ir_name = ir_name
        self.outer = outer
        self.nid = None
        self.parent = None
        self.methods = []
        self.instance_names = set()
        self.static_names = set()
        self.attributes = set()
        self.static_attributes = set()
        self.constants = set()
        self.props = []
        self.defaults = []
        self.nested = {}
        self.nested_nodes = []
        self.after = []

    def lineage(self):
        seen = []
        info = self
        while info is not None and info not in seen:
            seen.append(info)
            info = info.parent
        return seen


def children(node):
    for value in node.values():
        if isinstance(value, dict):
            if "type" in value:
                yield value
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict) and "type" in item:
                    yield item


def walk(node, stop=()):
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        if current is not node and current["type"] in stop:
            continue
        stack.extend(children(current))


def body_list(node):
    if node is None:
        return []
    if node["type"] == "StatementsNode":
        return node["body"]
    return [node]


def argument_list(node):
    return [] if node is None else node["arguments"]


def is_bare_call(node, *names):
    return node["type"] == "CallNode" and node["receiver"] is None and node["name"] in names


def is_constant(node):
    kind = node["type"]
    if kind in CONSTANT_LEAVES:
        return kind not in ("StringNode", "RegularExpressionNode") \
            or isinstance(node["unescaped"], str)
    if kind == "ArrayNode":
        return all(is_constant(e) for e in node["elements"])
    if kind == "HashNode":
        return all(e["type"] == "AssocNode" and is_constant(e["key"]) and is_constant(e["value"])
                   for e in node["elements"])
    if kind == "RangeNode":
        return all(node[s] is None or is_constant(node[s]) for s in ("left", "right"))
    if kind == "ParenthesesNode":
        items = body_list(node["body"])
        return len(items) == 1 and is_constant(items[0])
    if kind == "CallNode" and node["receiver"] is not None and node["block"] is None:
        args = argument_list(node["arguments"])
        wanted = 1 if node["name"] in BINARY else 0 if node["name"] in UNARY else None
        return len(args) == wanted and is_constant(node["receiver"]) \
            and all(is_constant(a) for a in args)
    return False


def is_pure(node):
    kind = node["type"]
    if kind in PURE_READS or is_constant(node):
        return True
    if kind in ("AndNode", "OrNode"):
        return is_pure(node["left"]) and is_pure(node["right"])
    if kind == "ParenthesesNode":
        items = body_list(node["body"])
        return len(items) == 1 and is_pure(items[0])
    if kind == "ArrayNode":
        return all(is_pure(e) for e in node["elements"])
    if kind == "CallNode" and node["receiver"] is not None and node["block"] is None \
            and "safe_navigation" not in node["flags"]:
        args = argument_list(node["arguments"])
        return ((node["name"] == "!" and not args)
                or (node["name"] in ("==", "!=") and len(args) == 1)) \
            and is_pure(node["receiver"]) and all(is_pure(a) for a in args)
    return False


def written_locals(node, stop=SCOPES):
    names = set()
    for item in walk(node, stop):
        found = VARIABLE_NODE.match(item["type"])
        if found and found[1] == "LocalVariable" and found[2] != "Read":
            names.add(item["name"])
    return names


class Translator:
    def __init__(self, tree, source):
        self.tree = tree
        self.source = source
        self.forced = set()
        self.internal = Counter()
        self.method_names = set()
        self.attribute_names = set()
        self.isolated_globals = set()
        self.emit_cache = {}
        self.crafted = {}
        self.survey()

    def survey(self):
        stack = [(self.tree, False)]
        while stack:
            node, inside = stack.pop()
            kind = node["type"]
            if kind in SCOPES:
                for child in children(node):
                    for entry in body_list(child):
                        if entry["type"] == "DefNode" and kind != "DefNode":
                            self.method_names.add(entry["name"])
                inside = True
            if kind.startswith("GlobalVariable") and inside:
                self.isolated_globals.add(node["name"])
            if kind == "CallNode" and node["receiver"] is None and node["name"] in ATTRIBUTE_MACROS:
                for arg in argument_list(node["arguments"]):
                    if arg["type"] in ("SymbolNode", "StringNode"):
                        self.attribute_names.add(arg["unescaped"])
            stack.extend((child, inside) for child in children(node))

    def run(self):
        restarts = 0
        while True:
            self.reset()
            try:
                self.program()
                return Result(self.b.finish(), self.causes, self.internal, restarts)
            except Restart:
                restarts += 1
                self.emit_cache.clear()
                if restarts > MAX_RESTARTS:
                    raise TranslationError("too many untranslatable statements") from None
            except Unsupported as error:
                raise TranslationError(f"cannot translate the program: {error}") from error

    def reset(self):
        self.b = Builder("ruby")
        self.causes = Counter()
        self.emitted = set()
        self.bound = set()
        self.classes = {}
        self.prepared = {}
        self.functions = {}
        self.merged = {}
        self.absorbed = set()
        self.signatures = {}
        self.frame = Frame("main")

    def program(self):
        items = self.tree["statements"]["body"]
        if not items:
            raise TranslationError("empty program")
        self.predeclare(items)
        self.statements(items, None)
        kinds = {n.KIND for n in self.b.program.nodes.values()}
        if not kinds:
            raise TranslationError("empty program")
        if kinds == {"Opaque"}:
            raise TranslationError("every statement is opaque")

    def predeclare(self, items):
        first = {}
        for item in items:
            if id(item) in self.forced:
                continue
            if item["type"] == "DefNode" and item["receiver"] is None \
                    and self.b.lookup_func(item["name"]) is None:
                self.declare_function(item)
            elif item["type"] == "ClassNode" and item["constant_path"]["type"] == "ConstantReadNode":
                self.group_class(item, first)
        for item in first.values():
            self.guard(item, lambda item=item: self.prepare_class(item, None))

    def group_class(self, item, first):
        name = item["name"]
        if name not in first:
            first[name] = item
            return
        parts = [first[name]] + self.merged.get(id(first[name]), [])
        seen = {n for p in parts for n in self.defined_methods(p)}
        if item["superclass"] is not None or seen & self.defined_methods(item):
            self.forced.add(id(item))
            return
        self.merged.setdefault(id(first[name]), []).append(item)
        self.absorbed.add(id(item))

    def defined_methods(self, node):
        return {(n["name"], n["receiver"] is None) for n in walk(node, {"DefNode"})
                if n["type"] == "DefNode"}

    def declare_function(self, node):
        nid = self.b.control("Func", name=node["name"])
        self.functions[id(node)] = nid
        self.b.declare_func(node["name"], nid)
        self.signatures[node["name"]] = node["parameters"]
        return nid

    def guard(self, node, action):
        try:
            return action()
        except Restart:
            raise
        except RecursionError:
            raise TranslationError("program is nested too deeply") from None
        except Unsupported as error:
            target = error.node
            if target is None or target["type"] in STATEMENT_ONLY or id(target) in self.forced \
                    or self.has_jump(target):
                target = node
            if id(target) in self.forced:
                raise Unsupported(None, str(error)) from error
            self.forced.add(id(target))
            raise Restart from None
        except Exception as error:
            self.internal[f"{type(error).__name__}: {str(error)[:80]}"] += 1
            if id(node) in self.forced:
                raise Unsupported(None, "internal error") from error
            self.forced.add(id(node))
            raise Restart from None

    def has_jump(self, node):
        return any(n["type"] in JUMPS for n in walk(node, {"DefNode", "LambdaNode", "BlockNode"})
                   if n is node or n["type"] not in ("DefNode", "LambdaNode", "BlockNode"))

    def emits(self, node):
        known = self.emit_cache.get(id(node))
        if known is not None:
            return known
        kind = node["type"]
        found = VARIABLE_NODE.match(kind)
        if kind == "CallNode" and (node["name"] in EXPECTATIONS
                                   or node["name"] in ("should_receive", "should_not_receive")
                                   or node["receiver"] is None
                                   and node["name"].startswith(("assert", "refute"))):
            self.emit_cache[id(node)] = True
            return True
        result = id(node) in self.forced or kind in EMITTING \
            or bool(found and found[2] != "Read") \
            or kind.endswith(("OperatorWriteNode", "OrWriteNode", "AndWriteNode")) \
            or (kind in ("AndNode", "OrNode") and not is_pure(node))
        if kind in ("ParenthesesNode", "EmbeddedStatementsNode"):
            result = result or len(body_list(node.get("body") or node.get("statements"))) > 1
        if kind == "CallNode":
            result = result or "attribute_write" in node["flags"] \
                or "safe_navigation" in node["flags"] \
                or (node["receiver"] is None and node["name"] in EMITTING_CALLS)
        if not result and kind != "LambdaNode":
            result = any(self.emits(c) for c in children(node))
        self.emit_cache[id(node)] = result
        return result

    def emit(self, nid):
        if self.b.node(nid).CATEGORY != "control":
            self.b.emit(nid)
            self.emitted.add(nid)
        return nid

    def fresh(self, nid):
        if nid in self.emitted and self.b.seq.items[-1:] != [nid]:
            return self.b.data("Assign", (nid,))
        return nid

    def bind(self, name, nid, local=False):
        return self.known(self.b.bind(name, self.fresh(nid), local))

    def known(self, nid):
        self.bound.add(nid)
        return nid

    def declare(self, name, local=False):
        return self.known(self.b.declare(name, local))

    def latest(self, name):
        nid = self.b.lookup(name)
        if nid is not None:
            self.bound.add(nid)
        return nid

    def craft(self, base, tag, node):
        return self.crafted.setdefault((id(base), tag), node)

    def stash(self, nid):
        if nid in self.bound or self.b.node(nid).KIND in ("Func", "Class"):
            return nid
        return self.bind(self.b.temp(), nid, local=True)

    def null(self):
        return self.b.literal(None)

    def binary(self, op, left, right):
        return self.b.data("BinaryOp", (left, right), op=op)

    def negate(self, nid):
        return self.b.data("UnaryOp", (nid,), op="not")

    def invoke(self, receiver, name, args=(), **attrs):
        return self.b.data("MethodCall", (receiver, *args), name=name, **attrs)

    def symbol(self, name):
        return self.b.data("Symbol", name=name)

    def pin(self, nid, node, later):
        if node["type"].startswith("LocalVariable") or nid in self.bound:
            changed = set().union(*(written_locals(n) for n in later))
            names = {n["name"] for n in walk(node) if n["type"].startswith("LocalVariable")}
            if changed & names:
                return self.emit(self.b.data("Assign", (nid,)))
            return nid
        if self.b.node(nid).KIND in PURE_KINDS:
            return nid
        return self.emit(nid)

    def many(self, nodes):
        out = []
        for index, node in enumerate(nodes):
            later = [n for n in nodes[index + 1:] if self.emits(n)]
            if node["type"] == "SplatNode":
                inner = self.splat_source(node)
                if later and node["expression"] is not None:
                    inner = self.pin(inner, node["expression"], later)
                out.append(self.b.data("Spread", (inner,)))
                continue
            nid = self.value(node)
            out.append(self.pin(nid, node, later) if later else nid)
        return out

    def splat_source(self, node):
        if node["expression"] is None:
            nid = self.latest("*")
            if nid is None:
                raise Unsupported(None, "anonymous splat without a parameter")
            return nid
        return self.value(node["expression"])

    def text_of(self, node):
        start, end = node["loc"]
        text = self.source[start:end]
        reach = end
        for item in walk(node):
            opening = item.get("opening_loc")
            closing = item.get("closing_loc")
            if opening and closing and closing[1] > reach \
                    and self.source[opening[0]:opening[0] + 2] == b"<<":
                reach = closing[1]
        if reach > end:
            line = self.source.find(b"\n", end)
            text += self.source[line:reach].rstrip(b"\n") + b"\n"
        return text.decode("utf-8", "replace")

    def opaque_names(self, node):
        names = {}
        whole = node["type"] in SCOPES
        receiver = node.get("receiver") if node["type"] == "DefNode" else node.get("expression")
        if whole and receiver is not None:
            names.update((n["name"], True) for n in walk(receiver)
                         if n["type"] == "LocalVariableReadNode")
        for name in self.evaluated_names(node):
            names[name] = True
        for item in walk(node):
            found = VARIABLE_NODE.match(item["type"])
            if found and (found[1] in ("Constant", "GlobalVariable")):
                names[item["name"]] = True
        if not whole:
            for item in walk(node, SCOPES):
                found = VARIABLE_NODE.match(item["type"])
                if found and found[1] == "LocalVariable":
                    names[item["name"]] = True
            for name in sorted(written_locals(node, SCOPES | {"BlockNode", "LambdaNode"})):
                if self.latest(name) is None:
                    self.declare(name)
        return sorted(names)

    def evaluated_names(self, node):
        if not is_bare_call(node, "eval") or len(argument_list(node["arguments"])) != 1:
            return []
        words = {w for n in walk(node) if n["type"] == "StringNode"
                 and isinstance(n["unescaped"], str) for w in WORD.findall(n["unescaped"])}
        return sorted(w for w in words if self.b.lookup(w) is not None)

    def opaque(self, node, is_expr):
        if self.frame.kind == "classbody":
            raise Unsupported(None, "opaque code in a class body")
        self.causes[node["type"]] += 1
        uses = self.opaque_names(node)
        text = self.text_of(node)
        if node["type"] == "FlipFlopNode":
            text = f"(({text}) ? true : false)"
        return self.b.opaque(text, uses, is_expr)

    def opaque_value(self, node):
        if node["type"] in STATEMENT_ONLY or self.has_jump(node):
            self.opaque(node, False)
            return self.null()
        return self.opaque(node, True)

    def statements(self, node, sink):
        items = node if isinstance(node, list) else body_list(node)
        if not items:
            return
        for item in items[:-1]:
            self.statement(item, None)
        self.statement(items[-1], sink)

    def statement(self, node, sink):
        self.guard(node, lambda: self.lower_statement(node, sink))

    def lower_statement(self, node, sink):
        kind = node["type"]
        if id(node) in self.absorbed:
            return
        if id(node) in self.forced or kind in OPAQUE_TYPES:
            if sink is None or kind in STATEMENT_ONLY or self.has_jump(node):
                self.opaque(node, False)
            else:
                sink(self.opaque(node, True))
            return
        handler = getattr(self, f"s_{kind}", None)
        if handler is not None:
            handler(node, sink)
            return
        if kind == "CallNode" and self.statement_call(node, sink):
            return
        nid = self.value(node)
        if sink is None:
            self.emit(nid)
        else:
            sink(nid)

    def value(self, node):
        kind = node["type"]
        if id(node) in self.forced or kind in OPAQUE_TYPES:
            return self.opaque_value(node)
        if kind in JUMPS:
            self.lower_statement(node, None)
            return self.null()
        if kind == "DefNode":
            self.lower_statement(node, None)
            return self.symbol(node["name"])
        found = VARIABLE_NODE.match(kind)
        if found:
            return self.variable(node, found[1], found[2])
        handler = getattr(self, f"v_{kind}", None)
        if handler is not None:
            try:
                return handler(node)
            except Unsupported as error:
                error.node = error.node or node
                raise
        if hasattr(self, f"s_{kind}"):
            return self.collect(lambda sink: self.lower_statement(node, sink))
        raise Unsupported(node, f"no lowering for {kind}")

    def collect(self, action):
        name = self.b.temp()
        self.declare(name, local=True)

        def sink(nid):
            self.bind(name, nid)
        sink.preset = True
        action(sink)
        return self.latest(name)

    def choose(self, cond, then, otherwise):
        nid = self.b.select(cond, lambda: self.fresh(then()), lambda: self.fresh(otherwise()))
        self.bound.add(nid)
        return nid

    def short(self, op, left, right):
        nid = self.b.short_circuit(op, left, lambda: self.fresh(right()))
        self.bound.add(nid)
        return nid

    def v_NilNode(self, node):
        return self.null()

    def v_TrueNode(self, node):
        return self.b.literal(True)

    def v_FalseNode(self, node):
        return self.b.literal(False)

    def v_SelfNode(self, node):
        return self.this()

    def this(self):
        if self.frame.cls is not None and self.frame.static:
            return self.frame.cls.nid
        return self.b.data("VarRef", scope="self", name="self")

    def v_IntegerNode(self, node):
        value = node["value"]
        if -(1 << 63) <= value < 1 << 63:
            return self.b.literal(value)
        return self.b.data("Literal", type="bigint", value=value)

    def v_FloatNode(self, node):
        return self.b.literal(float(node["value"]))

    def v_RationalNode(self, node):
        parts = [self.v_IntegerNode({"value": node[k]}) for k in ("numerator", "denominator")]
        return self.b.data("Call", parts, name="Rational")

    def v_ImaginaryNode(self, node):
        return self.b.data("Call", (self.b.literal(0), self.value(node["numeric"])), name="Complex")

    def plain_text(self, node):
        text = node["unescaped"]
        if isinstance(text, dict):
            return text["bytes"].encode("latin-1")
        return text

    def v_StringNode(self, node):
        return self.b.literal(self.plain_text(node))

    def v_SymbolNode(self, node):
        text = self.plain_text(node)
        if isinstance(text, bytes):
            return self.invoke(self.b.literal(text), "to_sym")
        return self.symbol(self.hidden(text))

    def hidden(self, name):
        sigil = name[:len(name) - len(name.lstrip("@"))]
        return sigil + self.field(name) if sigil and name != sigil else name

    def v_SourceLineNode(self, node):
        return self.b.literal(self.source.count(b"\n", 0, node["loc"][0]) + 1)

    def v_SourceFileNode(self, node):
        return self.b.data("VarRef", scope="global", name="$0")

    def v_SourceEncodingNode(self, node):
        return self.b.data("VarRef", scope="constant", name="Encoding::UTF_8")

    def v_BackReferenceReadNode(self, node):
        return self.b.data("VarRef", scope="global", name=node["name"])

    def v_NumberedReferenceReadNode(self, node):
        return self.b.data("VarRef", scope="global", name=f"${node['number']}")

    def interpolate(self, parts):
        flat = []
        stack = list(reversed(parts))
        while stack:
            part = stack.pop()
            kind = part["type"]
            if kind == "InterpolatedStringNode":
                stack.extend(reversed(part["parts"]))
            elif kind == "StringNode" and isinstance(part["unescaped"], str):
                flat.append(part["unescaped"])
            elif kind == "EmbeddedVariableNode":
                flat.append(part["variable"])
            else:
                flat.append(part)
        values = iter(self.many([p for p in flat if not isinstance(p, str)]))
        texts = []
        operands = []
        for part in flat:
            if not isinstance(part, str):
                operands.append(next(values))
                texts.append(None)
            elif texts and texts[-1] is not None:
                texts[-1] += part
            else:
                texts.append(part)
        if not operands:
            return self.b.literal("".join(texts))
        return self.b.data("StrInterp", operands, parts=texts)

    def v_InterpolatedStringNode(self, node):
        return self.interpolate(node["parts"])

    def v_InterpolatedSymbolNode(self, node):
        return self.invoke(self.interpolate(node["parts"]), "to_sym")

    def v_EmbeddedStatementsNode(self, node):
        items = body_list(node["statements"])
        if not items:
            return self.b.literal("")
        if len(items) == 1:
            return self.value(items[0])
        return self.collect(lambda sink: self.statements(items, sink))

    def v_RegularExpressionNode(self, node):
        text = self.plain_text(node)
        if isinstance(text, bytes):
            raise Unsupported(node, "binary regular expression")
        flags = "".join(c for f, c in REGEX_FLAGS if f in node["flags"])
        return self.b.data("RegexLit", pattern=text, flags=flags)

    def v_InterpolatedRegularExpressionNode(self, node):
        options = sum(v for f, v in REGEX_OPTIONS.items() if f in node["flags"])
        pattern = self.interpolate(node["parts"])
        args = (pattern, self.b.literal(options)) if options else (pattern,)
        return self.b.new("Regexp", args)

    def v_RangeNode(self, node):
        present = iter(self.many([node[s] for s in ("left", "right") if node[s] is not None]))
        bounds = [self.null() if node[s] is None else next(present) for s in ("left", "right")]
        return self.b.data("Range", bounds, exclusive="exclude_end" in node["flags"])

    def v_ArrayNode(self, node):
        return self.b.data("ArrayLit", self.many([self.unwrap(e) for e in node["elements"]]))

    def unwrap(self, node):
        if node["type"] == "KeywordHashNode":
            return self.craft(node, "hash", {**node, "type": "HashNode"})
        return node

    def v_ImplicitNode(self, node):
        return self.value(node["value"])

    def v_HashNode(self, node):
        chunks = [[]]
        for element in node["elements"]:
            if element["type"] == "AssocSplatNode":
                chunks.extend((element, []))
            else:
                chunks[-1].append(element)
        if len(chunks) == 1:
            return self.map_literal(chunks[0])
        result = self.stash(self.map_literal(chunks[0]))
        for chunk in chunks[1:]:
            if isinstance(chunk, list):
                if not chunk:
                    continue
                other = self.map_literal(chunk)
            elif chunk["value"] is None:
                other = self.latest("**")
                if other is None:
                    raise Unsupported(None, "anonymous keyword splat without a parameter")
            else:
                other = self.value(chunk["value"])
            result = self.stash(self.invoke(result, "merge", (other,)))
        return result

    v_KeywordHashNode = v_HashNode

    def map_literal(self, pairs):
        return self.b.data("MapLit", self.many([n for p in pairs for n in (p["key"], p["value"])]))

    def v_ParenthesesNode(self, node):
        items = body_list(node["body"])
        if not items:
            return self.null()
        if len(items) == 1:
            return self.value(items[0])
        return self.collect(lambda sink: self.statements(items, sink))

    def s_ParenthesesNode(self, node, sink):
        self.statements(node["body"], sink)

    def s_StatementsNode(self, node, sink):
        self.statements(node, sink)

    def v_ShareableConstantNode(self, node):
        return self.value(node["write"])

    def logical(self, node, op):
        if is_pure(node["right"]):
            left, right = self.many([node["left"], node["right"]])
            return self.binary(op, left, right)
        return self.short(op, self.value(node["left"]), lambda: self.value(node["right"]))

    def v_AndNode(self, node):
        return self.logical(node, "and")

    def v_OrNode(self, node):
        return self.logical(node, "or")

    def conditional_statement(self, node, op, sink):
        if sink is not None or is_pure(node["right"]):
            nid = self.value(node)
            sink(nid) if sink is not None else self.emit(nid)
            return
        cond = self.value(node["left"])
        with self.b.body(self.b.control("If", (cond if op == "and" else self.negate(cond),))):
            self.statement(node["right"], None)

    def s_AndNode(self, node, sink):
        self.conditional_statement(node, "and", sink)

    def s_OrNode(self, node, sink):
        self.conditional_statement(node, "or", sink)

    def get(self, family, name, node=None):
        if family == "LocalVariable":
            nid = self.latest(name)
            return self.declare(name) if nid is None else nid
        if family == "InstanceVariable":
            target, member = self.instance_place()
            return self.b.data("PropGet", (target,), name=self.field(name), member=member)
        if family == "ClassVariable":
            return self.b.data("PropGet", (self.class_place(node),), name=self.field(name), member="static")
        if family == "GlobalVariable":
            if self.plain_global(name):
                nid = self.latest(name)
                if nid is not None:
                    self.bound.add(nid)
                    return nid
            return self.b.data("VarRef", scope="global", name=name)
        return self.constant_value(self.resolve_constant(name))

    def field(self, name):
        name = name.lstrip("@")
        clash = {name, f"{name}="} & self.method_names and name not in self.attribute_names
        return f"{name}_" if clash else name

    def plain_global(self, name):
        return name not in self.isolated_globals and not STREAM_GLOBAL.match(name)

    def instance_place(self):
        if self.frame.cls is not None and self.frame.static:
            return self.frame.cls.nid, "static"
        return self.b.data("VarRef", scope="self", name="self"), "instance"

    def class_place(self, node):
        if self.frame.cls is None:
            raise Unsupported(node, "class variable outside a class")
        return self.frame.cls.nid

    def put(self, family, name, nid, node=None):
        if family == "LocalVariable":
            return self.bind(name, nid)
        if family == "InstanceVariable":
            target, member = self.instance_place()
            return self.emit(self.b.data("PropSet", (target, nid), name=self.field(name), member=member))
        if family == "ClassVariable":
            target = self.class_place(node)
            return self.emit(self.b.data("PropSet", (target, nid), name=self.field(name), member="static"))
        if family == "GlobalVariable":
            if self.plain_global(name):
                return self.bind(name, nid)
            source = f"assigned_{name.strip('$') or 'global'}"
            source = re.sub(r"\W", "_", source)
            kept = self.bind(source, nid)
            self.causes["GlobalVariableWriteNode"] += 1
            self.b.opaque(f"{name} = {source}", (source,))
            return kept
        if self.frame.cls is not None:
            self.frame.cls.constants.add(name)
            return self.emit(self.b.data("PropSet", (self.frame.cls.nid, nid),
                                         name=name, member="const"))
        return self.bind(name, nid)

    def variable(self, node, family, action):
        name = node["name"]
        if action == "Read":
            return self.get(family, name, node)
        if action == "Target":
            raise Unsupported(node, "assignment target used as a value")
        if action == "Write":
            if family == "Constant" and self.named_class(node["value"], name):
                return self.classes[name].nid
            return self.write(family, name, node)
        if action == "OperatorWrite":
            return self.operator_write(family, name, node)
        op = "or" if action == "OrWrite" else "and"
        if family == "LocalVariable":
            self.get(family, name)
            return self.bind(name, self.short(op, self.get(family, name),
                                                lambda: self.value(node["value"])))
        if family == "Constant" and self.resolve_constant(name)[0] == "external":
            return self.write(family, name, node)
        return self.logical_write(op, lambda: self.get(family, name, node), node["value"],
                                  lambda nid: self.put(family, name, nid, node))

    def write(self, family, name, node):
        value = node["value"]
        if family == "LocalVariable" and self.latest(name) is None \
                and any(n["type"].startswith("LocalVariable") and n["name"] == name
                        for n in walk(value)):
            self.declare(name)
        return self.put(family, name, self.value(value), node)

    def operator_write(self, family, name, node):
        op = BINARY.get(node["binary_operator"])
        if op is None:
            raise Unsupported(node, f"compound operator {node['binary_operator']}")
        previous = self.get(family, name, node)
        if family == "LocalVariable":
            if name in written_locals(node["value"]):
                previous = self.emit(self.b.data("Assign", (previous,)))
                return self.bind(name, self.binary(op, previous, self.value(node["value"])))
            value = self.value(node["value"])
            return self.bind(name, self.b.data("Assign", (value, self.get(family, name)), op=op))
        if family in ("InstanceVariable", "ClassVariable"):
            if family == "InstanceVariable":
                target, member = self.instance_place()
            else:
                target, member = self.class_place(node), "static"
            value = self.value(node["value"])
            return self.emit(self.b.data("PropSet", (target, value), name=self.field(name),
                                         member=member, op=op))
        return self.put(family, name, self.binary(op, previous, self.value(node["value"])), node)

    def logical_write(self, op, read, value, store):
        def assign():
            nid = self.stash(self.value(value))
            store(nid)
            return nid
        return self.short(op, read(), assign)

    def resolve_constant(self, name):
        info = self.frame.cls
        while info is not None:
            for entry in info.lineage():
                if name in entry.nested:
                    return "class", entry.nested[name]
                if name in entry.constants:
                    return "member", entry, name
            info = info.outer
        nid = self.b.lookup_outer(name)
        if nid is not None:
            return "variable", nid
        if name in self.classes:
            return "class", self.classes[name]
        return "external", name

    def resolve_path(self, node):
        if node["type"] == "ConstantReadNode":
            return self.resolve_constant(node["name"])
        if node["type"] != "ConstantPathNode":
            return None
        name = node["name"]
        if node["parent"] is None:
            if name in self.classes:
                return "class", self.classes[name]
            return "external", name
        parent = self.resolve_path(node["parent"])
        if parent is None:
            return None
        if parent[0] == "class":
            for entry in parent[1].lineage():
                if name in entry.nested:
                    return "class", entry.nested[name]
            return "member", parent[1], name
        if parent[0] == "external":
            return "external", f"{parent[1]}::{name}"
        return None

    def constant_value(self, found):
        if found[0] == "class":
            return found[1].nid
        if found[0] == "variable":
            self.bound.add(found[1])
            return found[1]
        if found[0] == "member":
            return self.b.data("PropGet", (found[1].nid,), name=found[2], member="const")
        return self.b.data("VarRef", scope="constant", name=found[1])

    def v_ConstantPathNode(self, node):
        found = self.resolve_path(node)
        if found is not None:
            return self.constant_value(found)
        return self.b.data("PropGet", (self.value(node["parent"]),), name=node["name"],
                           member="const")

    def v_ConstantPathWriteNode(self, node):
        target = node["target"]
        if target["parent"] is None:
            raise Unsupported(node, "top level constant path")
        owner = self.value(target["parent"])
        value = self.value(node["value"])
        return self.emit(self.b.data("PropSet", (owner, value), name=target["name"],
                                     member="const"))

    def v_ItLocalVariableReadNode(self, node):
        return self.get("LocalVariable", "it")

    def v_DefinedNode(self, node):
        value = node["value"]
        while value["type"] == "ParenthesesNode" and len(body_list(value["body"])) == 1:
            value = body_list(value["body"])[0]
        kind = value["type"]
        if kind in ("NilNode", "TrueNode", "FalseNode", "SelfNode"):
            return self.b.literal(kind.removesuffix("Node").lower())
        if kind == "LocalVariableReadNode":
            return self.b.literal("local-variable")
        if VARIABLE_NODE.match(kind) and not kind.endswith("ReadNode"):
            return self.b.literal("assignment")
        if kind == "InstanceVariableReadNode":
            test = self.invoke(self.this(), "instance_variable_defined?",
                               (self.symbol(self.hidden(value["name"])),))
            return self.b.data("Ternary", (test, self.b.literal("instance-variable"), self.null()))
        if kind == "YieldNode":
            test = self.b.data("Call", name="block_given?")
            return self.b.data("Ternary", (test, self.b.literal("yield"), self.null()))
        return self.opaque(node, True)

    def branches(self, arms, otherwise, sink):
        head = None
        for index, (test, disturbing, body) in enumerate(arms):
            if head is None:
                head = self.b.control("If", (test(),))
                with self.b.body(head):
                    self.statements(body, sink)
            elif disturbing:
                with self.b.body(self.b.control("Else", (), (head,))):
                    self.branches(arms[index:], otherwise, sink)
                return
            else:
                middle = self.b.control("ElseIf", (), (head,))
                with self.b.body(middle):
                    with self.b.body(middle, role="cond"):
                        cond = test()
                    self.b.set_operands(middle, (cond,))
                    self.statements(body, sink)
        if otherwise is not None:
            with self.b.body(self.b.control("Else", (), (head,))):
                self.statements(otherwise["statements"], sink)

    def s_IfNode(self, node, sink):
        arms = []
        current = node
        while current is not None and current["type"] == "IfNode":
            predicate = current["predicate"]
            arms.append((lambda p=predicate: self.value(p), self.emits(predicate),
                         current["statements"]))
            current = current["subsequent"]
        self.branches(arms, current, sink)

    def v_IfNode(self, node):
        arms = [node["statements"], (node["subsequent"] or {}).get("statements")]
        if node["subsequent"] is not None and node["subsequent"]["type"] == "ElseNode":
            items = [body_list(a) for a in arms]
            if all(len(i) == 1 and is_pure(i[0]) for i in items):
                operands = self.many([node["predicate"], items[0][0], items[1][0]])
                return self.b.data("Ternary", operands)
        return self.collect(lambda sink: self.s_IfNode(node, sink))

    def s_UnlessNode(self, node, sink):
        self.branches([(lambda: self.negate(self.value(node["predicate"])), True,
                        node["statements"])], node["else_clause"], sink)

    def s_CaseNode(self, node, sink):
        whens = node["conditions"]
        splats = any(c["type"] == "SplatNode" for w in whens for c in w["conditions"])
        if node["predicate"] is None or splats:
            self.case_chain(node, sink)
            return
        if getattr(sink, "jump", None) == "Continue":
            sink(self.collect(lambda inner: self.s_CaseNode(node, inner)))
            return
        head = self.b.control("Switch", (self.value(node["predicate"]),))
        self.frame.targets.append(("switch", None))
        with self.b.body(head):
            for when in whens:
                tests = when["conditions"]
                for position, test in enumerate(tests):
                    case = self.b.control("Case", (self.value(test),), (head,))
                    with self.b.body(case):
                        if position == len(tests) - 1:
                            self.statements(when["statements"], sink)
                            self.end_case()
            otherwise = node["else_clause"]
            if otherwise is not None:
                with self.b.body(self.b.control("Default", (), (head,))):
                    self.statements(otherwise["statements"], sink)
        self.frame.targets.pop()

    def end_case(self):
        last = self.b.seq.items[-1:]
        if last and isinstance(last[0], int) and self.b.node(last[0]).CATEGORY == "jump":
            return
        self.b.jump("Break")

    def case_chain(self, node, sink):
        subject = None
        if node["predicate"] is not None:
            subject = self.bind(self.b.temp(), self.value(node["predicate"]), local=True)

        def matches(test):
            if test["type"] == "SplatNode":
                listed = self.value(test["expression"])
                return self.truthy_any(listed) if subject is None \
                    else self.invoke(listed, "include?", (subject,))
            nid = self.value(test)
            if subject is None:
                return nid
            if test["type"] in CONSTANT_LEAVES - {"RegularExpressionNode"}:
                return self.binary("eq", subject, nid)
            return self.invoke(nid, "===", (subject,))

        def join(tests):
            if len(tests) == 1:
                return matches(tests[0])
            return self.short("or", matches(tests[0]), lambda: join(tests[1:]))

        arms = [(lambda w=when: join(w["conditions"]),
                 len(when["conditions"]) > 1 or self.emits(when["conditions"][0]),
                 when["statements"]) for when in node["conditions"]]
        self.branches(arms, node["else_clause"], sink)

    def truthy_any(self, nid):
        return self.invoke(nid, "any?")

    def looped(self, kind, predicate, negated, body, sink):
        head = self.b.control(kind)

        def condition():
            with self.b.body(head, role="cond"):
                test = self.b.literal(True) if predicate is None else self.value(predicate)
                if negated:
                    test = self.negate(test)
            self.b.set_operands(head, (test,))

        with self.b.body(head):
            if kind == "While":
                condition()
            self.frame.targets.append(("loop", sink))
            self.statements(body, None)
            self.frame.targets.pop()
            if kind == "DoWhile":
                condition()

    def loop(self, node, negated, sink):
        kind = "DoWhile" if "begin_modifier" in node["flags"] else "While"
        self.looped(kind, node["predicate"], negated, node["statements"], sink)

    def s_WhileNode(self, node, sink):
        self.loop(node, False, sink)

    def s_UntilNode(self, node, sink):
        self.loop(node, True, sink)

    def s_ForNode(self, node, sink):
        source = self.stash(self.value(node["collection"]))
        preset = getattr(sink, "preset", False)
        if preset:
            sink(source)
            sink.listed = True
        head = self.b.control("ForEach", (source,))
        index = node["index"]
        with self.b.body(head):
            if index["type"] == "LocalVariableTargetNode":
                self.known(self.b.param(head, index["name"], role="value"))
            else:
                item = self.known(self.b.param(head, self.b.temp(), role="value"))
                self.assign_target(index, item)
            self.frame.targets.append(("loop", sink))
            self.statements(node["statements"], None)
            self.frame.targets.pop()
        if sink is not None and not preset:
            sink(source)

    def jump_value(self, node):
        args = argument_list(node["arguments"])
        if not args:
            return None
        if len(args) == 1 and args[0]["type"] != "SplatNode":
            return self.value(self.unwrap(args[0]))
        return self.b.data("ArrayLit", self.many([self.unwrap(a) for a in args]))

    def s_ReturnNode(self, node, sink):
        nid = self.jump_value(node)
        self.b.jump("Return", () if nid is None else (nid,))

    def target(self):
        for level, (kind, sink) in enumerate(reversed(self.frame.targets), 1):
            if kind == "loop":
                return level, sink
        return None, None

    def leave(self, node, kind):
        nid = self.jump_value(node)
        level, sink = self.target()
        operands = () if nid is None else (nid,)
        if level is None:
            if self.frame.kind == "closure":
                self.b.jump("Return", operands)
            elif self.frame.kind == "block":
                depth = len(self.frame.targets) + 1 if kind == "Break" else 1
                self.b.jump(kind, operands, level=depth)
            else:
                raise Unsupported(None, "jump without a target")
            return
        if nid is not None:
            if kind == "Break" and sink is not None:
                sink(nid)
            else:
                self.emit(nid)
        elif kind == "Break" and getattr(sink, "listed", False):
            sink(self.null())
        self.b.jump(kind, level=level)

    def s_BreakNode(self, node, sink):
        self.leave(node, "Break")

    def s_NextNode(self, node, sink):
        self.leave(node, "Continue")

    def s_RedoNode(self, node, sink):
        self.b.jump("Redo")

    def s_RetryNode(self, node, sink):
        self.b.jump("Retry")

    def s_BeginNode(self, node, sink):
        rescue, otherwise, ensure = (node[k] for k in ("rescue_clause", "else_clause",
                                                       "ensure_clause"))
        if rescue is None and ensure is None:
            self.statements(node["statements"], sink)
            return
        if rescue is None:
            self.protected(lambda: self.statements(node["statements"], sink), ensure)
        elif ensure is not None and otherwise is not None:
            self.protected(lambda: self.rescued(node, rescue, otherwise, sink), ensure)
        else:
            self.rescued(node, rescue, otherwise, sink, ensure)

    def protected(self, action, ensure):
        head = self.b.control("Try")
        with self.b.body(head):
            action()
        self.ensured(head, ensure)

    def ensured(self, head, ensure):
        with self.b.body(self.b.control("Finally", (), (head,))):
            self.statements(ensure["statements"], None)

    def rescued(self, node, rescue, otherwise, sink, ensure=None):
        flag = None
        if otherwise is not None:
            flag = self.b.temp()
            self.bind(flag, self.b.literal(False), local=True)
        head = self.b.control("Try")
        with self.b.body(head):
            self.statements(node["statements"], sink if otherwise is None else None)
            if flag is not None:
                self.bind(flag, self.b.literal(True))
        while rescue is not None:
            self.handler(head, rescue, sink)
            rescue = rescue["subsequent"]
        if ensure is not None:
            self.ensured(head, ensure)
        if flag is not None:
            with self.b.body(self.b.control("If", (self.latest(flag),))):
                self.statements(otherwise["statements"], sink)

    def exception_name(self, node):
        found = self.resolve_path(node)
        if found is None or found[0] in ("variable", "member"):
            raise Unsupported(None, "computed exception class")
        return found[1].ir_name if found[0] == "class" else found[1]

    def handler(self, head, rescue, sink):
        types = [self.exception_name(e) for e in rescue["exceptions"]]
        caught = self.b.control("Catch", (), (head,), types=types)
        reference = rescue["reference"]
        with self.b.body(caught):
            simple = reference is not None and reference["type"] == "LocalVariableTargetNode"
            name = reference["name"] if simple else self.b.temp()
            error = self.known(self.b.param(caught, name, role="exception"))
            if reference is not None and not simple:
                self.assign_target(reference, error)
            self.frame.caught.append(error)
            self.statements(rescue["statements"], sink)
            self.frame.caught.pop()

    def s_RescueModifierNode(self, node, sink):
        head = self.b.control("Try")
        with self.b.body(head):
            self.statement(node["expression"], sink)
        caught = self.b.control("Catch", (), (head,))
        with self.b.body(caught):
            error = self.known(self.b.param(caught, self.b.temp(), role="exception"))
            self.frame.caught.append(error)
            self.statement(node["rescue_expression"], sink)
            self.frame.caught.pop()

    def throw(self, node):
        args = argument_list(node["arguments"])
        if any(a["type"] in ("KeywordHashNode", "SplatNode") for a in args):
            raise Unsupported(node, "raise with keywords or splat")
        if not args:
            error = self.frame.exception()
            if error is None:
                error = self.b.new("RuntimeError", (self.b.literal("unhandled exception"),))
        elif args[0]["type"] in ("StringNode", "InterpolatedStringNode"):
            error = self.b.new("RuntimeError", (self.value(args[0]),))
        else:
            found = self.resolve_path(args[0])
            message = self.many(args[1:2])
            if found is None:
                error = self.value(args[0])
                if message:
                    error = self.invoke(error, "exception", message)
            else:
                error = self.construct(found, message)
        self.b.jump("Throw", (error,))

    def construct(self, found, operands, **attrs):
        if found[0] == "class":
            return self.b.new(found[1].ir_name, operands, **attrs)
        if found[0] == "external":
            return self.b.new(found[1], operands, **attrs)
        return self.b.data("New", (self.constant_value(found), *operands), dynamic=True, **attrs)

    def assign_target(self, node, nid):
        kind = node["type"]
        found = VARIABLE_NODE.match(kind)
        if found:
            self.put(found[1], node["name"], nid, node)
        elif kind == "RequiredParameterNode":
            self.bind(node["name"], nid, local=True)
        elif kind == "MultiTargetNode":
            self.unpack(node, nid)
        elif kind == "CallTargetNode":
            self.emit(self.b.data("PropSet", (self.value(node["receiver"]), nid),
                                  name=node["name"].removesuffix("=")))
        elif kind == "IndexTargetNode":
            self.store_index(node["receiver"], argument_list(node["arguments"]), nid)
        elif kind == "ConstantPathTargetNode" and node["parent"] is not None:
            self.emit(self.b.data("PropSet", (self.value(node["parent"]), nid),
                                  name=node["name"], member="const"))
        else:
            raise Unsupported(None, f"assignment to {kind}")

    def unpack(self, node, source):
        lefts, rest, rights = node["lefts"], node["rest"], node["rights"]
        if rest is not None and (rest["type"] == "ImplicitRestNode" or rest["expression"] is None):
            rest = None
            spread = True
        else:
            spread = rest is not None
        if not spread:
            lefts, rights = lefts + rights, []
        targets = lefts + ([rest["expression"]] if rest is not None and not rights else [])
        if rights:
            source = self.bind(self.b.temp(), self.b.data("Convert", (source,), to="array"),
                               local=True)
        if targets:
            self.destructure(source, targets, rest is not None and not rights)
        if rights:
            if rest is not None:
                span = self.b.data("Range", (self.b.literal(len(lefts)),
                                             self.b.literal(-len(rights) - 1)))
                self.assign_target(rest["expression"],
                                   self.b.data("Index", (source, span)))
            for position, target in enumerate(rights):
                key = self.b.literal(position - len(rights))
                self.assign_target(target, self.b.data("Index", (source, key)))

    def destructure(self, source, targets, rest):
        names = []
        later = []
        for target in targets:
            if target["type"] == "LocalVariableTargetNode" and target["name"] not in names:
                names.append(target["name"])
                if self.latest(target["name"]) is None:
                    self.declare(target["name"])
            elif target["type"] == "RequiredParameterNode":
                names.append(target["name"])
                self.declare(target["name"], local=True)
            else:
                name = self.b.temp()
                names.append(name)
                self.declare(name, local=True)
                later.append((target, name))
        slots = [self.latest(n) for n in names]
        self.emit(self.b.data("Destructure", [source, *slots],
                              keys=list(range(len(targets) - rest)), rest=rest))
        for target, name in later:
            self.assign_target(target, self.latest(name))

    def v_MultiWriteNode(self, node):
        source = self.stash(self.value(node["value"]))
        self.unpack(node, source)
        return source

    def s_MultiWriteNode(self, node, sink):
        if sink is not None:
            sink(self.v_MultiWriteNode(node))
            return
        source = self.value(node["value"])
        if node["rights"] or source in self.bound:
            source = self.stash(source)
        self.unpack(node, source)

    def v_MatchWriteNode(self, node):
        result = self.stash(self.value(node["call"]))
        for target in node["targets"]:
            found = self.choose(result, lambda t=target: self.b.data("Index", (
                self.b.data("VarRef", scope="global", name="$~"), self.symbol(t["name"]))),
                self.null)
            self.assign_target(target, found)
        return result

    def arguments(self, node, block=None, callee=None):
        elements = argument_list(node)
        plain = []
        names = []
        forwarded = False
        for element in elements:
            kind = element["type"]
            if kind == "ForwardingArgumentsNode":
                plain.append({"type": "SplatNode", "expression": None})
                names.append(None)
                forwarded = True
            elif kind != "KeywordHashNode":
                plain.append(element)
                names.append(None)
            elif any(p["type"] == "AssocSplatNode" for p in element["elements"]):
                raise Unsupported(None, "keyword splat argument")
            elif all(p["key"]["type"] == "SymbolNode" and isinstance(p["key"]["unescaped"], str)
                     for p in element["elements"]):
                for pair in element["elements"]:
                    plain.append(pair["value"])
                    names.append(pair["key"]["unescaped"])
            else:
                plain.append(self.unwrap(element))
                names.append(None)
        operands = self.many(plain)
        attrs = {}
        handler = None
        if block is not None:
            handler = self.block_operand(block, callee)
        elif forwarded:
            handler = self.latest("&")
        if handler is not None:
            operands.append(handler)
            names.append(None)
            attrs["block"] = True
        if any(names):
            attrs["arg_names"] = names
        return operands, attrs

    def block_operand(self, node, callee):
        if node["type"] == "BlockNode":
            return self.block(node, callee)
        value = node["expression"]
        if value is None:
            nid = self.latest("&")
            if nid is None:
                raise Unsupported(None, "anonymous block without a parameter")
            return nid
        if value["type"] == "NilNode":
            return None
        if value["type"] == "SymbolNode" and isinstance(value["unescaped"], str):
            return self.symbol_block(value["unescaped"], callee)
        return self.value(value)

    def symbol_block(self, name, callee):
        head = self.b.control("Block")
        paired = name in BINARY or callee in ("inject", "reduce")
        with self.b.body(head):
            first = self.known(self.b.param(head, self.b.temp()))
            if paired:
                second = self.known(self.b.param(head, self.b.temp()))
            if name in BINARY:
                result = self.binary(BINARY[name], first, second)
            elif name in UNARY:
                result = self.b.data("UnaryOp", (first,), op=UNARY[name])
            else:
                result = self.invoke(first, name, (second,) if paired else ())
            self.b.jump("Continue", (result,))
        return head

    def block(self, node, callee):
        if callee in DEFINING_CALLS and any(
                n["type"] == "DefNode" for n in walk(node, {"ClassNode", "ModuleNode"})):
            raise Unsupported(None, "method definition inside a block")
        head = self.b.control("Block")
        with self.b.body(head):
            frame = self.enter("block")
            if callee in ("define_method", "class_eval", "instance_eval"):
                frame.static = False
            self.parameters(head, node["parameters"])
            sink = None if callee in VOID_BLOCKS else self.leave_with("Continue")
            self.body(node["body"], sink)
            self.leave_frame()
        return head

    def enter(self, kind, cls=None, static=False):
        if kind in ("block", "closure"):
            cls, static = self.frame.cls, self.frame.static
        self.frame = Frame(kind, self.frame, cls, static)
        return self.frame

    def leave_frame(self):
        self.frame = self.frame.parent

    def leave_with(self, kind):
        def sink(nid):
            node = self.b.node(nid)
            empty = node.KIND == "Literal" and node.attrs["value"] == "NULL" \
                and node.attrs["type"] == "special" and nid not in self.bound
            self.b.jump(kind, () if empty else (nid,))
        sink.jump = kind
        return sink

    def body(self, node, sink):
        if node is None:
            return
        self.statements(node, sink)

    def closure(self, parameters, body, lenient=False):
        head = self.b.control("Closure")
        with self.b.body(head):
            self.enter("closure")
            self.parameters(head, self.loosened(parameters) if lenient else parameters)
            self.body(body, self.leave_with("Return"))
            self.leave_frame()
        return head

    def v_LambdaNode(self, node):
        return self.closure(node["parameters"], node["body"])

    def loosened(self, node):
        if node is None or node["type"] != "BlockParametersNode" or node["parameters"] is None:
            return node
        inner = node["parameters"]
        if inner["posts"] or inner["rest"] is not None and inner["rest"]["type"] != "RestParameterNode" \
                or any(p["type"] != "RequiredParameterNode" for p in inner["requireds"]):
            return node
        optional = [{**p, "type": "OptionalParameterNode", "value": {"type": "NilNode",
                                                                     "loc": p["loc"]}}
                    for p in inner["requireds"]]
        rest = inner["rest"] or {"type": "RestParameterNode", "loc": inner["loc"], "name": None}
        return {**node, "parameters": {**inner, "requireds": [], "rest": rest,
                                       "optionals": optional + inner["optionals"]}}

    def add_param(self, owner, name, default=None, **attrs):
        nid = self.known(self.b.param(owner, name, default, **attrs))
        if name is not None:
            self.frame.params.append((attrs.get("role", "positional"), name))
        return nid

    def parameters(self, owner, node):
        if node is None:
            return
        if node["type"] == "NumberedParametersNode":
            for number in range(1, node["maximum"] + 1):
                self.add_param(owner, f"_{number}")
            return
        if node["type"] == "ItParametersNode":
            self.add_param(owner, "it")
            return
        locals_ = []
        if node["type"] == "BlockParametersNode":
            locals_ = node["locals"]
            node = node["parameters"]
        pending = []
        if node is not None:
            self.parameter_list(owner, node, pending)
        for local in locals_:
            self.declare(local["name"], local=True)
        for action in pending:
            action()

    def parameter_list(self, owner, node, pending):
        for item in node["requireds"]:
            self.required(owner, item, pending)
        for item in node["optionals"]:
            self.defaulted(owner, item, pending)
        rest = node["rest"]
        if rest is not None and rest["type"] == "RestParameterNode":
            self.add_param(owner, rest["name"] or "*", role="rest")
        for item in node["posts"]:
            self.required(owner, item, pending)
        for item in node["keywords"]:
            if item["type"] == "RequiredKeywordParameterNode":
                self.add_param(owner, item["name"], role="keyword")
            else:
                self.defaulted(owner, item, pending, role="keyword")
        extra = node["keyword_rest"]
        if extra is not None and extra["type"] == "ForwardingParameterNode":
            self.add_param(owner, "*", role="rest")
            self.add_param(owner, "&", role="block")
        elif extra is not None and extra["type"] == "KeywordRestParameterNode":
            self.add_param(owner, extra["name"] or "**", role="keyword_rest")
        if node["block"] is not None and node["block"]["type"] == "BlockParameterNode":
            self.add_param(owner, node["block"]["name"] or "&", role="block")

    def required(self, owner, item, pending):
        if item["type"] == "RequiredParameterNode":
            self.add_param(owner, item["name"])
            return
        nid = self.add_param(owner, self.b.temp())
        pending.append(lambda: self.assign_target(item, nid))

    def defaulted(self, owner, item, pending, **attrs):
        name = item["name"]
        if is_constant(item["value"]):
            self.add_param(owner, name, self.value(item["value"]), **attrs)
            return
        self.add_param(owner, name, self.null(), **attrs)

        def fill():
            missing = self.binary("eq", self.latest(name), self.null())
            with self.b.body(self.b.control("If", (missing,))):
                self.bind(name, self.value(item["value"]))
        pending.append(fill)

    def s_DefNode(self, node, sink):
        receiver = node["receiver"]
        if receiver is not None and not (receiver["type"] == "SelfNode"
                                         and self.frame.kind == "main"):
            self.opaque(node, False)
            return
        nid = self.functions.get(id(node))
        if nid is None:
            nid = self.declare_function(node)
        else:
            self.b.declare_func(node["name"], nid)
            self.signatures[node["name"]] = node["parameters"]
        self.function_body(nid, node, "func", None, False)
        if sink is not None:
            sink(self.symbol(node["name"]))

    def function_body(self, nid, node, kind, cls, static):
        with self.b.body(nid):
            frame = self.enter(kind, cls, static)
            frame.name = node["name"]
            self.parameters(nid, node["parameters"])
            quiet = node["name"] in ("initialize",) or node["name"].endswith("=") \
                and node["name"][0].isalpha()
            self.body(node["body"], None if quiet else self.leave_with("Return"))
            self.leave_frame()

    def named_class(self, value, name):
        if self.frame.kind != "main" or value["type"] != "CallNode" or value["name"] != "new" \
                or value["receiver"] is None or self.latest(name) is not None \
                or name in self.classes or value["receiver"]["type"] != "ConstantReadNode" \
                or value["receiver"]["name"] != "Class" or len(self.frame.targets):
            return False
        args = argument_list(value["arguments"])
        block = value["block"]
        if len(args) > 1 or block is not None and (block["type"] != "BlockNode"
                                                   or block["parameters"] is not None):
            return False
        if args and (self.resolve_path(args[0]) or ("variable",))[0] not in ("class", "external"):
            return False
        node = {"type": "ClassNode", "loc": value["loc"], "name": name,
                "constant_path": {"type": "ConstantReadNode", "name": name, "loc": value["loc"]},
                "superclass": args[0] if args else None, "body": block["body"] if block else None}
        node = self.craft(value, "class", node)
        if id(node) in self.forced:
            return False
        info = self.prepare_class(node, None)
        self.class_body(info)
        return True

    def prepare_class(self, node, outer):
        path = node["constant_path"]
        name = node["name"]
        if path["type"] == "ConstantPathNode":
            found = self.resolve_path(path["parent"]) if path["parent"] is not None else None
            if found is None or found[0] != "class":
                raise Unsupported(node, "class below an unknown constant")
            outer = found[1]
        info = ClassInfo(name, f"{outer.ir_name}_{name}" if outer else name, outer)
        links = ()
        parent = None
        if node["superclass"] is not None:
            found = self.resolve_path(node["superclass"])
            if found is None or found[0] in ("variable", "member"):
                raise Unsupported(node, "computed superclass")
            if found[0] == "class":
                info.parent = found[1]
                parent, links = found[1].ir_name, (found[1].nid,)
            else:
                parent = found[1]
        parts = [node["body"]] + [n["body"] for n in self.merged.get(id(node), [])]
        for part in parts:
            if part is not None and part["type"] != "StatementsNode":
                raise Unsupported(node, "class body with rescue")
            self.collect_members(info, node, body_list(part), False)
        for part in parts:
            if part is None:
                continue
            for item in walk(part, {"ClassNode", "ModuleNode"}):
                if item["type"].startswith("ClassVariable"):
                    self.add_prop(info, self.field(item["name"]), "static", None)
        info.nid = self.b.control("Class", info.defaults, links, name=info.ir_name, parent=parent,
                                  props=info.props)
        self.b.declare_class(info.ir_name, info.nid)
        if outer is not None:
            outer.nested[name] = info
        else:
            self.classes[name] = info
        self.prepared[id(node)] = info
        for nested in info.nested_nodes:
            self.prepare_class(nested, info)
        return info

    def add_prop(self, info, name, member, default, visibility="public"):
        if any(p["name"] == name and p["member"] == member for p in info.props):
            return
        position = None
        if default is not None:
            position = len(info.defaults)
            info.defaults.append(self.value(default))
        info.props.append({"name": name, "member": member, "visibility": visibility,
                           "default": position})

    def collect_members(self, info, node, items, static):
        visibility = "public"
        for item in items:
            kind = item["type"]
            if kind == "DefNode":
                self.add_method(info, node, item, static, visibility)
            elif kind == "SingletonClassNode" and item["expression"]["type"] == "SelfNode" \
                    and not static and (item["body"] is None
                                        or item["body"]["type"] == "StatementsNode"):
                self.collect_members(info, node, body_list(item["body"]), True)
            elif kind == "CallNode" and item["receiver"] is None \
                    and item["name"] in VISIBILITIES + ATTRIBUTE_MACROS:
                visibility = self.member_macro(info, node, item, static, visibility)
            elif static:
                raise Unsupported(node, f"{kind} in a singleton class")
            elif kind in ("AliasMethodNode", "UndefNode"):
                info.after.append(self.rename_call(node, item))
            elif kind == "ClassNode":
                if any(n["name"] == item["name"] for n in info.nested_nodes):
                    raise Unsupported(node, "nested class opened twice")
                info.nested_nodes.append(item)
            elif kind == "ConstantWriteNode":
                info.constants.add(item["name"])
                if is_constant(item["value"]):
                    self.add_prop(info, item["name"], "const", item["value"])
                else:
                    info.after.append(item)
            elif kind == "ClassVariableWriteNode" and is_constant(item["value"]):
                self.add_prop(info, self.field(item["name"]), "static", item["value"])
            elif kind in ("ModuleNode", "SingletonClassNode") or any(
                    n["type"] in ("DefNode", "ClassNode", "ModuleNode") for n in walk(item)):
                raise Unsupported(node, f"definition inside {kind} in a class body")
            else:
                info.after.append(item)

    def rename_call(self, node, item):
        names = item["names"] if item["type"] == "UndefNode" \
            else [item["new_name"], item["old_name"]]
        if any(n["type"] != "SymbolNode" for n in names):
            raise Unsupported(node, "computed method name")
        name = "undef_method" if item["type"] == "UndefNode" else "alias_method"
        return self.craft(item, "rename", self.call_node(item, None, name, names))

    def add_method(self, info, node, item, static, visibility):
        receiver = item["receiver"]
        if receiver is not None:
            if receiver["type"] != "SelfNode" and not (
                    receiver["type"] == "ConstantReadNode" and receiver["name"] == info.name):
                raise Unsupported(node, "singleton method of another object")
            static = True
            visibility = "public"
        name = item["name"]
        info.methods = [m for m in info.methods if (m[0]["name"], m[1]) != (name, static)]
        info.methods.append((item, static, visibility))
        (info.static_names if static else info.instance_names).add(name)

    def member_macro(self, info, node, item, static, visibility):
        args = argument_list(item["arguments"])
        name = item["name"]
        if name in ATTRIBUTE_MACROS:
            for arg in args:
                if arg["type"] not in ("SymbolNode", "StringNode") \
                        or not isinstance(arg["unescaped"], str):
                    raise Unsupported(node, "computed attribute name")
                self.add_prop(info, arg["unescaped"], "static" if static else "instance", None,
                              visibility)
                (info.static_attributes if static else info.attributes).add(arg["unescaped"])
            return visibility
        if not args:
            return name
        for arg in args:
            if arg["type"] == "DefNode":
                self.add_method(info, node, arg, static, name)
            elif arg["type"] == "SymbolNode":
                info.methods = [(m, s, name if (m["name"], s) == (arg["unescaped"], static) else v)
                                for m, s, v in info.methods]
                for prop in info.props:
                    if prop["name"] == arg["unescaped"]:
                        prop["visibility"] = name
            elif arg["type"] == "CallNode" and arg["name"] in ATTRIBUTE_MACROS:
                self.member_macro(info, node, arg, static, name)
            else:
                raise Unsupported(node, "computed visibility")
        return visibility

    def s_ClassNode(self, node, sink):
        info = self.prepared.get(id(node))
        if info is None:
            if node["constant_path"]["type"] == "ConstantReadNode" and node["name"] in self.classes:
                self.opaque(node, False)
                return
            info = self.prepare_class(node, None)
        self.class_body(info)

    def class_body(self, info):
        with self.b.body(info.nid):
            for node, static, visibility in info.methods:
                name = node["name"]
                role = "method"
                if name == "initialize" and not static:
                    name, role = "__constructor", "constructor"
                elif re.fullmatch(r"[A-Za-z_]\w*=", name):
                    name, role = name[:-1], "setter"
                nid = self.b.control("Method", (), (info.nid,), name=name, role=role,
                                     static=static, visibility=visibility)
                self.function_body(nid, node, "method", info, static)
        for nested in info.nested.values():
            self.class_body(nested)
        if info.after:
            self.enter("classbody", info, True)
            self.statements(info.after, None)
            self.leave_frame()

    def v_YieldNode(self, node):
        operands, attrs = self.arguments(node["arguments"])
        if "arg_names" in attrs:
            operands = self.fold_keywords(operands, attrs["arg_names"])
        return self.b.data("BlockYield", operands)

    def super_name(self, node):
        frame = self.frame.method()
        if frame is None or frame.kind != "method":
            raise Unsupported(node, "super outside a method")
        return frame, "__constructor" if frame.name == "initialize" else frame.name

    def v_SuperNode(self, node):
        _, name = self.super_name(node)
        operands, attrs = self.arguments(node["arguments"], node["block"], "super")
        return self.b.static_call("__super", name, operands, **attrs)

    def v_ForwardingSuperNode(self, node):
        frame, name = self.super_name(node)
        operands = []
        names = []
        handler = None
        for role, param in frame.params:
            nid = self.latest(param)
            if nid is None:
                raise Unsupported(node, "super with an unreachable parameter")
            if role == "block":
                handler = nid
                continue
            if role == "keyword_rest":
                raise Unsupported(node, "super with a keyword splat")
            operands.append(self.b.data("Spread", (nid,)) if role == "rest" else nid)
            names.append(param if role == "keyword" else None)
        if node["block"] is not None:
            handler = self.block(node["block"], "super")
        attrs = {}
        if handler is not None:
            operands.append(handler)
            names.append(None)
            attrs["block"] = True
        if any(names):
            attrs["arg_names"] = names
        return self.b.static_call("__super", name, operands, **attrs)

    def statement_call(self, node, sink):
        name = node["name"]
        args = argument_list(node["arguments"])
        if node["receiver"] is not None:
            if self.is_expectation(node):
                self.expectation(node, sink)
                return True
            return self.append_statement(node, args, sink)
        if self.b.lookup_func(name) is not None or self.owned(name):
            return False
        if name in PRINTS:
            if self.simple(args) and node["block"] is None:
                self.print_call(node, args, sink)
                return True
        elif name in ("raise", "fail"):
            self.throw(node)
            return True
        elif name == "loop" and node["block"] is not None and node["block"]["type"] == "BlockNode":
            self.endless(node, sink)
            return True
        elif name in SHARED_BODIES and node["block"] is not None \
                and node["block"]["type"] == "BlockNode" and node["block"]["parameters"] is None:
            self.inline(node["block"], sink)
            return True
        elif self.is_harness(node):
            self.harness(node, args, sink)
            return True
        return False

    def is_harness(self, node):
        name = node["name"]
        block = node["block"]
        if node["receiver"] is None and name in SYNTAX_ASSERTIONS:
            first = argument_list(node["arguments"])[:1]
            return self.simple(first) and all(a["type"] != "SplatNode" for a in first)
        if node["receiver"] is not None or not self.simple(argument_list(node["arguments"])[:2]):
            return False
        if name in GUARDED_ASSERTIONS and block is not None and block["type"] == "BlockNode":
            return True
        if name in DROPPED_ASSERTIONS:
            return True
        if any(a["type"] == "SplatNode" for a in argument_list(node["arguments"])):
            return False
        return self.assertion_shape(node) is not None

    def assertion_shape(self, node):
        name = node["name"]
        args = argument_list(node["arguments"])
        if name in ("assert_equal", "assert_nil", "assert", "refute"):
            return None if name != "refute" or not args else (True, "true", args[0], [])
        found = ASSERTION.match(name)
        if found is None:
            return None
        negated = (found[1] == "refute") != (found[2] is not None)
        rest = found[3]
        if rest in PLAIN_ASSERTIONS and args:
            return negated, PLAIN_ASSERTIONS[rest], args[0], []
        if rest in COMPARED_ASSERTIONS and len(args) >= 2:
            predicate, subject, other = COMPARED_ASSERTIONS[rest]
            extra = args[2:3] if predicate == "close" else []
            return negated, predicate, args[subject], [args[other]] + extra
        if rest == "predicate" and len(args) >= 2 and args[1]["type"] == "SymbolNode":
            return negated, args[1]["unescaped"], args[0], []
        if rest == "operator" and len(args) >= 3 and args[1]["type"] == "SymbolNode":
            return negated, args[1]["unescaped"], args[0], [args[2]]
        if rest == "send" and args and args[0]["type"] == "ArrayNode":
            parts = args[0]["elements"]
            if len(parts) >= 2 and parts[1]["type"] == "SymbolNode":
                return negated, parts[1]["unescaped"], parts[0], parts[2:]
        return None

    def harness(self, node, args, sink):
        name = node["name"]
        block = node["block"]
        if name in GUARDED_ASSERTIONS and block is not None:
            if name.startswith(("assert_raise", "refute_raise")):
                self.attempt(block, sink, self.expected_types(args[:1]))
            else:
                self.guarded(lambda: self.inline(block, sink), [])
        elif name in DROPPED_ASSERTIONS:
            return
        elif name in SYNTAX_ASSERTIONS:
            self.guarded(lambda: self.emit(self.b.static_call(
                "RubyVM::InstructionSequence", "compile", self.many(args[:1]))), ["Exception"])
        else:
            negated, predicate, subject, others = self.assertion_shape(node)
            self.deliver(self.judge(node, negated, predicate, subject, others, None), sink)

    def deliver(self, nid, sink):
        if sink is None:
            self.emit(nid)
        else:
            sink(nid)

    def call_node(self, base, receiver, name, args, block=None):
        arguments = {"type": "ArgumentsNode", "loc": base["loc"], "arguments": args} if args else None
        return {"type": "CallNode", "loc": base["loc"], "flags": [], "receiver": receiver,
                "name": name, "arguments": arguments, "block": block}

    def judge(self, base, negated, predicate, subject, others, block):
        if predicate == "==" and not negated and len(others) == 1:
            return self.b.call("__assert", self.many([subject, self.unwrap(others[0])]))
        if predicate in ("true", "false"):
            nid = self.value(subject)
            if (predicate == "true") != negated:
                return self.b.call("__assert", (nid,))
            return self.b.call("__assert", (self.negate(nid),))
        if predicate == "nil?" and not negated:
            return self.b.call("__assert", (self.value(subject), self.null()))
        if predicate == "close":
            operands = self.many([subject] + others)
            limit = operands[2] if len(operands) > 2 else self.b.literal(0.001)
            gap = self.invoke(self.binary("sub", *operands[:2]), "abs")
            nid = self.binary("gt" if negated else "le", gap, limit)
            return self.b.call("__assert", (nid,))
        if predicate == "eql?" and len(others) == 1:
            nid = self.binary("strict_ne" if negated else "strict_eq", *self.many([subject, *others]))
            return self.b.call("__assert", (nid,))
        call = self.craft(base, f"judge {predicate}",
                          self.call_node(base, subject, predicate, others, block))
        if id(call) in self.forced:
            return self.value(subject)
        if predicate == "==" and negated:
            call = self.craft(base, "judge !=", self.call_node(base, subject, "!=", others))
            negated = False
        nid = self.value(call)
        return self.b.call("__assert", (self.negate(nid) if negated else nid,))

    def is_expectation(self, node):
        if node["name"] in ("should_receive", "should_not_receive"):
            return True
        if node["name"] in EXPECTATIONS:
            return node["receiver"] is not None
        receiver = node["receiver"]
        while receiver is not None and receiver["type"] == "CallNode":
            if receiver["name"] in ("should_receive", "should_not_receive"):
                return True
            if receiver["name"] in EXPECTATIONS and receiver["receiver"] is not None:
                return receiver is node["receiver"] and receiver["arguments"] is None
            if receiver["name"] not in ("with", "and_return", "and_yield", "and_raise",
                                        "any_number_of_times", "at_least", "at_most", "exactly",
                                        "once", "twice", "times"):
                return False
            receiver = receiver["receiver"]
        return False

    def expectation(self, node, sink):
        inner = node
        while inner is not None and inner["type"] == "CallNode" and inner["name"] not in EXPECTATIONS \
                and inner["name"] not in ("should_receive", "should_not_receive"):
            inner = inner["receiver"]
        subject = self.bare(inner["receiver"])
        if inner["name"] not in EXPECTATIONS:
            if subject is not None:
                self.emit(self.value(subject))
            return
        negated = EXPECTATIONS[inner["name"]]
        if inner is not node:
            matcher, args, block = node["name"], argument_list(node["arguments"]), node["block"]
        else:
            given = argument_list(node["arguments"])
            matcher, args, block = None, [], None
            if len(given) == 1 and given[0]["type"] == "CallNode" and given[0]["receiver"] is None:
                matcher = given[0]["name"]
                args = argument_list(given[0]["arguments"])
                block = given[0]["block"] or node["block"]
        self.expect(node, subject, negated, matcher, args, block, sink)

    def bare(self, node):
        while node is not None and node["type"] == "ParenthesesNode" \
                and len(body_list(node["body"])) == 1:
            node = body_list(node["body"])[0]
        return node

    def deferred(self, node):
        if node["type"] == "LambdaNode":
            return node
        if is_bare_call(node, "lambda", "proc") and node["block"] is not None \
                and node["block"]["type"] == "BlockNode":
            return node["block"]
        return None

    def expect(self, node, subject, negated, matcher, args, block, sink):
        body = self.deferred(subject)
        if matcher in RAISERS:
            handler = block if block is not None and block["type"] == "BlockNode" \
                and not negated else None
            types = [] if negated else self.expected_types(args[:1])
            self.attempt(body or subject, sink, types, handler)
            return
        if matcher == "be_computed_by" and self.computed_table(node, subject, args):
            return
        name = MATCHERS.get(matcher, matcher)
        known = name in ("true", "false", "close") or name is not None and (
            name in BINARY or name in ("=~", "===") or name.endswith("?") or matcher == "fnmatch")
        if known and self.simple(args) and not (name == "is_a?" and len(args) != 1):
            if matcher == "include" and len(args) > 1 and block is None:
                self.each_included(node, negated, subject, args)
                return
            self.deliver(self.judge(node, negated, name, subject, args, block), sink)
        elif body is not None:
            self.attempt(body, sink, [])
        else:
            self.deliver(self.value(subject), sink)

    def each_included(self, node, negated, subject, args):
        holder = self.stash(self.value(subject))
        for arg in args:
            nid = self.invoke(holder, "include?", (self.value(arg),))
            self.emit(self.b.call("__assert", (self.negate(nid) if negated else nid,)))

    def computed_table(self, node, subject, args):
        if subject["type"] != "ArrayNode" or not args or args[0]["type"] != "SymbolNode":
            return False
        rows = [r["elements"] if r["type"] == "ArrayNode" else [] for r in subject["elements"]]
        if any(len(r) < 2 or any(e["type"] == "SplatNode" for e in r) for r in rows):
            return False
        for position, row in enumerate(rows):
            call = self.craft(node, f"row {position}", self.call_node(
                node, row[0], args[0]["unescaped"], row[1:-1] + args[1:]))
            if id(call) not in self.forced:
                self.emit(self.b.call("__assert", self.many([call, row[-1]])))
        return True

    def expected_types(self, nodes):
        for node in nodes:
            if node["type"] == "ConstantReadNode" and node["name"] in SCRIPT_ERRORS:
                return ["Exception"]
        return []

    def inline(self, owner, sink):
        parameters = owner["parameters"]
        body = owner["body"]
        stop = {"DefNode", "LambdaNode", "BlockNode"}
        jumps = body is not None and self.has_jump(body)
        returns = body is not None and any(
            n["type"] == "ReturnNode" for n in walk(body, stop - {"BlockNode"}))
        if parameters is not None or jumps or returns:
            nid = self.b.data("Call", (self.closure(parameters, body, True),), dynamic=True)
            self.deliver(nid, sink)
            return
        self.statements(body, sink)

    def guarded(self, action, types, handler=None, sink=None):
        head = self.b.control("Try")
        with self.b.body(head):
            action()
        caught = self.b.control("Catch", (), (head,), types=types)
        with self.b.body(caught):
            name = self.b.temp()
            simple = handler is not None and handler["parameters"] is not None \
                and handler["parameters"]["type"] == "BlockParametersNode" \
                and handler["parameters"]["parameters"] is not None
            if simple:
                first = handler["parameters"]["parameters"]["requireds"][:1]
                if first and first[0]["type"] == "RequiredParameterNode":
                    name = first[0]["name"]
            error = self.known(self.b.param(caught, name, role="exception"))
            if handler is not None and handler["body"] is not None \
                    and not self.has_jump(handler["body"]):
                self.frame.caught.append(error)
                self.statements(handler["body"], None)
                self.frame.caught.pop()
            if sink is not None:
                sink(error)

    def attempt(self, owner, sink, types, handler=None):
        def action():
            if owner["type"] in ("LambdaNode", "BlockNode"):
                self.inline(owner, None)
            else:
                self.emit(self.b.data("Call", (self.value(owner),), dynamic=True))
        self.guarded(action, types, handler, sink)

    def simple(self, args):
        return all(a["type"] not in ("KeywordHashNode", "ForwardingArgumentsNode")
                   for a in args)

    def append_statement(self, node, args, sink):
        receiver = node["receiver"]
        if sink is not None or node["name"] != "<<" or len(args) != 1 \
                or receiver["type"] != "LocalVariableReadNode":
            return False
        nid = self.latest(receiver["name"])
        if nid is None or self.b.node(nid).KIND != "ArrayLit":
            return False
        value = self.value(args[0])
        self.emit(self.b.data("IndexStore", (self.latest(receiver["name"]), value), append=True))
        return True

    def print_call(self, node, args, sink):
        name = node["name"]
        operands = [self.b.node(n).operands and self.spread_source(n) or n
                    for n in self.many(args)]
        wanted = sink is not None and name in ("p", "pp") and len(operands) == 1
        if wanted:
            operands = [self.stash(operands[0])]
        self.emit(self.b.data("Print", operands, newline=PRINTS[name]))
        if wanted:
            sink(operands[0])

    def spread_source(self, nid):
        node = self.b.node(nid)
        if node.KIND == "Spread":
            return self.b.program.slots[node.operands[0]]
        return None

    def endless(self, node, sink):
        block = node["block"]
        stops = any(n["type"] == "CallNode" and n["name"] in ("next", "peek") for n in walk(block)) \
            or "StopIteration" in self.text_of(block)
        if not stops:
            self.looped("While", None, False, block["body"], sink)
            return
        head = self.b.control("Try")
        with self.b.body(head):
            self.looped("While", None, False, block["body"], sink)
        caught = self.b.control("Catch", (), (head,), types=["StopIteration"])
        with self.b.body(caught):
            self.known(self.b.param(caught, self.b.temp(), role="exception"))

    def owned(self, name):
        cls = self.frame.cls
        if cls is None:
            return False
        field = "static_names" if self.frame.static else "instance_names"
        return any(name in getattr(i, field) for i in cls.lineage())

    def v_CallNode(self, node):
        name = node["name"]
        receiver = node["receiver"]
        flags = node["flags"]
        if receiver is None:
            return self.bare_call(node)
        if self.is_expectation(node):
            return self.collect(lambda sink: self.expectation(node, sink))
        if "attribute_write" in flags:
            return self.attribute_write(node)
        if receiver["type"] == "ConstantReadNode" and receiver["name"] == "ScratchPad":
            special = self.scratch(name, argument_list(node["arguments"]))
            if special is not None:
                return special
        found = self.resolve_path(receiver)
        if found is not None and found[0] in ("class", "external") \
                and "safe_navigation" not in flags:
            special = self.constant_call(node, found)
            if special is not None:
                return special
        if receiver["type"] == "SelfNode":
            special = self.self_call(node)
            if special is not None:
                return special
        if "safe_navigation" in flags:
            return self.safe_call(node)
        args = argument_list(node["arguments"])
        plain = self.simple(args) and all(a["type"] != "SplatNode" for a in args) \
            and node["block"] is None
        if plain and len(args) <= 2:
            special = self.operator_call(name, [receiver] + args)
            if special is not None:
                return special
        if name == "call" and "call" not in self.method_names:
            return self.receiver_call(node, "Call")
        if name == "new":
            return self.receiver_call(node, "New")
        return self.receiver_call(node, "MethodCall")

    def operator_call(self, name, nodes):
        count = len(nodes) - 1
        texts = [n["type"] in ("StringNode", "InterpolatedStringNode") for n in nodes]
        if count == 0 and name in ("+@", "-@") and texts[0]:
            return self.value(nodes[0])
        if count == 1 and any(texts):
            special = self.string_operator(name, nodes, texts)
            if special is not None:
                return special
        if count == 1 and name in BINARY:
            return self.binary(BINARY[name], *self.many(nodes))
        if count == 0 and name in UNARY:
            return self.b.data("UnaryOp", (self.value(nodes[0]),), op=UNARY[name])
        if count == 1 and name == "[]":
            return self.b.data("Index", self.many(nodes))
        if count == 2 and name == "[]" and nodes[0]["type"] != "IntegerNode":
            base, *rest = self.many(nodes)
            return self.invoke(base, "slice", rest)
        if count == 0 and name == "nil?" and name not in self.method_names:
            return self.binary("eq", self.value(nodes[0]), self.null())
        if count == 1 and name in ("is_a?", "kind_of?") and name not in self.method_names:
            found = self.resolve_path(nodes[1])
            if found is not None:
                return self.b.call("__instanceof", self.many(nodes))
        if count == 0 and self.is_attribute(name):
            return self.b.data("PropGet", (self.value(nodes[0]),), name=name)
        return None

    def string_operator(self, name, nodes, texts):
        left, right = nodes
        if name == "+" and all(texts):
            return self.binary("concat", *self.many(nodes))
        if not texts[0]:
            return None
        if name == "*" and left["type"] == "StringNode" and isinstance(left["unescaped"], str) \
                and left["unescaped"]:
            width = self.b.literal(len(left["unescaped"]))
            if right["type"] == "IntegerNode" and right["value"] < 0:
                return None
            text, times = self.many(nodes)
            if right["type"] == "IntegerNode":
                length = self.b.literal(len(left["unescaped"]) * right["value"])
            else:
                length = self.binary("mul", times, width)
            return self.invoke(self.b.literal(""), "ljust", (length, text))
        if name == "%":
            if right["type"] == "ArrayNode":
                return self.b.call("format", self.many([left] + right["elements"]))
            if right["type"] in ("IntegerNode", "FloatNode", "StringNode", "InterpolatedStringNode",
                                 "SymbolNode"):
                return self.b.call("format", self.many(nodes))
        return None

    def is_attribute(self, name):
        return name in self.attribute_names and name not in self.method_names

    def receiver_call(self, node, kind):
        operands, attrs = self.with_receiver(node)
        if kind == "MethodCall":
            return self.invoke(operands[0], node["name"], operands[1:], **attrs)
        return self.b.data(kind, operands, dynamic=True, **attrs)

    def with_receiver(self, node, receiver=None):
        elements = argument_list(node["arguments"])
        later = [e for e in elements if self.emits(e)]
        if receiver is None:
            receiver = self.value(node["receiver"])
            if later:
                receiver = self.pin(receiver, node["receiver"], later)
        operands, attrs = self.arguments(node["arguments"], node["block"], node["name"])
        return [receiver, *operands], attrs

    def safe_call(self, node):
        elements = argument_list(node["arguments"])
        name = node["name"]
        if node["block"] is None and all(is_pure(e) for e in elements) \
                and re.fullmatch(r"[A-Za-z_]\w*[?!]?", name):
            if not elements and self.is_attribute(name):
                return self.b.data("PropGet", (self.value(node["receiver"]),), name=name, safe=True)
            operands, attrs = self.with_receiver(node)
            return self.invoke(operands[0], name, operands[1:], safe=True, **attrs)
        receiver = self.stash(self.value(node["receiver"]))

        def invoke():
            operands, attrs = self.with_receiver(node, receiver)
            return self.invoke(operands[0], name, operands[1:], **attrs)
        return self.choose(self.binary("ne", receiver, self.null()), invoke, self.null)

    def constant_call(self, node, found):
        name = node["name"]
        info = found[1] if found[0] == "class" else None
        args = argument_list(node["arguments"])
        if name in BINARY or name in UNARY or name == "===" or name in ("nil?", "is_a?"):
            return None
        if name == "new":
            if info is None and found[1] == "Proc" and node["block"] is not None \
                    and node["block"]["type"] == "BlockNode":
                return self.closure(node["block"]["parameters"], node["block"]["body"], True)
            operands, attrs = self.arguments(node["arguments"], node["block"], name)
            return self.construct(found, operands, **attrs)
        if info is not None and not args and node["block"] is None \
                and any(name in i.static_attributes for i in info.lineage()):
            return self.b.data("PropGet", (info.nid,), name=name, member="static")
        operands, attrs = self.arguments(node["arguments"], node["block"], name)
        return self.b.static_call(info.ir_name if info else found[1], name, operands, **attrs)

    def scratch(self, name, args):
        if name == "record" and args:
            return self.bind("ScratchPad", self.value(self.unwrap(args[0])))
        known = self.b.lookup("ScratchPad") is not None
        if name == "recorded":
            return self.latest("ScratchPad") if known else self.null()
        if name == "clear":
            return self.bind("ScratchPad", self.null())
        if name == "<<" and args and not known:
            return self.bind("ScratchPad", self.b.data("ArrayLit", (self.value(args[0]),)))
        return None

    def self_call(self, node):
        name = node["name"]
        frame = self.frame
        if frame.cls is not None and frame.static:
            return self.constant_call(node, ("class", frame.cls))
        if frame.cls is None and self.b.lookup_func(name) is not None:
            operands, attrs = self.arguments(node["arguments"], node["block"], name)
            return self.b.call(name, operands, **attrs)
        return None

    def attribute_write(self, node):
        name = node["name"]
        args = argument_list(node["arguments"])
        if "safe_navigation" in node["flags"]:
            receiver = self.stash(self.value(node["receiver"]))

            def store():
                nid = self.value(args[-1])
                return self.emit(self.b.data("PropSet", (receiver, nid), name=name[:-1]))
            if name == "[]=":
                raise Unsupported(node, "safe navigation index write")
            return self.choose(self.binary("ne", receiver, self.null()), store, self.null)
        if name == "[]=":
            return self.store_index(node["receiver"], args[:-1], None, args[-1])
        if not self.simple(args):
            raise Unsupported(node, "attribute write with keywords")
        receiver, value = self.many([node["receiver"], args[-1]])
        found = self.resolve_path(node["receiver"])
        static = found is not None and found[0] == "class" or (
            node["receiver"]["type"] == "SelfNode" and self.frame.cls is not None
            and self.frame.static)
        return self.emit(self.b.data("PropSet", (receiver, value), name=name[:-1],
                                     member="static" if static else "instance"))

    def store_index(self, base, keys, nid, value=None, op=None):
        if len(keys) != 1 or keys[0]["type"] in ("SplatNode", "KeywordHashNode"):
            if op is not None or not self.simple(keys):
                raise Unsupported(None, "index write with several keys")
            nodes = [base] + keys + ([] if value is None else [value])
            operands = self.many(nodes)
            if nid is not None:
                operands.append(nid)
            return self.emit(self.invoke(operands[0], "[]=", operands[1:]))
        keys = list(keys)
        while base["type"] == "CallNode" and base["name"] == "[]" and base["block"] is None \
                and base["receiver"] is not None and "safe_navigation" not in base["flags"] \
                and id(base) not in self.forced:
            inner = argument_list(base["arguments"])
            if len(inner) != 1 or inner[0]["type"] in ("SplatNode", "KeywordHashNode"):
                break
            if self.resolve_path(base["receiver"]) is not None:
                break
            keys.insert(0, inner[0])
            base = base["receiver"]
        found = VARIABLE_NODE.match(base["type"])
        owned = found is not None and found[1] in ("InstanceVariable", "ClassVariable") \
            and found[2] == "Read" and id(base) not in self.forced
        nodes = ([] if owned else [base]) + keys + ([] if value is None else [value])
        operands = self.many(nodes)
        if value is not None:
            nid = operands.pop()
        if owned:
            holder = self.bind(self.b.temp(), self.get(found[1], base["name"], base), local=True)
        else:
            holder = operands.pop(0)
        store = self.b.data("IndexStore", (holder, nid, *operands), op=op)
        if owned:
            store = self.bind(self.b.temp(), store, local=True)
            self.put(found[1], base["name"], holder, base)
        else:
            self.emit(store)
        return store

    def index_place(self, node):
        args = argument_list(node["arguments"])
        if len(args) != 1 or args[0]["type"] in ("SplatNode", "KeywordHashNode") \
                or node["block"] is not None or "safe_navigation" in node["flags"]:
            raise Unsupported(node, "compound index write with several keys")
        return args

    def v_IndexOperatorWriteNode(self, node):
        op = BINARY.get(node["binary_operator"])
        if op is None:
            raise Unsupported(node, "compound operator")
        return self.store_index(node["receiver"], self.index_place(node), None, node["value"], op)

    def index_logical(self, node, op):
        key_node = self.index_place(node)[0]
        family = VARIABLE_NODE.match(node["receiver"]["type"])
        owned = family is not None and family[1] in ("InstanceVariable", "ClassVariable")
        base = self.stash(self.value(node["receiver"]))
        key = self.stash(self.value(key_node))

        def store(nid):
            self.emit(self.b.data("IndexStore", (base, nid, key)))
            if owned:
                self.put(family[1], node["receiver"]["name"], base, node)
        return self.logical_write(op, lambda: self.b.data("Index", (base, key)),
                                  node["value"], store)

    def v_IndexOrWriteNode(self, node):
        return self.index_logical(node, "or")

    def v_IndexAndWriteNode(self, node):
        return self.index_logical(node, "and")

    def v_CallOperatorWriteNode(self, node):
        op = BINARY.get(node["binary_operator"])
        if op is None or "safe_navigation" in node["flags"]:
            raise Unsupported(node, "compound attribute write")
        receiver, value = self.many([node["receiver"], node["value"]])
        return self.emit(self.b.data("PropSet", (receiver, value), name=node["read_name"], op=op))

    def call_logical(self, node, op):
        if "safe_navigation" in node["flags"]:
            raise Unsupported(node, "safe compound attribute write")
        receiver = self.stash(self.value(node["receiver"]))
        name = node["read_name"]
        return self.logical_write(
            op, lambda: self.b.data("PropGet", (receiver,), name=name), node["value"],
            lambda nid: self.emit(self.b.data("PropSet", (receiver, nid), name=name)))

    def v_CallOrWriteNode(self, node):
        return self.call_logical(node, "or")

    def v_CallAndWriteNode(self, node):
        return self.call_logical(node, "and")

    def bare_call(self, node):
        name = node["name"]
        args = argument_list(node["arguments"])
        frame = self.frame
        block = node["block"]
        known = self.b.lookup_func(name) is not None
        if frame.cls is not None:
            special = self.member_call(node, known)
            if special is not None:
                return special
        if not known:
            if name in PRINTS and self.simple(args) or name in ("raise", "fail") \
                    or name == "loop" and block is not None and block["type"] == "BlockNode" \
                    or name in SHARED_BODIES and block is not None \
                    and block["type"] == "BlockNode" and block["parameters"] is None \
                    or self.is_harness(node):
                return self.collect(lambda sink: self.statement_call(node, sink))
            if name in OPAQUE_CALLS and args or name == "eval" and self.evaluated_names(node):
                return self.opaque(node, True)
            if name in ("lambda", "proc") and block is not None and block["type"] == "BlockNode":
                return self.closure(block["parameters"], block["body"], name == "proc")
            special = self.assertion(name, args) if block is None else None
            if special is not None:
                return special
            if name == "private_class_method":
                return self.null()
            if name in SPEC_NUMBERS and block is None:
                return self.spec_number(name, args)
            if name == "mock" and block is None:
                return self.b.new("Object")
            if name == "method" and len(args) == 1 and args[0]["type"] == "SymbolNode" \
                    and self.b.lookup_func(args[0]["unescaped"]) is not None:
                return self.b.lookup_func(args[0]["unescaped"])
        operands, attrs = self.arguments(node["arguments"], block, name)
        if known:
            operands, attrs = self.fit_keywords(name, operands, attrs)
        return self.b.call(name, operands, **attrs)

    def spec_number(self, name, args):
        value = SPEC_NUMBERS[name]
        if isinstance(value, float):
            return self.b.literal(value)
        nid = self.v_IntegerNode({"value": value})
        return self.binary("add", nid, self.value(args[0])) if args else nid

    def fit_keywords(self, name, operands, attrs):
        accepted = self.signatures.get(name)
        if "arg_names" not in attrs or (accepted is not None and (accepted["keywords"]
                                                                  or accepted["keyword_rest"])):
            return operands, attrs
        attrs = dict(attrs)
        names = attrs.pop("arg_names")
        handler = [operands.pop()] if attrs.get("block") else []
        return self.fold_keywords(operands, names) + handler, attrs

    def fold_keywords(self, operands, names):
        pairs = [x for o, n in zip(operands, names) if n is not None for x in (self.symbol(n), o)]
        fixed = [o for o, n in zip(operands, names) if n is None]
        return fixed + [self.b.data("MapLit", pairs)] if pairs else fixed

    def assertion(self, name, args):
        if args and args[-1]["type"] == "KeywordHashNode" and len(args) > 2:
            args = args[:-1]
        if not self.simple(args) or any(a["type"] == "SplatNode" for a in args):
            return None
        if name == "assert_equal" and len(args) >= 2:
            expected, actual = self.many(args[:2])
            return self.b.call("__assert", (actual, expected))
        if name == "assert" and args:
            return self.b.call("__assert", (self.value(args[0]),))
        if name == "assert_nil" and args:
            return self.b.call("__assert", (self.value(args[0]), self.null()))
        return None

    def member_call(self, node, known):
        name = node["name"]
        frame = self.frame
        lineage = frame.cls.lineage()
        if frame.static:
            local = name == "new" or any(name in i.static_names | i.static_attributes
                                         for i in lineage)
            special = name in KERNEL or name in EMITTING_CALLS or known
            if name == "private_class_method":
                return self.null()
            if name == "remove_const" and frame.kind == "classbody":
                operands, _ = self.arguments(node["arguments"])
                return self.b.static_call(frame.cls.ir_name, "send", (self.symbol(name), *operands))
            if local or (frame.kind == "classbody" and not special):
                return self.constant_call(node, ("class", frame.cls))
            return None
        if any(name in i.instance_names for i in lineage) \
                or (not known and name in self.method_names and name not in EMITTING_CALLS):
            operands, attrs = self.arguments(node["arguments"], node["block"], name)
            return self.invoke(self.this(), name, operands, **attrs)
        if node["arguments"] is None and node["block"] is None \
                and any(name in i.attributes for i in lineage):
            return self.b.data("PropGet", (self.this(),), name=name)
        return None


def parse(path):
    command = ["ruby", "-W0", "--disable-gems", PARSER, path]
    try:
        done = subprocess.run(command, capture_output=True, timeout=PARSE_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise TranslationError("parser timed out") from None
    except OSError as error:
        raise TranslationError(f"cannot run the parser: {error}") from error
    if done.returncode != 0:
        lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise TranslationError("parse error", lines or ["no message"])
    try:
        return json.loads(done.stdout)
    except (ValueError, RecursionError) as error:
        raise TranslationError(f"unreadable parser output: {error}") from error


def translate_detailed(path):
    path = os.fspath(path)
    try:
        with open(path, "rb") as handle:
            source = handle.read()
    except OSError as error:
        raise TranslationError(f"cannot read the file: {error}") from error
    limit = sys.getrecursionlimit()
    digits = sys.get_int_max_str_digits()
    sys.setrecursionlimit(max(limit, RECURSION))
    sys.set_int_max_str_digits(0)
    try:
        return Translator(parse(path), source).run()
    except RecursionError:
        raise TranslationError("program is nested too deeply") from None
    finally:
        sys.setrecursionlimit(limit)
        sys.set_int_max_str_digits(digits)


def translate(path):
    return translate_detailed(path).program


def seed_files(directory):
    return sorted(os.path.join(base, name) for base, _, names in os.walk(directory)
                  for name in names if name.endswith(".rb"))


def measure(directory, sample, seed):
    files = seed_files(directory)
    if len(files) > sample:
        files = random.Random(seed).sample(files, sample)
    refused = Counter()
    crashed = Counter()
    handled = Counter()
    causes = Counter()
    nodes = opaque = done = 0
    for path in files:
        try:
            result = translate_detailed(path)
        except TranslationError as error:
            refused[re.sub(r"\d+", "N", str(error))[:110]] += 1
            continue
        except Exception as error:
            crashed[f"{type(error).__name__}: {str(error)[:80]}"] += 1
            print(f"uncaught {type(error).__name__} in {path}", file=sys.stderr)
            continue
        done += 1
        nodes += len(result.program.nodes)
        opaque += sum(n.KIND == "Opaque" for n in result.program.nodes.values())
        causes.update(result.causes)
        handled.update(result.internal)
        for message in result.internal:
            print(f"handled {message} in {path}", file=sys.stderr)
    tried = len(files)
    print(f"files tried: {tried}")
    print(f"translated and valid: {done} ({100 * done / max(tried, 1):.1f}%)")
    print(f"mean nodes per program: {nodes / max(done, 1):.1f}")
    print(f"opaque ratio: {opaque}/{nodes} = {100 * opaque / max(nodes, 1):.2f}%")
    for title, counter in (("TranslationError", refused), ("uncaught exceptions", crashed),
                           ("exceptions handled by an Opaque fallback", handled),
                           ("Prism types behind Opaque", causes)):
        print(f"{title}: {sum(counter.values())}")
        for text, count in counter.most_common(15):
            print(f"  {count:5d}  {text}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m translation.ruby")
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
    if options.lift_debug:
        from lifting.base import lift
        from testing.tests.debug_emitter import DebugEmitter
        print(lift(program, "ruby", DebugEmitter("ruby")), end="")
    else:
        print(program.dumps(indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

import argparse
import json
import os
import random
import re
import subprocess
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from translation.builder import Builder
from translation.errors import TranslationError

PARSER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "parsers", "js", "parse.js")
PARSE_TIMEOUT = 30
RECURSION = 60000
STACK_BYTES = 256 * 1024 * 1024
SAFE_INTEGER = 2 ** 53
NATIVE_PREFIX = "__native_"
CONSTRUCTOR = "__constructor"
MAX_HOLES = 16
NEVER = float("inf")
DECLARING = 0

BINARY_OPS = {
    "+": "add", "-": "sub", "*": "mul", "/": "div", "%": "mod", "**": "pow",
    "==": "eq", "!=": "ne", "===": "strict_eq", "!==": "strict_ne",
    "<": "lt", "<=": "le", ">": "gt", ">=": "ge",
    "&": "bit_and", "|": "bit_or", "^": "bit_xor", "<<": "shl", ">>": "shr", ">>>": "ushr",
}
LOGICAL_OPS = {"&&": "and", "||": "or", "??": "coalesce"}
UNARY_OPS = {"!": "not", "~": "bit_not", "-": "neg", "+": "pos"}
SPECIAL_NAMES = {"undefined": "NULL", "NaN": "NAN", "Infinity": "INF"}
CONVERSIONS = {"String": "str", "Number": "float", "Boolean": "bool"}
PRINTERS = {"print", "debug"}
CONSOLE_PRINTERS = {"log", "info", "warn", "error", "debug"}
BUILTIN_NAMES = set(
    "Array ArrayBuffer Atomics BigInt Boolean DataView Date Error Function Infinity Intl Iterator "
    "JSON Map Math NaN Number Object Promise Proxy RangeError ReferenceError Reflect RegExp Set "
    "SharedArrayBuffer String Symbol SyntaxError TypeError URIError WeakMap WeakRef WeakSet "
    "Float32Array Float64Array Int8Array Int16Array Int32Array Uint8Array Uint16Array Uint32Array "
    "Uint8ClampedArray BigInt64Array BigUint64Array console eval globalThis isFinite isNaN "
    "parseFloat parseInt print".split())
EXPECTED_FIRST = {"assertEquals", "assertSame", "assertArrayEquals", "assertPropertiesEqual",
                  "assertEqualsDelta"}
ACTUAL_FIRST = {"shouldBe", "shouldEqual", "sameValue", "assert.equals", "assert.same",
                "assertContains", "assert.sameValue", "assert.compareArray", "assert.deepEqual",
                "assert.strictEqual", "assert.equal", "assert.deepStrictEqual"}
DIFFERENT = {"assertNotEquals": "ne", "assertNotSame": "strict_ne",
             "assert.notSameValue": "strict_ne", "assert.notEqual": "ne",
             "assert.notStrictEqual": "strict_ne"}
AGAINST_CONSTANT = {"assertNull": ("strict_eq", "NULL"), "assertNotNull": ("strict_ne", "NULL"),
                    "assertUndefined": ("strict_eq", "NULL"),
                    "assertNotUndefined": ("strict_ne", "NULL")}
TRUTHY = {"assertTrue", "assert", "shouldBeTrue", "assert.ok"}
FALSY = {"assertFalse", "shouldBeFalse"}
THROWING = {"assertThrows": 0, "assertThrowsEquals": 0, "shouldThrow": 0, "assert.throws": 1,
            "shouldThrowSyntaxError": 0, "shouldThrowTypeError": 0, "shouldThrowRangeError": 0,
            "shouldThrowReferenceError": 0, "assertException": 0, "assert.throwsAsync": 1}
RUNNING = {"assertDoesNotThrow", "shouldNotThrow", "assert.doesNotThrow", "asyncTest"}
FAILING = {"assertUnreachable", "fail", "FAIL", "testFailed"}
LOOP_COUNT = 1000
HARNESS_NUMBERS = {"testLoopCount": LOOP_COUNT, "$MAX_ITERATIONS": LOOP_COUNT}
HARNESS_ERRORS = {"Test262Error", "MjsUnitAssertionError"}
HARNESS_OBJECTS = {"$vm", "$262", "$"}
HARNESS_PREFIXES = ("$vm.", "$262.", "$.")
COLLECTORS = {"gc", "fullGC", "edenGC", "$vm.gc", "$vm.edenGC", "$262.gc", "__callGC"}
DROPPED = set(
    "noInline noDFG noFTL noOSRExitFuzzing neverInlineFunction neverInline OSRExit "
    "drainMicrotasks assertOptimized assertUnoptimized assertMaglevved assertNotMaglevved "
    "assertTurboFanned assertThrowsAsync externalizeString checkModuleSyntax checkScriptSyntax "
    "setUnhandledRejectionCallback allowProxyTraps samplingProfilerStackTraces "
    "startSamplingProfiler generateHeapSnapshot mallocInALoop $DONE $DONOTEVALUATE "
    "copyFunctionWithFreshFeedback ForceOSR finalizationRegistryDeadCount".split())
ANSWERS = {
    "isFinalTier": True, "isOptimized": True, "isMaglevved": True, "isTurboFanned": True,
    "topFrameIsMaglevved": True, "isBaseline": False, "isOneByteString": True,
    "is8BitString": True, "isRope": True, "platformSupportsSamplingProfiler": False,
    "numberOfDFGCompiles": 1, "reoptimizationRetryCount": 0, "$vm.dfgTrue": True,
    "$vm.ftlTrue": True, "$vm.useJIT": True, "$vm.isHavingABadTime": False,
    "$vm.indexingMode": "", "$vm.inlineCapacity": 6, "$vm.icuVersion": 70,
}
SAME_VALUE = set(
    "fiatInt52 createExternalizableString createExternalizableTwoByteString ensureArrayStorage "
    "createUncachedExternalString createNonRopeNonAtomString createHeapBigInt "
    "$vm.make16BitStringIfPossible $vm.toCacheableDictionary $vm.toUncacheableDictionary "
    "$vm.flattenDictionaryObject $vm.ensureArrayStorage $vm.createGlobalProxy".split())
NEW_GLOBALS = {"createGlobalObject", "$vm.createGlobalObject"}
DETACHERS = {"transferArrayBuffer", "$262.detachArrayBuffer"}
IGNORE_TEXT = "(function () {})"
RUN_TEXT = "(function (...a) { try { a[%d](); } catch (e) { return e; } })"
FUNCTIONS = ("FunctionDeclaration", "FunctionExpression", "ArrowFunctionExpression")
CLASSES = ("ClassDeclaration", "ClassExpression")
PATTERNS = ("ArrayPattern", "ObjectPattern")
LOOPS = ("ForStatement", "ForInStatement", "ForOfStatement", "WhileStatement", "DoWhileStatement")
HELD = "HeldValue"


class Unsupported(Exception):
    pass


class Stats:
    def __init__(self):
        self.opaque = Counter()
        self.failures = Counter()


class Binding:
    def __init__(self, name, scope, kind, ready):
        self.name = name
        self.scope = scope
        self.kind = kind
        self.ready = ready
        self.key = name
        self.declarations = 1
        self.assigned = False
        self.remote = False
        self.earliest = NEVER
        self.nid = None
        self.statics = ()

    @property
    def direct(self):
        return self.nid is not None

    @property
    def fixed(self):
        return not self.assigned and self.declarations == 1


class Scope:
    def __init__(self, owner, parent, function=False, hoisted_at=None):
        self.owner = owner
        self.parent = parent
        self.function = function
        self.hoisted_at = hoisted_at
        self.names = {}
        self.leaked = {}
        self.functions = []
        self.classes = []

    def add(self, name, kind, ready):
        found = self.names.get(name)
        if found is None:
            found = self.names[name] = Binding(name, self, kind, ready)
        elif kind == "function" or found.kind == "function":
            if kind == "function":
                found.declarations += 1
                found.kind = "function"
        return found

    def enclosing_function(self):
        scope = self
        while not scope.function:
            scope = scope.parent
        return scope


def children(node):
    for key, value in node.items():
        if key[0] == "_":
            continue
        if isinstance(value, dict):
            if "type" in value:
                yield value
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict) and "type" in item:
                    yield item


def walk(node, into_functions=True):
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        if into_functions or current is node or current["type"] not in FUNCTIONS:
            stack.extend(children(current))


def pattern_names(node):
    if node is None:
        return
    kind = node["type"]
    if kind == "Identifier":
        yield node["name"]
    elif kind == "ArrayPattern":
        for item in node["elements"]:
            yield from pattern_names(item)
    elif kind == "ObjectPattern":
        for item in node["properties"]:
            yield from pattern_names(item["value"] if item["type"] == "Property" else item)
    elif kind == "RestElement":
        yield from pattern_names(node["argument"])
    elif kind == "AssignmentPattern":
        yield from pattern_names(node["left"])


def unlabelled(node):
    while node["type"] == "LabeledStatement":
        node = node["body"]
    return node


class Resolver:
    def __init__(self, tree):
        self.references = []
        self.root = Scope(tree, None, function=True)
        self.open_statements(tree, tree["body"], self.root)
        self.hoist_vars(tree, self.root)
        for statement in tree["body"]:
            self.scan(statement, self.root)
        self.resolve()

    def open_statements(self, owner, statements, scope):
        owner["_scope"] = scope
        start = statements[0]["start"] if statements else 0
        for statement in statements:
            target = unlabelled(statement)
            kind = target["type"]
            if kind == "FunctionDeclaration":
                scope.functions.append(target)
                target["_hoisted_at"] = start
                name = target["id"]["name"]
                binding = scope.add(name, "function", start + 1)
                target["_binding"] = binding
                if not scope.function:
                    scope.enclosing_function().leaked[name] = binding
            elif kind == "ClassDeclaration":
                scope.classes.append(target)
                target["_binding"] = scope.add(target["id"]["name"], "class", target["end"])
            elif kind == "VariableDeclaration" and target["kind"] != "var":
                self.declare(target, scope)

    def declare(self, declaration, scope):
        for item in declaration["declarations"]:
            for name in pattern_names(item["id"]):
                scope.add(name, declaration["kind"], item["end"])

    def hoist_vars(self, body, scope):
        found = [n for n in walk(body, into_functions=False)
                 if n["type"] == "VariableDeclaration" and n["kind"] == "var"]
        for declaration in sorted(found, key=lambda n: n["start"]):
            self.declare(declaration, scope)

    def refer(self, node, scope, write, defines):
        self.references.append((node, scope, write, defines))

    def pattern(self, node, scope, write=True, defines=None):
        if node is None:
            return
        kind = node["type"]
        if kind == "Identifier":
            self.refer(node, scope, write, defines)
        elif kind == "ArrayPattern":
            for item in node["elements"]:
                self.pattern(item, scope, write, defines)
        elif kind == "ObjectPattern":
            for item in node["properties"]:
                if item["type"] == "Property":
                    if item["computed"]:
                        self.scan(item["key"], scope)
                    self.pattern(item["value"], scope, write, defines)
                else:
                    self.pattern(item, scope, write, defines)
        elif kind == "RestElement":
            self.pattern(node["argument"], scope, write, defines)
        elif kind == "AssignmentPattern":
            self.pattern(node["left"], scope, write, defines)
            self.scan(node["right"], scope)
        else:
            self.scan(node, scope)

    def function(self, node, scope):
        if node["type"] == "FunctionExpression" and node["id"]:
            scope = Scope(node["id"], scope)
            node["_self"] = scope.add(node["id"]["name"], "self", 0)
        inner = Scope(node, scope, function=True, hoisted_at=node.get("_hoisted_at"))
        node["_scope"] = inner
        for param in node["params"]:
            for name in pattern_names(param):
                inner.add(name, "param", 0)
        body = node["body"]
        if body["type"] == "BlockStatement":
            self.open_statements(node, body["body"], inner)
            self.hoist_vars(body, inner)
        for param in node["params"]:
            self.pattern(param, inner, write=False)
        if body["type"] == "BlockStatement":
            for statement in body["body"]:
                self.scan(statement, inner)
        else:
            self.scan(body, inner)

    def scan(self, node, scope):
        if node is None:
            return
        kind = node["type"]
        if kind == "Identifier":
            self.refer(node, scope, False, None)
        elif kind in FUNCTIONS:
            self.function(node, scope)
        elif kind in CLASSES:
            self.scan(node["superClass"], scope)
            if kind == "ClassExpression" and node["id"]:
                scope = Scope(node, scope)
                node["_binding"] = scope.add(node["id"]["name"], "class", node["end"])
            for member in node["body"]["body"]:
                self.scan(member, scope)
        elif kind == "MemberExpression":
            self.scan(node["object"], scope)
            if node["computed"]:
                self.scan(node["property"], scope)
        elif kind in ("Property", "MethodDefinition", "PropertyDefinition"):
            if node["computed"]:
                self.scan(node["key"], scope)
            self.scan(node["value"], scope)
        elif kind == "LabeledStatement":
            self.scan(node["body"], scope)
        elif kind == "IfStatement":
            for part in ("consequent", "alternate"):
                branch = node[part]
                if branch is not None and unlabelled(branch)["type"] == "FunctionDeclaration":
                    node[part] = {"type": "BlockStatement", "body": [branch],
                                  "start": branch["start"], "end": branch["end"]}
            for part in ("test", "consequent", "alternate"):
                self.scan(node[part], scope)
        elif kind in ("BreakStatement", "ContinueStatement", "MetaProperty"):
            return
        elif kind == "AssignmentExpression":
            self.pattern(node["left"], scope, defines=node["end"])
            self.scan(node["right"], scope)
        elif kind == "UpdateExpression":
            self.pattern(node["argument"], scope)
        elif kind == "VariableDeclarator":
            self.pattern(node["id"], scope, write=node["init"] is not None,
                         defines=DECLARING)
            self.scan(node["init"], scope)
        elif kind == "BlockStatement" or kind == "StaticBlock":
            inner = Scope(node, scope)
            self.open_statements(node, node["body"], inner)
            for statement in node["body"]:
                self.scan(statement, inner)
        elif kind == "SwitchStatement":
            self.scan(node["discriminant"], scope)
            inner = Scope(node, scope)
            self.open_statements(node, [s for c in node["cases"] for s in c["consequent"]], inner)
            for case in node["cases"]:
                self.scan(case, inner)
        elif kind == "CatchClause":
            inner = Scope(node, scope)
            node["_scope"] = inner
            for name in pattern_names(node["param"]):
                inner.add(name, "catch", 0)
            self.pattern(node["param"], inner, write=False)
            self.scan(node["body"], inner)
        elif kind in ("ForStatement", "ForInStatement", "ForOfStatement"):
            self.for_loop(node, scope)
        else:
            for child in children(node):
                self.scan(child, scope)

    def for_loop(self, node, scope):
        inner = Scope(node, scope)
        node["_scope"] = inner
        head = node["init"] if node["type"] == "ForStatement" else node["left"]
        if head is not None and head["type"] == "VariableDeclaration":
            if head["kind"] != "var":
                self.declare(head, inner)
            if node["type"] == "ForStatement":
                self.scan(head, inner)
            else:
                self.pattern(head["declarations"][0]["id"], inner, defines=DECLARING)
        elif node["type"] == "ForStatement":
            self.scan(head, inner)
        else:
            self.pattern(head, inner, defines=head["end"])
        for part in ("right", "test", "update", "body"):
            if node.get(part) is not None:
                self.scan(node[part], inner)

    def find(self, name, scope):
        while scope is not None:
            if name in scope.names:
                return scope.names[name]
            if name in scope.leaked:
                return scope.leaked[name]
            if name == "arguments" and scope.function \
                    and scope.owner["type"] in ("FunctionDeclaration", "FunctionExpression"):
                return None
            scope = scope.parent
        return None

    def resolve(self):
        for node, scope, write, defines in self.references:
            if write and self.find(node["name"], scope) is None and node["name"] != "arguments":
                binding = self.root.add(node["name"], "implicit", NEVER)
                binding.assigned = True
        for node, scope, write, defines in self.references:
            binding = self.find(node["name"], scope)
            node["_binding"] = binding
            if binding is None:
                continue
            binding.assigned = binding.assigned or write
            position = node["start"]
            crossed = False
            while scope is not None and scope is not binding.scope:
                if scope.function:
                    crossed = True
                    if scope.hoisted_at is not None:
                        position = scope.hoisted_at
                scope = scope.parent
            binding.remote = binding.remote or write and crossed
            if defines and binding.kind == "implicit" and not crossed:
                binding.ready = min(binding.ready, defines)
            elif defines != DECLARING:
                binding.earliest = min(binding.earliest, position)


def private_name(name):
    return "_private_" + "".join(c if c.isascii() and c.isalnum() or c == "_" else f"u{ord(c):x}"
                                 for c in name)


def label(node):
    if node["type"] != "PrivateIdentifier":
        return node["name"]
    return node.get("_label") or private_name(node["name"])


def label_privates(tree):
    used = Counter()
    stack = [(tree, {})]
    while stack:
        node, visible = stack.pop()
        if node["type"] == "PrivateIdentifier":
            node["_label"] = visible.get(node["name"])
        elif node["type"] in CLASSES:
            keys = [m["key"]["name"] for m in node["body"]["body"]
                    if m["type"] != "StaticBlock" and m["key"]["type"] == "PrivateIdentifier"]
            visible = dict(visible)
            for name in dict.fromkeys(keys):
                used[name] += 1
                suffix = f"_{used[name]}" if used[name] > 1 else ""
                visible[name] = private_name(name) + suffix
        stack.extend((child, visible) for child in reversed(list(children(node))))


def reaches_super(node):
    stack = list(children(node))
    while stack:
        item = stack.pop()
        if item["type"] == "Super":
            return True
        if item["type"] not in CLASSES + ("FunctionExpression", "FunctionDeclaration"):
            stack.extend(children(item))
    return False


class Checkpoint:
    def __init__(self, builder):
        self.builder = builder
        self.mark = builder.program._next
        self.slots = len(builder.program.slots)
        self.depth = len(builder._scopes)
        self.length = len(builder.seq.items)
        self.names = [dict(s.names) for s in builder._scopes]

    def restore(self):
        builder = self.builder
        del builder._scopes[self.depth:]
        for scope, names in zip(builder._scopes, self.names):
            scope.names = names
        del builder.seq.items[self.length:]
        program = builder.program
        for nid in [n for n in program.nodes if n > self.mark]:
            del program.nodes[nid]
        del program.slots[self.slots:]
        builder._bound = {n for n in builder._bound if n <= self.mark}
        builder._listed = {n for n in builder._listed if n <= self.mark}


def held(key):
    return {"type": HELD, "key": key}


def key_name(node):
    if node["computed"] and node["key"]["type"] != "Literal":
        return None
    key = node["key"]
    if key["type"] in ("Identifier", "PrivateIdentifier"):
        return label(key)
    if key["type"] == "Literal" and not key.get("regex"):
        value = key["value"]
        if key.get("bigint"):
            return str(key["bigint"])
        if isinstance(value, float):
            return key["raw"]
        return value if isinstance(value, str) else json.dumps(value)
    return None


class Translator:
    def __init__(self, tree, source):
        self.tree = tree
        self.units = source.encode("utf-16-le", "surrogatepass")
        self.b = Builder("js")
        self.stats = Stats()
        self.targets = []
        self.super_hook = None
        self.this_class = None
        self.used_keys = Counter()
        self.name_bindings(tree)

    def name_bindings(self, tree):
        Resolver(tree)
        label_privates(tree)
        seen = set()
        for node in walk(tree):
            for scope in (node.get("_scope"), getattr(node.get("_binding"), "scope", None),
                          getattr(node.get("_self"), "scope", None)):
                if scope is None or id(scope) in seen:
                    continue
                seen.add(id(scope))
                for binding in scope.names.values():
                    self.used_keys[binding.name] += 1
                    count = self.used_keys[binding.name]
                    if count > 1:
                        binding.key = f"{binding.name}%{count}"

    def run(self):
        self.hoist(self.tree["_scope"])
        self.statements(self.tree["body"])
        self.b.program.prune()
        if not self.b.program.root.items:
            raise TranslationError("empty program")
        return self.b.finish()

    def source_of(self, node):
        return self.units[node["start"] * 2:node["end"] * 2].decode("utf-16-le", "surrogatepass")

    def opaque_text(self, node):
        edits = []
        for item in walk(node):
            kind = item["type"]
            if kind == "CallExpression":
                text = self.harness_text(self.harness_name(item))
                if text is not None:
                    edits.append((item["callee"], text))
            elif kind == "BinaryExpression" and item["left"]["type"] == "PrivateIdentifier":
                edits.append((item["left"], json.dumps(label(item["left"]))))
            elif kind == "PrivateIdentifier":
                edits.append((item, label(item)))
            elif kind == "Identifier" and "_binding" in item and item["_binding"] is None:
                if item["name"] in HARNESS_NUMBERS:
                    edits.append((item, str(HARNESS_NUMBERS[item["name"]])))
                elif item["name"] in HARNESS_ERRORS:
                    edits.append((item, "Error"))
        parts = []
        position = node["start"]
        for item, text in sorted(edits, key=lambda e: (e[0]["start"], e[1][:1] != '"')):
            if item["start"] >= position:
                parts += [self.source_of({"start": position, "end": item["start"]}), text]
                position = item["end"]
        return "".join(parts) + self.source_of({"start": position, "end": node["end"]})

    def harness_text(self, name):
        if name is None:
            return None
        if name in EXPECTED_FIRST or name in ACTUAL_FIRST or name in TRUTHY:
            return "__assert"
        if name in THROWING:
            return RUN_TEXT % THROWING[name]
        if name in RUNNING:
            return RUN_TEXT % 0
        dropped = name in DROPPED or name in FALSY or name in DIFFERENT \
            or name in AGAINST_CONSTANT or name in FAILING or name.startswith("verify")
        return IGNORE_TEXT if dropped else None

    def null(self):
        return self.b.special("NULL")

    def is_null(self, nid):
        return self.b.data("BinaryOp", (nid, self.null()), op="eq")

    def this(self):
        return self.b.data("VarRef", scope="self", name="this")

    def globally(self, name):
        return self.b.data("VarRef", scope="global", name=name)

    def keep(self, nid):
        name = self.b.temp()
        self.b.bind(name, nid)
        return name

    def opaque(self, node, is_expr=True, text=None):
        self.stats.opaque[node["type"]] += 1
        inner = {id(n) for n in walk(node)}
        names = {}
        for item in walk(node):
            binding = item.get("_binding")
            if item["type"] != "Identifier" or binding is None \
                    or id(binding.scope.owner) in inner or binding.name in names:
                continue
            names[binding.name] = self.read(binding)
        text = self.opaque_text(node) if text is None else text
        if is_expr and node["type"] in CLASSES + FUNCTIONS + ("ObjectExpression",):
            text = f"({text})"
        nid = self.b.data("Opaque", list(names.values()), lang="js", names=list(names),
                          text=text, is_expr=is_expr)
        return nid if is_expr else self.b.emit(nid)

    def read(self, binding):
        if binding.direct:
            return binding.nid
        found = self.b.lookup(binding.key)
        if found is None:
            self.initialise(binding)
            found = self.b.lookup(binding.key)
        return found

    def initialise(self, binding):
        if binding.name in BUILTIN_NAMES and binding.scope.parent is None:
            self.b.bind(binding.key, self.globally(binding.name))
        else:
            self.b.declare(binding.key)

    def hoist(self, scope):
        for node in scope.functions:
            nid = self.b.control("Func", name=node["id"]["name"],
                                 **{"async": node["async"], "generator": node["generator"]})
            node["_nid"] = nid
            if node["_binding"].fixed:
                node["_binding"].nid = nid
                self.b.declare_func(node["_binding"].key, nid)
        for node in scope.classes:
            binding = node["_binding"]
            if binding.fixed and self.class_is_regular(node):
                node["_nid"] = binding.nid = self.class_node(node, node["id"]["name"])
                self.b.declare_class(binding.key, binding.nid)
        for binding in scope.names.values():
            if not binding.direct and binding.kind != "param" \
                    and binding.earliest < binding.ready:
                self.initialise(binding)
        for node in scope.functions:
            self.declared_function(node)
            if not node["_binding"].direct:
                self.b.bind(node["_binding"].key, node["_nid"])

    def declared_function(self, node):
        nid = node["_nid"]
        checkpoint = Checkpoint(self.b)
        saved = self.targets, self.super_hook, self.this_class
        try:
            self.function(nid, node)
        except RecursionError:
            raise
        except Exception as error:
            self.record(error)
            checkpoint.restore()
            self.targets, self.super_hook, self.this_class = saved
            with self.b.body(nid, isolated=False):
                name = self.b.temp()
                self.b.param(nid, name, role="rest")
                rest = self.b.data("Spread", (self.b.lookup(name),))
                self.b.jump("Return", (self.call_value(self.opaque(node), [rest]),))

    def record(self, error):
        if not isinstance(error, Unsupported):
            self.stats.failures[f"{type(error).__name__}: {error}"[:120]] += 1

    def statements(self, nodes):
        for node in nodes:
            self.statement(node)

    def statement(self, node):
        lower = getattr(self, f"st_{node['type']}", None)
        if lower is None:
            self.opaque(node, is_expr=False)
            return
        checkpoint = Checkpoint(self.b)
        saved = list(self.targets), self.super_hook, self.this_class
        try:
            lower(node)
        except RecursionError:
            raise
        except Exception as error:
            self.record(error)
            checkpoint.restore()
            self.targets, self.super_hook, self.this_class = saved
            self.give_up(node)

    def give_up(self, node):
        if node["type"] == "ClassDeclaration" and node.get("_nid") is not None:
            with self.b.body(node["_nid"], isolated=False):
                pass
        self.opaque(node, is_expr=False)

    def st_EmptyStatement(self, node):
        return

    st_DebuggerStatement = st_EmptyStatement
    st_FunctionDeclaration = st_EmptyStatement

    def st_ExpressionStatement(self, node):
        self.effect(node["expression"])

    def st_BlockStatement(self, node):
        self.hoist(node["_scope"])
        self.statements(node["body"])

    def st_VariableDeclaration(self, node):
        for item in node["declarations"]:
            target = item["id"]
            if target["type"] != "Identifier":
                self.destructure(target, self.keep(self.expr(item["init"])))
                continue
            binding = target["_binding"]
            if item["init"] is not None:
                value = self.expr(item["init"], target["name"])
                if binding.direct:
                    raise Unsupported("initialised function binding")
                self.b.bind(binding.key, value)
            elif not binding.direct and (node["kind"] != "var"
                                         or self.b.lookup(binding.key) is None):
                self.b.declare(binding.key)

    def st_ClassDeclaration(self, node):
        binding = node["_binding"]
        if binding.direct:
            self.class_body(binding.nid, node)
        elif self.class_is_regular(node):
            nid = self.class_node(node, node["id"]["name"])
            self.class_body(nid, node)
            self.b.bind(binding.key, nid)
        else:
            self.b.bind(binding.key, self.opaque(node))

    def st_ReturnStatement(self, node):
        value = node["argument"]
        self.b.jump("Return", () if value is None else (self.expr(value),))

    def st_ThrowStatement(self, node):
        self.b.jump("Throw", (self.expr(node["argument"]),))

    def st_IfStatement(self, node):
        head = self.b.control("If", (self.expr(node["test"]),))
        with self.b.body(head):
            self.statement(node["consequent"])
        other = node["alternate"]
        while other is not None and other["type"] == "IfStatement" \
                and not self.lists(other["test"]):
            middle = self.b.control("ElseIf", (), (head,))
            with self.b.body(middle):
                with self.b.body(middle, role="cond"):
                    test = self.expr(other["test"])
                self.b.set_operands(middle, (test,))
                self.statement(other["consequent"])
            other = other["alternate"]
        if other is not None:
            with self.b.body(self.b.control("Else", (), (head,))):
                self.statement(other)

    @contextmanager
    def target(self, kind, labels=()):
        self.targets.append((kind, tuple(labels)))
        yield
        self.targets.pop()

    def condition(self, head, test):
        if test is None:
            return
        with self.b.body(head, role="cond"):
            nid = self.expr(test)
        self.b.set_operands(head, (nid,))

    def st_WhileStatement(self, node, labels=()):
        head = self.b.control("While")
        with self.b.body(head), self.target("loop", labels):
            self.condition(head, node["test"])
            self.statement(node["body"])

    def st_DoWhileStatement(self, node, labels=()):
        head = self.b.control("DoWhile")
        with self.b.body(head), self.target("loop", labels):
            self.statement(node["body"])
            self.condition(head, node["test"])

    def st_ForStatement(self, node, labels=()):
        self.hoist(node["_scope"])
        head = self.b.control("For")
        with self.b.body(head), self.target("loop", labels):
            if node["init"] is not None:
                with self.b.body(head, role="init"):
                    if node["init"]["type"] == "VariableDeclaration":
                        self.st_VariableDeclaration(node["init"])
                    else:
                        self.effect(node["init"])
            self.condition(head, node["test"])
            if node["update"] is not None:
                with self.b.body(head, role="step"):
                    self.effect(node["update"])
            self.statement(node["body"])

    def for_each(self, node, labels, role):
        if node.get("await"):
            raise Unsupported("for await")
        self.hoist(node["_scope"])
        head = self.b.control("ForEach", (self.expr(node["right"]),))
        left = node["left"]
        if left["type"] == "VariableDeclaration":
            left = left["declarations"][0]["id"]
        with self.b.body(head), self.target("loop", labels):
            if left["type"] == "Identifier":
                if left["_binding"] is None:
                    raise Unsupported("loop over a reserved name")
                self.b.param(head, left["_binding"].key, role=role)
            else:
                name = self.b.temp()
                self.b.param(head, name, role=role)
                self.store(left, name)
            self.statement(node["body"])

    def st_ForOfStatement(self, node, labels=()):
        self.for_each(node, labels, "value")

    def st_ForInStatement(self, node, labels=()):
        self.for_each(node, labels, "key")

    def st_SwitchStatement(self, node, labels=()):
        subject = self.expr(node["discriminant"])
        self.hoist(node["_scope"])
        head = self.b.control("Switch", (subject,))
        with self.b.body(head), self.target("switch", labels):
            for case in node["cases"]:
                if case["test"] is None:
                    entry = self.b.control("Default", (), (head,))
                else:
                    entry = self.b.control("Case", (self.expr(case["test"]),), (head,))
                with self.b.body(entry):
                    self.statements(case["consequent"])

    def st_LabeledStatement(self, node):
        labels = []
        while node["type"] == "LabeledStatement":
            labels.append(node["label"]["name"])
            node = node["body"]
        if node["type"] in LOOPS or node["type"] == "SwitchStatement":
            getattr(self, f"st_{node['type']}")(node, labels)
            return
        if not any(n["type"] == "BreakStatement" and n["label"] is not None
                   and n["label"]["name"] in labels for n in walk(node, into_functions=False)):
            self.statement(node)
            return
        head = self.b.control("DoWhile")
        with self.b.body(head), self.target("block", labels):
            self.statement(node)
            with self.b.body(head, role="cond"):
                test = self.b.literal(False)
            self.b.set_operands(head, (test,))

    def leave(self, node, word):
        label = node["label"]["name"] if node["label"] else None
        wanted = ("loop",) if word == "continue" else ("loop", "switch")
        for level, (kind, labels) in enumerate(reversed(self.targets), 1):
            if label is not None and label in labels:
                self.b.jump("LabeledJump", jump=word, level=level)
                return
            if label is None and kind in wanted:
                self.b.jump("Break" if word == "break" else "Continue", level=level)
                return
        raise Unsupported("jump without a target")

    def st_BreakStatement(self, node):
        self.leave(node, "break")

    def st_ContinueStatement(self, node):
        self.leave(node, "continue")

    def st_TryStatement(self, node):
        head = self.b.control("Try")
        with self.b.body(head):
            self.statement(node["block"])
        handler = node["handler"]
        if handler is not None:
            caught = self.b.control("Catch", (), (head,))
            with self.b.body(caught):
                param = handler["param"]
                if param is not None and param["type"] == "Identifier":
                    self.b.param(caught, param["_binding"].key, role="exception")
                elif param is not None:
                    name = self.b.temp()
                    self.b.param(caught, name, role="exception")
                    self.destructure(param, name)
                self.statement(handler["body"])
        if node["finalizer"] is not None:
            with self.b.body(self.b.control("Finally", (), (head,))):
                self.statement(node["finalizer"])

    def effect(self, node):
        kind = node["type"]
        if kind == "SequenceExpression":
            for item in node["expressions"]:
                self.effect(item)
        elif kind == "ConditionalExpression":
            head = self.b.control("If", (self.expr(node["test"]),))
            with self.b.body(head):
                self.effect(node["consequent"])
            with self.b.body(self.b.control("Else", (), (head,))):
                self.effect(node["alternate"])
        elif kind == "LogicalExpression":
            test = self.expr(node["left"])
            if node["operator"] == "||":
                test = self.b.data("UnaryOp", (test,), op="not")
            elif node["operator"] == "??":
                test = self.is_null(test)
            with self.b.body(self.b.control("If", (test,))):
                self.effect(node["right"])
        elif kind == "UpdateExpression":
            self.list_node(self.update(node, discard=True))
        else:
            self.list_node(self.expr(node))

    def list_node(self, nid):
        node = self.b.node(nid)
        if node.CATEGORY == "data" and node.KIND != "Literal":
            self.b.emit(nid)

    def memo(self, node, name, compute):
        if name not in node:
            node[name] = compute(node)
        return node[name]

    def eager(self, node):
        return node["type"] == HELD or self.memo(node, "_eager", self._eager)

    def _eager(self, node):
        kind = node["type"]
        if kind in ("Literal", "Identifier", "ThisExpression") or kind in FUNCTIONS:
            return True
        if kind == "UnaryExpression":
            return node["operator"] in UNARY_OPS and self.eager(node["argument"]) \
                or node["operator"] == "typeof" and self.eager(node["argument"])
        if kind == "BinaryExpression":
            return node["operator"] in BINARY_OPS and node["left"]["type"] != "PrivateIdentifier" \
                and self.eager(node["left"]) and self.eager(node["right"])
        if kind == "LogicalExpression":
            return self.eager(node["left"]) and self.eager(node["right"])
        if kind == "ConditionalExpression":
            return all(self.eager(node[p]) for p in ("test", "consequent", "alternate"))
        if kind == "TemplateLiteral":
            return all(self.eager(e) for e in node["expressions"])
        if kind == "ArrayExpression":
            return all(e is not None and e["type"] != "SpreadElement" and self.eager(e)
                       for e in node["elements"])
        if kind == "ObjectExpression":
            return self.plain_object(node) and all(
                self.eager(p["value"]) and (not p["computed"] or self.eager(p["key"]))
                for p in node["properties"])
        return False

    def lists(self, node):
        return node["type"] != HELD and self.memo(node, "_lists", self._lists)

    def _lists(self, node):
        kind = node["type"]
        if kind in FUNCTIONS:
            return False
        if kind in CLASSES:
            return True
        if kind in ("SequenceExpression", "ChainExpression"):
            return True
        if kind == "AssignmentExpression" and (
                node["left"]["type"] != "MemberExpression"
                or node["operator"][:-1] in LOGICAL_OPS or self.lists(node["right"])):
            return True
        if kind == "UpdateExpression" and node["argument"]["type"] != "Identifier":
            return True
        if kind == "UnaryExpression" and node["operator"] == "void":
            return True
        if kind == "LogicalExpression" and not self.eager(node["right"]):
            return True
        if kind == "ConditionalExpression" and not self.eager(node):
            return True
        if kind == "ObjectExpression" and not self.plain_object(node):
            return True
        if kind == "ArrayExpression" and None in node["elements"]:
            return True
        if kind == "CallExpression" and (
                node["callee"].get("computed") or node["callee"]["type"] == "Super"
                or self.harness_text(self.harness_name(node)) not in (None, "__assert")):
            return True
        return any(self.lists(child) for child in children(node))

    def writes(self, node):
        return () if node["type"] == HELD else self.memo(node, "_writes", self._writes)

    def _writes(self, node):
        found = set()
        for item in walk(node, into_functions=False):
            target = item.get("left") if item["type"] == "AssignmentExpression" \
                else item.get("argument") if item["type"] == "UpdateExpression" else None
            if target is not None:
                found.update(id(n["_binding"]) for n in walk(target, into_functions=False)
                             if n["type"] == "Identifier" and n.get("_binding") is not None)
        return found

    def calls(self, node):
        return node["type"] != HELD and self.memo(node, "_calls", lambda n: any(
            item["type"] in ("CallExpression", "NewExpression", "TaggedTemplateExpression")
            for item in walk(n, into_functions=False)))

    def pin(self, nid, node, later):
        if not later:
            return nid
        if nid in self.b._bound:
            target = node["left"] if node["type"] == "AssignmentExpression" else node
            binding = target.get("_binding")
            if binding is not None and any(
                    id(binding) in self.writes(n) or binding.remote and self.calls(n)
                    for n in later):
                return self.b.lookup(self.keep(nid))
            return nid
        if any(self.lists(n) for n in later):
            self.list_node(nid)
        return nid

    def values(self, nodes):
        found = []
        for index, node in enumerate(nodes):
            later = nodes[index + 1:]
            if node["type"] == "SpreadElement":
                inner = self.pin(self.expr(node["argument"]), node["argument"], later)
                found.append(self.b.data("Spread", (inner,)))
            else:
                found.append(self.pin(self.expr(node), node, later))
        return found

    def expr(self, node, name=None):
        kind = node["type"]
        if kind in CLASSES or kind in FUNCTIONS:
            return self.class_value(node, name) if kind in CLASSES else self.closure(node)
        lower = getattr(self, f"ex_{kind}", None)
        return self.opaque(node) if lower is None else lower(node)

    def ex_HeldValue(self, node):
        return self.b.lookup(node["key"])

    def ex_ParenthesizedExpression(self, node):
        return self.expr(node["expression"])

    def ex_Literal(self, node):
        if node.get("regex"):
            return self.b.data("RegexLit", pattern=node["regex"]["pattern"],
                               flags=node["regex"]["flags"])
        if node.get("bigint") is not None:
            return self.b.data("Literal", type="bigint", value=int(node["bigint"], 0))
        value = node["value"]
        if value is None and node["raw"] != "null":
            return self.b.special("INF")
        if isinstance(value, int) and not isinstance(value, bool) and abs(value) > SAFE_INTEGER:
            value = float(value)
        return self.b.literal(value)

    def special_name(self, node):
        if node["type"] != "Identifier" or node["name"] not in SPECIAL_NAMES:
            return None
        binding = node.get("_binding")
        return SPECIAL_NAMES[node["name"]] \
            if binding is None or binding.scope.parent is None else None

    def ex_Identifier(self, node):
        token = self.special_name(node)
        if token is not None:
            return self.b.special(token)
        binding = node.get("_binding")
        if binding is None:
            return self.harness_value(node["name"])
        if binding.kind == "function" and binding.fixed and not binding.direct:
            return self.globally(node["name"])
        return self.read(binding)

    def harness_value(self, name):
        if name in HARNESS_NUMBERS:
            return self.b.literal(HARNESS_NUMBERS[name])
        if name in HARNESS_ERRORS:
            return self.globally("Error")
        if name in HARNESS_OBJECTS:
            return self.b.data("MapLit")
        if name in PRINTERS:
            return self.b.data("PropGet", (self.globally("console"),), name="log")
        if name in COLLECTORS:
            return self.globally("gc")
        if name in DROPPED or name in ANSWERS or name in SAME_VALUE \
                or self.harness_text(name) is not None:
            return self.null()
        return self.globally(name)

    def ex_ThisExpression(self, node):
        return self.this() if self.this_class is None else self.this_class

    def ex_TemplateLiteral(self, node):
        texts = [q["value"]["cooked"] or "" for q in node["quasis"]]
        if len(texts) == 1:
            return self.b.literal(texts[0])
        parts = []
        for index, text in enumerate(texts):
            if index:
                parts.append(None)
            if text:
                parts.append(text)
        return self.b.data("StrInterp", self.values(node["expressions"]), parts=parts)

    def ex_SequenceExpression(self, node):
        for item in node["expressions"][:-1]:
            self.effect(item)
        return self.expr(node["expressions"][-1])

    def ex_ArrayExpression(self, node):
        elements = node["elements"]
        present = [e for e in elements if e is not None]
        values = iter(self.values(present))
        array = self.b.data("ArrayLit", [self.null() if e is None else next(values)
                                         for e in elements])
        holes = [i for i, e in enumerate(elements) if e is None]
        if not holes or len(holes) > MAX_HOLES \
                or any(e["type"] == "SpreadElement" for e in present):
            return array
        name = self.keep(array)
        for index in holes:
            self.b.emit(self.b.data("Unset", (self.b.lookup(name), self.b.literal(index))))
        return self.b.lookup(name)

    def plain_object(self, node):
        return self.memo(node, "_plain", lambda n: all(
            p["type"] == "Property" and p["kind"] == "init"
            and (key_name(p) != "__proto__" or p["shorthand"] or p["method"] or p["computed"])
            for p in n["properties"]))

    def property_key(self, node):
        if node["computed"]:
            return node["key"]
        if node["key"]["type"] == "Identifier":
            return {"type": "Literal", "value": node["key"]["name"], "raw": ""}
        return node["key"]

    def ex_ObjectExpression(self, node):
        if self.uses_super(node):
            return self.opaque(node)
        if self.plain_object(node):
            parts = [part for p in node["properties"] for part in (self.property_key(p), p["value"])]
            return self.b.data("MapLit", self.values(parts))
        name = self.keep(self.b.data("MapLit"))
        for item in node["properties"]:
            self.add_property(name, item)
        return self.b.lookup(name)

    def on_object(self, method, args):
        return self.b.emit(self.b.data("MethodCall", [self.globally("Object")] + args, name=method))

    def add_property(self, name, item):
        if item["type"] == "SpreadElement":
            value = self.expr(item["argument"])
            self.on_object("assign", [self.b.lookup(name), value])
        elif item["kind"] != "init":
            key = self.expr(self.property_key(item))
            accessor = self.expr(item["value"])
            shape = self.b.data("MapLit", (
                self.b.literal(item["kind"]), accessor,
                self.b.literal("configurable"), self.b.literal(True),
                self.b.literal("enumerable"), self.b.literal(True)))
            self.on_object("defineProperty", [self.b.lookup(name), key, shape])
        elif key_name(item) == "__proto__" and not item["computed"] and not item["shorthand"] \
                and not item["method"]:
            value = self.expr(item["value"])
            self.b.emit(self.b.data("PropSet", (self.b.lookup(name), value), name="__proto__"))
        else:
            key, value = self.stored(self.property_key(item), item["value"])
            self.b.emit(self.b.data("IndexStore", (self.b.lookup(name), value, key)))

    def stored(self, key_node, value_node):
        keys, value = self.ordered_store([key_node], value_node)
        return keys[0], value

    def ordered_store(self, key_nodes, value_node):
        found = self.values(key_nodes + [value_node])
        keys, value = found[:-1], found[-1]
        for nid, node in zip(keys, key_nodes):
            plain = node["type"] in ("Literal", "Identifier", HELD)
            if not self.eager(node) or not plain and not self.eager(value_node):
                self.list_node(nid)
        return keys, value

    def uses_super(self, node):
        stack = [p["value"] for p in node["properties"] if p["type"] == "Property"]
        while stack:
            item = stack.pop()
            if item["type"] == "Super":
                return True
            if item["type"] not in CLASSES:
                stack.extend(children(item))
        return False

    def ex_UnaryExpression(self, node):
        operator, argument = node["operator"], node["argument"]
        if operator == "typeof":
            return self.b.data("TypeOf", (self.expr(argument),))
        if operator == "void":
            self.effect(argument)
            return self.null()
        if operator == "delete":
            return self.delete(node)
        if operator == "-":
            if argument["type"] == "Literal" and argument.get("bigint") is not None:
                return self.b.data("Literal", type="bigint", value=-int(argument["bigint"], 0))
            if argument["type"] == "Literal" and isinstance(argument["value"], (int, float)) \
                    and not isinstance(argument["value"], bool):
                value = argument["value"]
                exact = isinstance(value, int) and value != 0 and value <= SAFE_INTEGER
                return self.b.literal(-value if exact else -float(value))
            if self.special_name(argument) == "INF":
                return self.b.special("NEG_INF")
        return self.b.data("UnaryOp", (self.expr(argument),), op=UNARY_OPS[operator])

    def delete(self, node):
        target = node["argument"]
        if target["type"] != "MemberExpression" or self.odd_member(target):
            return self.opaque(node)
        if target["computed"]:
            return self.b.data("Unset", self.values([target["object"], target["property"]]))
        return self.b.data("Unset", (self.expr(target["object"]),),
                           name=label(target["property"]))

    def stringy(self, node):
        kind = node["type"]
        if kind == "Literal":
            return isinstance(node["value"], str) and not node.get("bigint")
        if kind == "BinaryExpression" and node["operator"] == "+":
            return self.memo(node, "_stringy", lambda n: self.stringy(n["left"])
                             or self.stringy(n["right"]))
        return kind == "TemplateLiteral" \
            or kind == "UnaryExpression" and node["operator"] == "typeof"

    def ex_BinaryExpression(self, node):
        operator = node["operator"]
        if node["left"]["type"] == "PrivateIdentifier":
            owner = self.expr(node["right"])
            return self.b.data("MethodCall", (self.globally("Reflect"), owner,
                                              self.b.literal(label(node["left"]))), name="has")
        left, right = self.values([node["left"], node["right"]])
        if operator == "instanceof":
            return self.b.call("__instanceof", (left, right))
        if operator == "in":
            if not self.eager(node["left"]) and not self.eager(node["right"]):
                self.list_node(left)
            return self.b.data("MethodCall", (self.globally("Reflect"), right, left), name="has")
        op = "concat" if operator == "+" and self.stringy(node) else BINARY_OPS[operator]
        return self.b.data("BinaryOp", (left, right), op=op)

    def ex_LogicalExpression(self, node):
        op = LOGICAL_OPS[node["operator"]]
        if self.eager(node["right"]):
            return self.b.data("BinaryOp", self.values([node["left"], node["right"]]), op=op)
        return self.b.short_circuit(op, self.expr(node["left"]), lambda: self.expr(node["right"]))

    def ex_ConditionalExpression(self, node):
        parts = [node["test"], node["consequent"], node["alternate"]]
        if self.eager(parts[1]) and self.eager(parts[2]):
            return self.b.data("Ternary", self.values(parts))
        return self.b.select(self.expr(parts[0]), lambda: self.expr(parts[1]),
                             lambda: self.expr(parts[2]))

    def ex_MetaProperty(self, node):
        return self.globally(f"{node['meta']['name']}.{node['property']['name']}")

    def ex_AwaitExpression(self, node):
        return self.b.data("Await", (self.expr(node["argument"]),))

    def ex_YieldExpression(self, node):
        value = () if node["argument"] is None else (self.expr(node["argument"]),)
        return self.b.data("GenYield", value, delegate=node["delegate"])

    def odd_member(self, node):
        return node["object"]["type"] == "Super"

    def static_member(self, node):
        target = node["object"]
        binding = target.get("_binding") if target["type"] == "Identifier" else None
        if binding is None or not binding.direct or binding.kind != "class" or node["computed"]:
            return False
        return label(node["property"]) in binding.statics

    def ex_MemberExpression(self, node):
        if self.odd_member(node):
            return self.opaque(node)
        if node["computed"]:
            return self.b.data("Index", self.values([node["object"], node["property"]]))
        member = "static" if self.static_member(node) else "instance"
        return self.b.data("PropGet", (self.expr(node["object"]),),
                           name=label(node["property"]), member=member)

    def ex_ChainExpression(self, node):
        spine = [node["expression"]]
        while spine[-1]["type"] in ("MemberExpression", "CallExpression"):
            spine.append(spine[-1]["object" if spine[-1]["type"] == "MemberExpression"
                                   else "callee"])
        optional = [i for i, item in enumerate(spine) if item.get("optional")]
        if not optional:
            return self.expr(node["expression"])
        if any(item["type"] == "MemberExpression" and self.odd_member(item) for item in spine):
            return self.opaque(node)
        first = spine[0]
        named = spine[optional[0]]["type"] == "MemberExpression" \
            and not spine[optional[0]]["computed"]
        if optional == [0] and named:
            return self.b.data("PropGet", (self.expr(first["object"]),),
                               name=label(first["property"]), safe=True)
        if optional == [1] and named and first["type"] == "CallExpression":
            receiver = first["callee"]["object"]
            return self.b.data("MethodCall", self.values([receiver] + first["arguments"]),
                               name=label(first["callee"]["property"]), safe=True)
        depth = optional[-1]
        link = dict(spine[depth], optional=False)
        if link["type"] == "MemberExpression":
            link["object"] = held(self.keep(self.expr(link["object"])))
            tested = self.expr(link["object"])
        elif link["callee"]["type"] == "MemberExpression":
            owner = held(self.keep(self.expr(link["callee"]["object"])))
            link["callee"] = dict(link["callee"], object=owner)
            tested = self.expr(link["callee"])
        else:
            link["callee"] = held(self.keep(self.expr(link["callee"])))
            tested = self.expr(link["callee"])
        for item in reversed(spine[:depth]):
            side = "object" if item["type"] == "MemberExpression" else "callee"
            link = dict(item, **{side: link})
        rest = {"type": "ChainExpression", "expression": link}
        return self.b.select(self.is_null(tested), self.null, lambda: self.expr(rest))

    def ex_AssignmentExpression(self, node):
        left, right, operator = node["left"], node["right"], node["operator"][:-1]
        if left["type"] in PATTERNS:
            name = self.keep(self.expr(right))
            self.destructure(left, name)
            return self.b.lookup(name)
        if left["type"] == "MemberExpression":
            return self.opaque(node) if self.odd_member(left) \
                else self.assign_member(left, right, operator)
        binding = left["_binding"]
        if binding is None:
            return self.opaque(node)
        if binding.kind == "self":
            return self.expr(right)
        if not operator:
            self.b.bind(binding.key, self.expr(right, left["name"]))
        elif operator in LOGICAL_OPS and not self.eager(right):
            def assign():
                self.b.bind(binding.key, self.expr(right))
                return self.b.lookup(binding.key)

            return self.b.short_circuit(LOGICAL_OPS[operator], self.read(binding), assign)
        else:
            previous = self.pin(self.read(binding), left, [right])
            value = self.expr(right)
            self.b.bind(binding.key, self.b.data("Assign", (value, previous),
                                                 op=self.compound(operator, right)))
        return self.b.lookup(binding.key)

    def compound(self, operator, right):
        if operator == "+" and self.stringy(right):
            return "concat"
        return LOGICAL_OPS.get(operator) or BINARY_OPS[operator]

    def assign_member(self, left, right, operator):
        if operator in LOGICAL_OPS and not self.eager(right):
            place = dict(left, object=held(self.keep(self.expr(left["object"]))))
            if left["computed"]:
                place["property"] = held(self.keep(self.expr(left["property"])))
            return self.b.short_circuit(LOGICAL_OPS[operator], self.expr(place),
                                        lambda: self.assign_member(place, right, ""))
        op = self.compound(operator, right) if operator else None
        if not left["computed"]:
            member = "static" if self.static_member(left) else "instance"
            target, value = self.values([left["object"], right])
            return self.b.data("PropSet", (target, value), name=label(left["property"]),
                               member=member, op=op)
        keys = []
        base = left
        while base["type"] == "MemberExpression" and base["computed"] \
                and not self.odd_member(base):
            keys.insert(0, base["property"])
            base = base["object"]
        target = self.pin(self.expr(base), base, keys + [right])
        keys, value = self.ordered_store(keys, right)
        return self.b.data("IndexStore", [target, value] + keys, op=op)

    def ex_UpdateExpression(self, node):
        return self.update(node, discard=False)

    def update(self, node, discard):
        target = node["argument"]
        step = {"type": "Literal", "value": 1, "raw": "1"}
        operator = node["operator"][0]
        if target["type"] == "Identifier":
            if target["_binding"] is None or target["_binding"].kind == "self":
                return self.opaque(node)
            op = ("pre" if node["prefix"] else "post") + ("_inc" if operator == "+" else "_dec")
            return self.b.data("UpdateOp", (self.read(target["_binding"]),), op=op)
        if self.odd_member(target):
            return self.opaque(node)
        if node["prefix"] or discard:
            return self.assign_member(target, step, operator)
        place = dict(target, object=held(self.keep(self.expr(target["object"]))))
        if target["computed"]:
            place["property"] = held(self.keep(self.expr(target["property"])))
        old = self.keep(self.expr(place))
        changed = self.b.data("BinaryOp", (self.b.lookup(old), self.b.literal(1)),
                              op=BINARY_OPS[operator])
        self.b.emit(self.assign_member(place, held(self.keep(changed)), ""))
        return self.b.lookup(old)

    def store(self, target, name):
        if target["type"] in PATTERNS:
            self.destructure(target, name)
        elif target["type"] == "Identifier":
            self.b.bind(target["_binding"].key, self.b.lookup(name))
        else:
            self.effect({"type": "AssignmentExpression", "operator": "=", "left": target,
                         "right": held(name), "start": target["start"], "end": target["end"]})

    def fill_default(self, name, node):
        with self.b.body(self.b.control("If", (self.is_null(self.b.lookup(name)),))):
            self.b.bind(name, self.expr(node))

    def destructure(self, pattern, source):
        after = []

        def place(target):
            default = None
            if target is not None and target["type"] == "AssignmentPattern":
                target, default = target["left"], target["right"]
            if target is not None and target["type"] == "Identifier":
                if target["_binding"] is None:
                    raise Unsupported("destructuring into a reserved name")
                name = target["_binding"].key
                self.read(target["_binding"])
                target = None
            else:
                name = self.b.temp()
                self.b.declare(name)
            after.append((name, target, default))
            return name

        keys = []
        names = []
        rest = False
        if pattern["type"] == "ArrayPattern":
            elements = pattern["elements"]
            rest = bool(elements) and elements[-1] is not None \
                and elements[-1]["type"] == "RestElement"
            for index, item in enumerate(elements):
                if item is None and not rest and index < len(elements) - 1:
                    continue
                if item is not None and item["type"] == "RestElement":
                    names.append(place(item["argument"]))
                else:
                    keys.append(index)
                    names.append(place(item))
        elif len(pattern["properties"]) == 1 \
                and pattern["properties"][0]["type"] == "RestElement":
            name = place(pattern["properties"][0]["argument"])
            copied = self.b.data("MethodCall", (self.globally("Object"), self.b.data("MapLit"),
                                                self.b.lookup(source)), name="assign")
            self.b.bind(name, copied)
        else:
            properties = pattern["properties"]
            rest = bool(properties) and properties[-1]["type"] == "RestElement"
            for item in properties:
                if item["type"] == "RestElement":
                    names.append(place(item["argument"]))
                    continue
                key = key_name(item)
                if key is not None:
                    keys.append(key)
                    names.append(place(item["value"]))
                    continue
                if rest:
                    raise Unsupported("computed key next to a rest pattern")
                name = self.b.temp()
                self.b.bind(name, self.b.data("Index", (self.b.lookup(source),
                                                        self.expr(item["key"]))))
                target, default = item["value"], None
                if target["type"] == "AssignmentPattern":
                    target, default = target["left"], target["right"]
                after.append((name, target, default))
        if keys or pattern["type"] == "ArrayPattern":
            operands = [self.b.lookup(n) for n in [source] + names]
            self.b.emit(self.b.data("Destructure", operands, keys=keys, rest=rest))
        for name, target, default in after:
            if default is not None:
                self.fill_default(name, default)
            if target is not None:
                self.store(target, name)

    def closure(self, node):
        nid = self.b.control("Closure", arrow=node["type"] == "ArrowFunctionExpression",
                             **{"async": node["async"], "generator": node["generator"]})
        binding = node.get("_self")
        if binding is None or binding.earliest == NEVER:
            self.function(nid, node)
            return nid
        self.b.declare(binding.key)
        self.function(nid, node)
        self.b.bind(binding.key, nid)
        return self.b.lookup(binding.key)

    def constant(self, node):
        kind = node["type"]
        if kind == "Literal":
            return True
        if kind == "Identifier":
            return self.special_name(node) is not None
        if kind == "UnaryExpression":
            return node["operator"] in UNARY_OPS and self.constant(node["argument"])
        if kind == "BinaryExpression":
            return node["operator"] in BINARY_OPS and self.constant(node["left"]) \
                and self.constant(node["right"])
        if kind == "TemplateLiteral":
            return not node["expressions"]
        if kind == "ArrayExpression":
            return all(e is not None and e["type"] != "SpreadElement" and self.constant(e)
                       for e in node["elements"])
        if kind == "ObjectExpression":
            return self.plain_object(node) and all(
                key_name(p) is not None and self.constant(p["value"]) for p in node["properties"])
        return False

    def function(self, nid, node, prologue=None, after_super=None):
        saved = self.targets, self.super_hook, self.this_class
        self.targets = []
        if node["type"] != "ArrowFunctionExpression":
            self.super_hook, self.this_class = after_super, None
        with self.b.body(nid, isolated=False):
            pending = []
            for param in node["params"]:
                self.parameter(nid, param, pending)
            for name, target, default in pending:
                if default is not None:
                    self.fill_default(name, default)
                if target is not None:
                    self.destructure(target, name)
            self.hoist(node["_scope"])
            if prologue is not None:
                prologue()
            if node["body"]["type"] != "BlockStatement":
                self.b.jump("Return", (self.expr(node["body"]),))
            else:
                self.statements(node["body"]["body"])
        self.targets, self.super_hook, self.this_class = saved

    def parameter(self, owner, param, pending):
        role = "positional"
        default = None
        late = None
        if param["type"] == "RestElement":
            role, param = "rest", param["argument"]
        elif param["type"] == "AssignmentPattern":
            if self.constant(param["right"]):
                default = self.expr(param["right"])
            else:
                late = param["right"]
            param = param["left"]
        if param["type"] == "Identifier":
            name, param = param["_binding"].key, None
        else:
            name = self.b.temp()
        self.b.param(owner, name, default=default, role=role)
        if late is not None or param is not None:
            pending.append((name, param, late))

    def class_parent(self, node):
        parent = node["superClass"]
        if parent is None:
            return None, (), None
        if parent["type"] == "Identifier" and not self.special_name(parent):
            binding = parent.get("_binding")
            if binding is None:
                return "Error" if parent["name"] in HARNESS_ERRORS else parent["name"], (), None
            if binding.kind == "class" and binding.direct:
                return parent["name"], (binding.nid,), None
        return "Object", (), parent

    def class_is_regular(self, node):
        return self.memo(node, "_regular", self._class_is_regular)

    def _class_is_regular(self, node):
        for member in node["body"]["body"]:
            if member["type"] == "StaticBlock":
                outside = member
            elif key_name(member) is None and member["type"] == "MethodDefinition":
                outside = member["value"]
            elif member["type"] == "PropertyDefinition" and member["static"] \
                    and member["value"] is not None and not self.constant(member["value"]):
                outside = {"type": "Value", "value": member["value"]}
            else:
                continue
            if reaches_super(outside):
                return False
        return True

    def fixed_field(self, member):
        return member["value"] is None or self.constant(member["value"])

    def class_node(self, node, name):
        parent, links, node["_heritage"] = self.class_parent(node)
        nid = self.b.control("Class", (), links, name=name, parent=parent)
        binding = node.get("_binding")
        if binding is not None:
            binding.statics = {key_name(m) for m in node["body"]["body"] if m.get("static")}
        return nid

    def class_value(self, node, name):
        if not self.class_is_regular(node):
            return self.opaque(node)
        own = node.get("_binding")
        nid = self.class_node(node, own.name if own is not None else name or "Anonymous")
        if own is not None and own.fixed:
            own.nid = nid
        self.class_body(nid, node)
        return nid

    def class_body(self, nid, node):
        members = node["body"]["body"]
        derived = node["superClass"] is not None
        heritage = node["_heritage"]
        if heritage is not None:
            heritage = self.keep(self.expr(heritage))
        keys = {id(m): self.keep(self.expr(m["key"])) for m in members
                if m["type"] != "StaticBlock" and key_name(m) is None}
        props = []
        defaults = []
        late = []
        after = []
        for member in members:
            if member["type"] == "StaticBlock":
                after.append(member)
                continue
            if member["type"] != "PropertyDefinition":
                continue
            index = None
            named = id(member) not in keys
            if named and self.fixed_field(member):
                if member["value"] is not None:
                    index = len(defaults)
                    defaults.append(self.expr(member["value"]))
            else:
                (after if member["static"] else late).append(member)
            if named:
                props.append({"name": key_name(member), "visibility": "public", "default": index,
                              "member": "static" if member["static"] else "instance"})
        self.b.node(nid).attrs["props"] = props
        self.b.set_operands(nid, defaults)

        def initialise(member, owner):
            value = self.null() if member["value"] is None else self.expr(member["value"])
            if id(member) in keys:
                key = self.b.lookup(keys[id(member)])
                self.b.emit(self.b.data("IndexStore", (owner(), value, key)))
            else:
                self.b.emit(self.b.data("PropSet", (owner(), value), name=key_name(member),
                                        member="static" if member["static"] else "instance"))

        def fill():
            hook, self.super_hook = self.super_hook, None
            for member in late:
                initialise(member, self.this)
            self.super_hook = hook

        hooks = {"after_super" if derived else "prologue": fill} if late else {}
        with self.b.body(nid, isolated=False):
            if late and not any(m.get("kind") == "constructor" for m in members):
                self.default_constructor(nid, derived, fill)
            for member in members:
                if member["type"] == "MethodDefinition" and id(member) not in keys:
                    self.method(nid, member, hooks)
        if heritage is not None:
            self.inherit(nid, node["superClass"], heritage)
        for member in members:
            if member["type"] == "MethodDefinition" and id(member) in keys:
                self.computed_method(nid, member, keys[id(member)])
        saved, self.this_class = self.this_class, nid
        for member in after:
            if member["type"] == "StaticBlock":
                self.hoist(member["_scope"])
                self.statements(member["body"])
            else:
                initialise(member, lambda: nid)
        self.this_class = saved

    def prototype(self, nid):
        return self.b.data("PropGet", (nid,), name="prototype")

    def inherit(self, nid, parent, heritage):
        if parent["type"] == "Literal" and parent["raw"] == "null":
            self.on_object("setPrototypeOf", [self.prototype(nid), self.null()])
            return
        self.on_object("setPrototypeOf", [nid, self.b.lookup(heritage)])
        self.on_object("setPrototypeOf", [self.prototype(nid),
                                          self.prototype(self.b.lookup(heritage))])

    def computed_method(self, nid, member, key):
        owner = nid if member["static"] else self.prototype(nid)
        value = self.closure(member["value"])
        if member["kind"] == "method":
            self.b.emit(self.b.data("IndexStore", (owner, value, self.b.lookup(key))))
            return
        shape = self.b.data("MapLit", (self.b.literal(member["kind"]), value,
                                       self.b.literal("configurable"), self.b.literal(True)))
        self.on_object("defineProperty", [owner, self.b.lookup(key), shape])

    def default_constructor(self, owner, derived, fill):
        nid = self.b.control("Method", (), (owner,), name=CONSTRUCTOR, role="constructor")
        with self.b.body(nid, isolated=False):
            if derived:
                name = self.b.temp()
                self.b.param(nid, name, role="rest")
                rest = self.b.data("Spread", (self.b.lookup(name),))
                self.b.emit(self.b.static_call("__super", CONSTRUCTOR, (rest,)))
            fill()

    def method(self, owner, member, hooks):
        role = {"constructor": "constructor", "get": "getter", "set": "setter"}.get(
            member["kind"], "method")
        name = CONSTRUCTOR if role == "constructor" else key_name(member)
        value = member["value"]
        nid = self.b.control("Method", (), (owner,), name=name, role=role, static=member["static"],
                             **{"async": value["async"], "generator": value["generator"]})
        self.function(nid, value, **(hooks if role == "constructor" else {}))

    def harness_name(self, node):
        callee = node["callee"]
        if callee["type"] == "Identifier":
            return callee["name"] if callee.get("_binding") is None else None
        if callee["type"] == "MemberExpression" and not callee["computed"] \
                and callee["object"]["type"] == "Identifier" \
                and callee["object"].get("_binding") is None \
                and callee["property"]["type"] == "Identifier":
            return f"{callee['object']['name']}.{callee['property']['name']}"
        return None

    def is_message(self, checked, extra):
        return self.stringy(extra) and (
            checked["type"] in ("BinaryExpression", "LogicalExpression", "UnaryExpression")
            or " " in str(extra.get("value", " ")))

    def verify(self, *operands):
        return self.b.call("__assert", operands)

    def harness(self, name, args):
        if name is None:
            return None
        found = self.shell_helper(name, args)
        if found is not None or any(a["type"] == "SpreadElement" for a in args):
            return found
        count = len(args)
        if name in PRINTERS or name.startswith("console.") and name[8:] in CONSOLE_PRINTERS:
            return self.b.data("Print", self.values(args), newline=True)
        if name in EXPECTED_FIRST and count >= 2:
            expected, actual = self.values(args[:2])
            if not self.eager(args[0]) and not self.eager(args[1]):
                self.list_node(expected)
            return self.verify(actual, expected)
        if name in ACTUAL_FIRST and count >= 2:
            return self.verify(*self.values(args[:2]))
        if name in DIFFERENT and count >= 2:
            return self.verify(self.b.data("BinaryOp", self.values(args[:2]), op=DIFFERENT[name]))
        if name in FAILING:
            return self.verify(self.b.literal(False))
        if not count:
            return None
        if name == "assertMatches" and count >= 2:
            return self.verify(self.b.data("MethodCall", self.values(args[:2]), name="test"))
        if name == "assertPromiseResult":
            return self.b.data("MethodCall", self.values(args), name="then")
        if name in AGAINST_CONSTANT:
            op, token = AGAINST_CONSTANT[name]
            return self.verify(self.b.data("BinaryOp", (self.expr(args[0]), self.b.special(token)),
                                           op=op))
        if name == "assertInstanceof" and count >= 2:
            return self.verify(self.b.call("__instanceof", self.values(args[:2])))
        if name in TRUTHY:
            pair = name == "assert" and count >= 2 and not self.is_message(*args[:2])
            return self.verify(*self.values(args[:2 if pair else 1]))
        if name in FALSY:
            return self.verify(self.b.data("UnaryOp", (self.expr(args[0]),), op="not"))
        if name in RUNNING:
            return self.run_argument(args[0])
        if name in THROWING and count > THROWING[name]:
            head = self.b.control("Try")
            with self.b.body(head):
                self.b.emit(self.run_argument(args[THROWING[name]]))
            with self.b.body(self.b.control("Catch", (), (head,))):
                pass
            return self.null()
        return None

    def shell_helper(self, name, args):
        plain = bool(args) and args[0]["type"] != "SpreadElement"
        if name in COLLECTORS:
            return self.b.call("gc")
        if name in HARNESS_ERRORS:
            return self.b.new("Error", self.values(args))
        if name == "optimizeNextInvocation" and plain:
            return self.b.data("NativeHint", (self.expr(args[0]),),
                               name="OptimizeFunctionOnNextCall")
        if name in SAME_VALUE and plain:
            self.discard(args[1:])
            return self.expr(args[0])
        if name == "describe" and plain:
            return self.b.data("Convert", (self.expr(args[0]),), to="str")
        if name in DETACHERS and plain:
            return self.b.data("MethodCall", (self.expr(args[0]),), name="transfer")
        if name.startswith("$."):
            name = "$262." + name[2:]
        if name == "$262.evalScript" and plain:
            return self.b.call("eval", (self.expr(args[0]),))
        if name == "makeMasquerader":
            return self.b.data("MapLit")
        if name in NEW_GLOBALS:
            return self.globally("globalThis")
        if name == "$262.createRealm":
            return self.b.data("MapLit", (self.b.literal("global"), self.globally("globalThis")))
        if name in ANSWERS:
            self.discard(args)
            return self.b.literal(ANSWERS[name])
        if name in DROPPED or name.startswith(HARNESS_PREFIXES + ("verify",)):
            self.discard(args)
            return self.null()
        return None

    def discard(self, args):
        for item in args:
            value = item["argument"] if item["type"] == "SpreadElement" else item
            if not self.eager(value):
                self.effect(value)

    def run_argument(self, node):
        if self.stringy(node):
            return self.b.call("eval", (self.expr(node),))
        return self.call_value(self.expr(node), [])

    def call_value(self, callee, args, **attrs):
        node = self.b.node(callee)
        if node.KIND == "Func":
            return self.b.data("Call", args, (callee,), name=node.attrs["name"], **attrs)
        return self.b.data("Call", [callee] + args, dynamic=True, **attrs)

    def native(self, node, name):
        args = node["arguments"]
        if not args or args[0]["type"] == "SpreadElement":
            return self.opaque(node, text="%" + self.source_of(node)[len(NATIVE_PREFIX):])
        if self.special_name(args[0]) or args[0]["type"] == "Literal" and args[0]["raw"] == "null":
            return self.null()
        return self.b.data("NativeHint", self.values(args), name=name[len(NATIVE_PREFIX):])

    def ex_CallExpression(self, node):
        callee, args = node["callee"], node["arguments"]
        name = self.harness_name(node)
        if name is not None and name.startswith(NATIVE_PREFIX):
            return self.native(node, name)
        special = self.harness(name, args)
        if special is not None:
            return special
        kind = callee["type"]
        if kind == "Super":
            built = self.b.static_call("__super", CONSTRUCTOR, self.values(args))
            if self.super_hook is None:
                return built
            self.b.emit(built)
            self.super_hook()
            return self.this()
        if kind == "MemberExpression":
            return self.call_member(node, callee, args)
        if kind == "Identifier":
            nid = self.ex_Identifier(callee)
            if self.b.node(nid).KIND == "VarRef" and nid not in self.b._bound:
                if callee["name"] in CONVERSIONS and len(args) == 1 \
                        and args[0]["type"] != "SpreadElement":
                    return self.b.data("Convert", (self.expr(args[0]),),
                                       to=CONVERSIONS[callee["name"]])
                return self.b.call(callee["name"], self.values(args))
        found = self.values([callee] + args)
        return self.call_value(found[0], found[1:])

    def call_member(self, node, callee, args):
        name = label(callee["property"]) if not callee["computed"] else None
        if name is None and callee["property"]["type"] == "Literal" \
                and isinstance(callee["property"]["value"], str) \
                and callee["property"]["value"].isidentifier():
            name = callee["property"]["value"]
        if callee["object"]["type"] == "Super":
            if name is None:
                return self.opaque(node)
            return self.b.static_call("__super", name, self.values(args))
        if name is not None:
            if self.static_member(callee):
                owner = callee["object"]["_binding"].nid
                return self.b.data("StaticCall", self.values(args), (owner,), name=name,
                                   cls=self.b.node(owner).attrs["name"])
            return self.b.data("MethodCall", self.values([callee["object"]] + args), name=name)
        receiver = held(self.keep(self.expr(callee["object"])))
        method = dict(callee, object=receiver)
        return self.b.data("MethodCall", self.values([method, receiver] + args), name="call")

    def ex_NewExpression(self, node):
        callee, args = node["callee"], node["arguments"]
        if callee["type"] == "Identifier":
            nid = self.ex_Identifier(callee)
            target = self.b.node(nid)
            if target.KIND == "VarRef" and nid not in self.b._bound:
                return self.b.new(target.attrs["name"], self.values(args))
            if target.KIND == "Class":
                return self.b.data("New", self.values(args), (nid,), cls=target.attrs["name"])
        return self.b.data("New", self.values([callee] + args), dynamic=True)


def parse(path):
    try:
        result = subprocess.run(["node", PARSER, path], capture_output=True, timeout=PARSE_TIMEOUT)
    except subprocess.TimeoutExpired as error:
        raise TranslationError("parser timed out") from error
    except OSError as error:
        raise TranslationError(f"parser did not start: {error}") from error
    if result.returncode:
        lines = result.stderr.decode("utf-8", "replace").strip().splitlines() or ["no message"]
        raise TranslationError(f"parse error: {lines[0]}")
    return json.loads(result.stdout)


def _translate(path):
    try:
        with open(path, "rb") as handle:
            source = handle.read().decode("utf-8", "replace")
    except OSError as error:
        raise TranslationError(f"cannot read {path}: {error.strerror}") from error
    try:
        translator = Translator(parse(path), source)
        return translator.run(), translator.stats
    except RecursionError as error:
        raise TranslationError("source is nested too deeply") from error


def translate_with_stats(path):
    outcome = {}

    def work():
        try:
            outcome["value"] = _translate(path)
        except BaseException as error:
            outcome["error"] = error

    sys.setrecursionlimit(max(sys.getrecursionlimit(), RECURSION))
    with STACK_LOCK:
        previous = threading.stack_size(STACK_BYTES)
        try:
            worker = threading.Thread(target=work)
            worker.start()
        finally:
            threading.stack_size(previous)
    worker.join()
    if "error" in outcome:
        raise outcome["error"]
    return outcome["value"]


STACK_LOCK = threading.Lock()


def translate(path):
    return translate_with_stats(path)[0]


def attempt(path):
    try:
        program, stats = translate_with_stats(path)
    except TranslationError as error:
        return path, "refused", re.sub(r"\d+", "N", str(error))[:100], None
    except Exception as error:
        return path, "exception", f"{type(error).__name__}: {error}"[:160], None
    kinds = Counter(n.KIND for n in program.nodes.values())
    return path, "ok", kinds, stats


def show(title, counter, limit=15):
    print(f"{title}: {sum(counter.values())}")
    for key, count in counter.most_common(limit):
        print(f"  {count:6d}  {key}")


def measure(directory, sample, seed, jobs):
    paths = sorted(os.path.join(directory, n) for n in os.listdir(directory) if n.endswith(".js"))
    if sample is not None and sample < len(paths):
        paths = random.Random(seed).sample(paths, sample)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(attempt, paths))
    refused = Counter(r[2] for r in results if r[1] == "refused")
    crashed = Counter(r[2] for r in results if r[1] == "exception")
    good = [r for r in results if r[1] == "ok"]
    causes = Counter()
    recovered = Counter()
    kinds = Counter()
    for _, _, counts, stats in good:
        kinds.update(counts)
        causes.update(stats.opaque)
        recovered.update(stats.failures)
    nodes = sum(kinds.values())
    ratio = kinds["Opaque"] / nodes if nodes else 0
    share = len(good) / len(paths) if paths else 0
    print(f"files tried: {len(paths)}")
    print(f"translated and valid: {len(good)} ({share:.1%})")
    show("TranslationError", refused)
    show("uncaught exceptions", crashed)
    for path, status, message, _ in results:
        if status == "exception":
            print(f"    {path}: {message}")
    show("exceptions recovered as Opaque statements", recovered)
    print(f"mean nodes per program: {nodes / len(good) if good else 0:.1f}")
    print(f"opaque ratio: {ratio:.2%} ({kinds['Opaque']} of {nodes})")
    clean = sum(1 for r in good if not r[2]["Opaque"])
    print(f"programs without Opaque: {clean}")
    show("ESTree types that became Opaque", causes)
    return 0


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="python3 -m translation.js")
    parser.add_argument("file", nargs="?")
    parser.add_argument("--lift-debug", action="store_true")
    parser.add_argument("--measure", metavar="DIR")
    parser.add_argument("--sample", type=int)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    options = parser.parse_args(arguments)
    if options.measure:
        return measure(options.measure, options.sample, options.seed, options.jobs)
    if options.file is None:
        parser.error("a file or --measure is required")
    try:
        program = translate(options.file)
    except TranslationError as error:
        print(f"translation failed: {error}", file=sys.stderr)
        return 1
    if options.lift_debug:
        from lifting.base import lift
        from testing.tests.debug_emitter import DebugEmitter
        print(lift(program, "js", DebugEmitter("js", isolated_kinds=frozenset())), end="")
    else:
        print(program.dumps())
    return 0


if __name__ == "__main__":
    sys.exit(main())

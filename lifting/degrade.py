import argparse
import bisect
import copy
import json
import random
import re
from collections import Counter
from functools import lru_cache
from itertools import accumulate, zip_longest
from pathlib import Path

from lifting.base import adapt
from nodes.base import KINDS, LANGUAGES
from nodes.ops import INTRINSICS
from nodes.program import Program, Seq
from nodes.validate import validate

TABLE_PATH = Path(__file__).with_name("builtins.json")
SHAPE_KINDS = ("call", "method", "prop", "static", "new", "class", "global", "constant",
               "member", "core", "construct")
SHAPE_FIELDS = frozenset(("kind", "cls", "name", "node", "attrs", "args", "block", "arity",
                          "mutates", "requires", "external"))
SUBJECTS = ("string", "array", "map", "set", "number", "regex", "function", "exception", "any",
            "null", "bool", "object", "class", "date", "generator")
DOMAINS = {"string": "string", "array": "array", "map": "map", "math": "number", "any": "any"}
TYPE_MATCH = 3
TYPE_AGNOSTIC = 2
TYPE_UNKNOWN = 1
TYPE_MISMATCH = -4
ARITY_OVERFLOW = -3
LITERAL_MATCH = 1
UNSPELLED = -3

DATA_CLOSURE = 12
CONTROL_CLOSURE = 60
RANGE_SPAN = 100000
DIRECT_EXITS = frozenset(("exit", "exit!", "die", "abort", "quit", "sleep", "usleep", "fork",
                          "__halt_compiler"))
CHAINED = ("If", "Try", "Switch")
TIER_WEIGHTS = {"dialect": 5, "call": 4, "composite": 3, "other": 2, "literal": 1}
CALL_KINDS = ("Call", "MethodCall", "StaticCall", "New")
NAMED_BY = {"Call": "name", "MethodCall": "name", "New": "cls"}
COMPOSITE_KINDS = ("ArrayLit", "MapLit", "StrInterp")
CONTEXT_FREE_SCOPES = ("global", "constant")
SILENT = frozenset(("sort", "rsort", "usort", "uasort", "uksort", "ksort", "krsort", "asort",
                    "arsort", "natsort", "natcasesort", "array_multisort", "shuffle",
                    "array_walk"))
GROWERS = frozenset(("array_push", "array_unshift", "push", "unshift"))
FORWARDERS = ("send", "public_send", "__send__")
CONSTANT_FAMILY = re.compile(r"[A-Z][A-Z0-9]*_")
CLASS_NAME = re.compile(r"[A-Z].*[a-z]")
FINAL_CLASSES = frozenset(("Throwable", "Closure", "Generator", "WeakMap", "WeakReference",
                           "Thread", "Fiber"))


def _spelling(language, name):
    if language == "php":
        return name.lstrip("\\").lower()
    return name


def _shape_key(language, shape):
    kind = shape["kind"]
    parts = []
    if "cls" in shape:
        folded = shape["cls"] if kind == "member" else _spelling(language, shape["cls"])
        parts.append(folded)
    if "name" in shape:
        folds = kind in ("call", "method", "static")
        parts.append(_spelling(language, shape["name"]) if folds else shape["name"])
    return (kind, *parts)


def _families(key):
    kind, *names = key
    if kind in ("static", "member"):
        return ((kind, names[0], "*"), (kind, "*", names[1]))
    if kind == "constant":
        if "::" in names[0]:
            return ((kind, names[0].split("::")[0] + "::*"),)
        family = CONSTANT_FAMILY.match(names[0])
        return ((kind, family.group() + "*"),) if family else ()
    return ()


def _simple_position(position):
    return isinstance(position, int) or not {"kind", "lambda"} & set(position)


def _readable(shape):
    return shape["kind"] not in ("core", "construct") \
        and all(_simple_position(p) for p in shape.get("args", ()))


class Builtins:
    def __init__(self, table):
        self.table = table
        self.reverse = {language: {} for language in LANGUAGES}
        self.owners = {language: set() for language in LANGUAGES}
        for operation, entry in table.items():
            for language in LANGUAGES:
                for shape in entry.get(language, ()):
                    if not shape.get("external"):
                        self.owners[language].add(shape.get("cls"))
                    if _readable(shape):
                        found = self.reverse[language].setdefault(_shape_key(language, shape), [])
                        found.append((operation, shape))

    def candidates(self, language, key):
        known = self.reverse[language]
        for key in (key, *_families(key)):
            if key in known:
                return known[key]
        return ()

    def harness(self, language, kind, name):
        found = self.candidates(language, (kind, _spelling(language, name)))
        return bool(found) and all(shape.get("external") for _, shape in found)

    def names(self, language, name):
        name = name.lstrip("\\")
        return name in self.owners[language] or any(
            self.candidates(language, (kind, name))
            for kind in ("global", "constant", "class", "new"))

    def written(self, operation, language):
        return [s for s in self.table[operation].get(language, ()) if not s.get("external")]

    def spelling(self, operation, language):
        for shape in self.written(operation, language):
            if shape["kind"] != "construct":
                return shape
        return None

    def construct(self, operation, language):
        for shape in self.written(operation, language):
            if shape["kind"] == "construct":
                return shape
        return None

    def types(self, operation):
        entry = self.table[operation]
        if "types" in entry:
            return entry["types"]
        return [DOMAINS.get(operation.split(".")[0], "any")]

    def ambiguous(self, language):
        found = {}
        for key, entries in self.reverse[language].items():
            operations = list(dict.fromkeys(operation for operation, _ in entries))
            if len(operations) > 1:
                found[key] = operations
        return found

    def coverage(self):
        return {language: sum(1 for entry in self.table.values() if language in entry)
                for language in LANGUAGES}


@lru_cache(maxsize=1)
def builtins():
    with open(TABLE_PATH, encoding="ascii") as handle:
        return Builtins(json.load(handle))


def _literal_attrs(value):
    if value is None or isinstance(value, bool):
        return {"type": "special", "value": {None: "NULL", True: "TRUE", False: "FALSE"}[value]}
    kind = {int: "int", float: "float", str: "str"}[type(value)]
    return {"type": kind, "value": value}


NOTHING = {"kind": "core", "node": "Literal", "attrs": _literal_attrs(None), "args": []}
EFFECTS = frozenset(("Call", "MethodCall", "StaticCall", "New", "UpdateOp", "IndexStore",
                     "PropSet", "Assign"))


class Expansion:
    def __init__(self, program, origin, slots):
        self.program = program
        self.origin = origin
        self.slots = dict(slots)
        self.taken = set()

    def create(self, kind, operands=(), attrs=None):
        return self.program.new_node(kind, origin=self.origin, operands=operands, attrs=attrs)

    def literal(self, value):
        node = self.create("Literal", attrs=_literal_attrs(value))
        return self.program.new_slot(node.nid)

    def canonical(self, index):
        slot = self.slots.get(index)
        if slot is None:
            return None
        if slot in self.taken:
            return self.program.new_slot(self.program.slots[slot])
        self.taken.add(slot)
        return slot

    def position(self, position):
        if isinstance(position, int):
            return [self.canonical(position)]
        if "literal" in position:
            return [self.literal(position["literal"])]
        if "lambda" in position:
            return [self.program.new_slot(_lambda(self.program, self.origin, position["lambda"],
                                                  position["body"]))]
        if "rest" in position:
            last = max(self.slots, default=-1)
            return [self.canonical(i) for i in range(position["rest"], last + 1)]
        if "arg" in position:
            slot = self.canonical(position["arg"])
            return [self.literal(position["default"]) if slot is None else slot]
        kind, operands, attrs = self.expand(position)
        return [self.program.new_slot(self.create(kind, operands, attrs).nid)]

    def operands(self, shape):
        positions = shape.get("args")
        if positions is None:
            block = shape.get("block")
            positions = [i for i in range(max(self.slots, default=-1) + 1) if i != block]
        found = [slot for p in positions for slot in self.position(p)]
        if shape["kind"] != "core":
            while found and found[-1] is None:
                found.pop()
            least, most = shape.get("arity", (0, None))
            if shape["kind"] in ("method", "prop"):
                least = max(least, 1)
            found = found[:most]
            found.extend([None] * (least - len(found)))
        return [self.literal(None) if slot is None else slot for slot in found]

    def expand(self, shape):
        kind = shape["kind"]
        if kind == "global" or kind == "constant":
            return "VarRef", [], {"scope": kind, "name": shape["name"]}
        if kind == "class":
            return "VarRef", [], {"scope": "constant", "name": shape["cls"]}
        if kind == "member":
            owner = self.create("VarRef", attrs={"scope": "global", "name": shape["cls"]})
            return "PropGet", [self.program.new_slot(owner.nid)], {"name": shape["name"]}
        operands = self.operands(shape)
        if kind == "core":
            return shape["node"], operands, copy.deepcopy(shape.get("attrs", {}))
        if kind == "prop":
            return "PropGet", operands[:1], {"name": shape["name"]}
        attrs = {}
        if "block" in shape:
            slot = self.canonical(shape["block"])
            if slot is not None:
                operands.append(slot)
                attrs["block"] = True
        if kind == "static":
            return "StaticCall", operands, {"cls": shape["cls"], "name": shape["name"], **attrs}
        if kind == "new":
            return "New", operands, {"cls": shape["cls"], **attrs}
        target = "Call" if kind == "call" else "MethodCall"
        return target, operands, {"name": shape["name"], **attrs}


def _lambda(program, origin, count, shape=None, function=None):
    head = program.new_node("Closure", origin=origin)
    params = [program.new_node("Param", origin=origin, structural=(head.nid,))
              for _ in range(count)]
    slots = [program.new_slot(p.nid) for p in params]
    if shape is None:
        value = program.new_node("Call", origin=origin, operands=slots, structural=(function.nid,),
                                 attrs={"name": function.attrs["name"]})
    else:
        expansion = Expansion(program, origin, dict(enumerate(slots)))
        value = expansion.create(*expansion.expand(shape))
    answer = program.new_node("Return", origin=origin, operands=[program.new_slot(value.nid)])
    body = [p.nid for p in params] + [answer.nid]
    program.root.items.insert(0, Seq(head.nid, body, role="body"))
    return head.nid


def _rebuild(program, node, shape, slots):
    expansion = Expansion(program, node.origin, slots)
    kind, operands, attrs = expansion.expand(shape)
    if node.attrs.get("safe") and kind in ("MethodCall", "PropGet"):
        attrs["safe"] = True
    return KINDS[kind](node.nid, node.origin, node.var, operands, (), attrs)


def _spell(program, node, operation, target, slots):
    shape = builtins().spelling(operation, target)
    if shape is None:
        return None
    return _rebuild(program, node, shape, dict(enumerate(slots)))


class Types:
    def __init__(self, program):
        self.program = program
        self.known = {}

    def of(self, nid, depth=0):
        if nid in self.known:
            return self.known[nid]
        node = self.program.nodes[nid]
        kind = node.KIND
        attrs = node.attrs
        fixed = {"StrInterp": "string", "ArrayLit": "array", "MapLit": "map", "RegexLit": "regex",
                 "Func": "function", "Closure": "function", "Block": "function",
                 "Class": "class", "UpdateOp": "number", "Range": "array", "Symbol": "string",
                 "TypeOf": "string", "Isset": "bool", "Empty": "bool", "MagicConst": "string",
                 "Superglobal": "map"}
        if kind in fixed:
            return fixed[kind]
        if kind == "Literal":
            return self.literal(attrs)
        if kind == "Convert":
            return {"int": "number", "float": "number", "str": "string"}.get(attrs["to"],
                                                                             attrs["to"])
        if kind == "VarRef":
            return "instance" if attrs["scope"] == "self" else None
        if kind == "New":
            return "instance" if node.structural else None
        if kind == "Param":
            return {"exception": "exception", "rest": "array", "keyword_rest": "map",
                    "block": "function"}.get(attrs["role"])
        if depth > 40:
            return None
        if kind in ("Assign", "ErrorSuppress", "RefAssign") and attrs.get("op") is None:
            return self.of(self.program.slots[node.operands[0]], depth + 1)
        if kind == "UnaryOp":
            return "bool" if attrs["op"] == "not" else "number"
        if kind in ("BinaryOp", "Assign"):
            return self.binary(node, depth)
        return None

    def literal(self, attrs):
        if attrs["type"] != "special":
            return "string" if attrs["type"] in ("str", "bytes") else "number"
        return {"NULL": "null", "TRUE": "bool", "FALSE": "bool", "EMPTY_ARRAY": "array",
                "EMPTY_STR": "string", "HUGE_STR": "string"}.get(attrs["value"], "number")

    def binary(self, node, depth):
        op = node.attrs["op"]
        if op == "concat":
            return "string"
        if op in ("eq", "ne", "strict_eq", "strict_ne", "lt", "le", "gt", "ge", "xor"):
            return "bool"
        if op in ("and", "or", "coalesce"):
            return None
        if op != "add":
            return "number"
        sides = [self.of(self.program.slots[s], depth + 1) for s in node.operands]
        for wanted in ("string", "array", "map"):
            if wanted in sides:
                return wanted
        return "number" if sides == ["number", "number"] else None


class Adapter:
    def __init__(self, program, target):
        self.program = program
        self.target = target
        self.table = builtins()
        self.types = Types(program)
        self.rewritten = 0
        self.neutralised = 0
        self.approximated = 0
        self.required = set()
        self.unmapped = {}
        self.funcs = {}
        self.classes = set()
        self.members = set()
        self.attached = set()
        self.adapted = set()
        self.constants = {}
        self.lambdas = {}
        self.loans = {}
        for node in program.nodes.values():
            if node.KIND == "Func":
                self.funcs[_spelling(node.origin, node.attrs["name"])] = node
            elif node.KIND == "Class":
                self.classes.add(_spelling(node.origin, node.attrs["name"]))
                self.members.update(p["name"] for p in node.attrs["props"])
            elif node.KIND == "Method":
                self.members.add(node.attrs["name"])
            elif node.KIND == "PropSet" and self.types.of(program.slots[node.operands[0]]) \
                    == "instance":
                self.members.add(node.attrs["name"])
            elif node.KIND == "PropSet" and node.attrs["name"] is not None:
                self.attached.add(node.attrs["name"])
            elif node.KIND == "MapLit":
                keys = (program.nodes[program.slots[s]] for s in node.operands[::2])
                self.attached.update(k.attrs["value"] for k in keys if k.KIND == "Literal"
                                     and k.attrs["type"] == "str")
            elif node.KIND == "Call" and node.attrs["name"] == "define" \
                    and node.origin == "php" and len(node.operands) == 2:
                name = program.nodes[program.slots[node.operands[0]]]
                if name.KIND == "Literal" and name.attrs["type"] == "str":
                    self.constants[name.attrs["value"]] = program.slots[node.operands[1]]

    def run(self):
        foreign = [n for n in sorted(self.program.nodes)
                   if self.program.nodes[n].origin != self.target]
        for nid in foreign:
            loan = self.borrowed(self.program.nodes[nid])
            if loan is not None:
                self.loans[nid] = loan
        references = []
        for nid in foreign:
            node = self.program.nodes[nid]
            if node.KIND == "VarRef":
                references.append(nid)
            elif node.KIND == "Class":
                self.parent(node)
            elif node.KIND == "Catch":
                self.handler(node)
            elif node.attrs.get("op") == "add":
                self.join_strings(node)
            elif node.KIND == "BinaryOp" and node.attrs["op"] == "shl":
                self.append(node)
            elif node.KIND == "Index" and node.origin == "ruby":
                self.cut(node)
            elif node.KIND in ("Call", "MethodCall", "StaticCall", "New", "PropGet"):
                self.visit(node)
        live = {self.program.slots[s] for n in self.program.nodes.values() for s in n.operands}
        live.update(i for place in self.program.sequences(library=True)
                    for i in place.seq.items if not isinstance(i, Seq))
        for nid in references:
            if nid in live:
                self.reference(self.program.nodes[nid])
        return {"rewritten": self.rewritten, "approximated": self.approximated,
                "neutralised": self.neutralised,
                "unmapped": {name: self.unmapped[name] for name in sorted(self.unmapped)}}

    def missed(self, name):
        self.unmapped[name] = self.unmapped.get(name, 0) + 1

    def feed(self, slot):
        return self.program.nodes[self.program.slots[slot]]

    def named_global(self, node):
        if node.KIND == "VarRef" and node.attrs["scope"] in CONTEXT_FREE_SCOPES \
                and node.nid not in self.adapted:
            return node.attrs["name"]
        return None

    def views(self, node):
        kind = node.KIND
        attrs = node.attrs
        fold = lambda name: _spelling(node.origin, name)
        operands = list(node.operands)
        if kind == "Call":
            if node.structural:
                return None, []
            name = attrs["name"]
            if attrs["dynamic"]:
                name = self.named_global(self.feed(operands.pop(0)))
            if name is None or name in INTRINSICS or fold(name) in self.funcs:
                return None, []
            return name, [(("call", fold(name)), operands)]
        if kind == "StaticCall":
            cls = attrs["cls"]
            if node.structural or cls == "__super" or fold(cls) in self.classes:
                return None, []
            return f"{cls}.{attrs['name']}", [
                (("static", fold(cls), fold(attrs["name"])), operands)]
        if kind == "New":
            cls = attrs["cls"]
            if attrs["dynamic"]:
                cls = self.named_global(self.feed(operands.pop(0)))
            if node.structural or cls is None or fold(cls) in self.classes:
                return None, []
            return f"new {cls}", [(("new", fold(cls)), operands)]
        name = attrs["name"]
        if name is None:
            return None, []
        if node.nid in self.loans:
            return self.loans[node.nid]
        owner = self.named_global(self.feed(operands[0]))
        if owner is not None and fold(owner) in self.classes:
            return None, []
        found = []
        if kind == "MethodCall":
            if owner is not None:
                found.append((("static", fold(owner), fold(name)), operands[1:]))
            found.append((("method", fold(name)), operands))
            return f"{owner or ''}.{name}", found
        if owner is not None:
            found.append((("member", owner, name), []))
            found.append((("constant", f"{owner}::{name}"), []))
        found.append((("prop", name), operands))
        if node.origin == "ruby":
            found.append((("method", name), operands))
        known = any(self.table.candidates(node.origin, key) for key, _ in found)
        label = f"{owner or ''}.{name}" if known or owner is not None else None
        return label, found

    def borrowed(self, node):
        if node.KIND != "MethodCall" or node.origin != "js" or node.attrs["name"] != "call" \
                or len(node.operands) < 2:
            return None
        method = self.feed(node.operands[0])
        if method.KIND != "PropGet" or method.attrs["name"] is None:
            return None
        home = self.feed(method.operands[0])
        if home.KIND != "PropGet" or home.attrs["name"] != "prototype" \
                or self.named_global(self.feed(home.operands[0])) is None:
            return None
        name = method.attrs["name"]
        return f".{name}", [(("method", name), node.operands[1:])]

    def callable(self, node, key):
        folded = _spelling(node.origin, key[-1])
        key = (*key[:-1], folded)
        if key in self.lambdas:
            return self.lambdas[key]
        found = None
        if key[0] == "call" and folded in self.funcs:
            function = self.funcs[folded]
            count = sum(1 for n in self.program.nodes.values() if n.KIND == "Param"
                        and n.structural == [function.nid] and n.attrs["role"] == "positional")
            found = _lambda(self.program, node.origin, count, function=function)
        else:
            for operation, shape in self.table.candidates(node.origin, key):
                spelled = self.table.spelling(operation, self.target)
                if spelled is not None and not shape.get("external"):
                    count = min(max(len(self.table.types(operation)), 1), 2)
                    found = _lambda(self.program, node.origin, count, spelled)
                    break
        self.lambdas[key] = found
        return found

    def passed(self, node):
        users = [self.program.nodes[n] for n, _ in self.program.users(node.nid)]
        return bool(users) and all(
            (u.KIND == "Call" and u.attrs["name"] is not None or u.KIND in ("Call", "MethodCall")
             and node.nid != self.program.slots[u.operands[0]])
            and u.attrs["name"] not in INTRINSICS for u in users)

    def bound(self, node):
        if node.origin != "ruby" or node.KIND not in ("Call", "MethodCall") \
                or node.attrs["name"] != "method" or node.structural or not node.operands \
                or "method" in self.funcs or "method" in self.members:
            return False
        name = self.feed(node.operands[-1])
        text = name.attrs["name"] if name.KIND == "Symbol" else name.attrs.get("value")
        if not isinstance(text, str):
            return False
        found = self.callable(node, ("call", text)) or self.callable(node, ("method", text))
        if found is None:
            return False
        self.replace(node, "Assign", [self.program.new_slot(found)])
        self.rewritten += 1
        return True

    def prototype(self, node):
        if self.target != "php" or node.origin != "js" or node.KIND != "PropGet" \
                or node.attrs["name"] != "prototype" \
                or self.types.of(self.program.slots[node.operands[0]]) not in ("class",
                                                                               "function"):
            return False
        shape = self.table.spelling("object.create", self.target)
        self.program.nodes[node.nid] = _rebuild(self.program, node, shape, {})
        self.rewritten += 1
        self.approximated += 1
        return True

    def callbacks(self, node, operation, slots):
        for index, expected in enumerate(self.table.types(operation)):
            if expected == "function" and index in slots and node.origin == "php":
                feed = self.feed(slots[index])
                if feed.KIND == "Literal" and feed.attrs["type"] == "str":
                    found = self.callable(node, ("call", feed.attrs["value"]))
                    if found is not None:
                        slots[index] = self.program.new_slot(found)

    def define(self, node):
        operands = list(node.operands)
        if node.origin != "js" or node.attrs.get("name") != "defineProperty":
            return False
        if node.KIND == "MethodCall" and self.named_global(self.feed(operands[0])) \
                in ("Object", "Reflect"):
            del operands[0]
        elif node.KIND != "StaticCall":
            return False
        if len(operands) < 3 or self.feed(operands[2]).KIND != "MapLit":
            return False
        pairs = self.feed(operands[2]).operands
        value = next((v for k, v in zip(pairs[::2], pairs[1::2])
                      if self.feed(k).attrs.get("value") == "value"), None)
        place = self.anchor(node.nid)
        if value is None or place is None:
            return False
        name = self.feed(operands[1])
        inputs = [self.program.new_slot(self.program.slots[s]) for s in (operands[0], value)]
        if name.KIND == "Literal" and name.attrs["type"] == "str":
            store = self.program.new_node("PropSet", origin=node.origin, operands=inputs,
                                          attrs={"name": name.attrs["value"]})
        else:
            store = self.program.new_node("IndexStore", origin=node.origin,
                                          operands=inputs + [operands[1]])
        seq, index = place
        seq.items.insert(index, store.nid)
        self.replace(node, "Assign", operands[:1])
        self.rewritten += 1
        return True

    def anchor(self, nid):
        seen = set()
        while nid not in seen:
            seen.add(nid)
            place = self.program.locate(nid)
            if place is not None:
                return place
            users = self.program.users(nid)
            if not users:
                return None
            nid = users[0][0]
        return None

    def forward(self, node):
        if node.KIND != "MethodCall" or node.origin != "ruby" \
                or node.attrs["name"] not in FORWARDERS or len(node.operands) < 2:
            return
        name = self.feed(node.operands[1])
        text = name.attrs["name"] if name.KIND == "Symbol" else \
            name.attrs["value"] if name.KIND == "Literal" else None
        if isinstance(text, str) and text:
            node.attrs["name"] = text
            del node.operands[1]
            node.attrs["arg_names"] = node.attrs["arg_names"][1:]

    def read(self, node, shape, operands):
        slots = {}
        operands = list(operands)
        blocked = bool(node.attrs.get("block"))
        if blocked != ("block" in shape):
            return None
        if blocked:
            slots[shape["block"]] = operands.pop()
        least, most = shape.get("arity", (0, None))
        if len(operands) < least:
            return None
        score = ARITY_OVERFLOW if most is not None and len(operands) > most else 0
        positions = shape.get("args")
        if positions is None:
            slots.update(enumerate(operands))
            return slots, score
        for place, position in enumerate(positions):
            if isinstance(position, dict) and "rest" in position:
                slots.update(enumerate(operands[place:], position["rest"]))
                break
            if isinstance(position, dict) and "literal" in position:
                if place >= len(operands):
                    return None
                feed = self.feed(operands[place])
                if feed.KIND != "Literal" or feed.attrs != _literal_attrs(position["literal"]):
                    return None
                score += LITERAL_MATCH
            elif place < len(operands):
                index = position if isinstance(position, int) else position["arg"]
                slots[index] = operands[place]
        return slots, score

    def score(self, node, operation, slots):
        wanted = self.table.types(operation)
        total = 0
        for index, slot in slots.items():
            expected = wanted[index] if index < len(wanted) else "any"
            actual = self.types.of(self.program.slots[slot])
            receiver = index == 0 and node.KIND in ("MethodCall", "PropGet")
            if expected == "any":
                total += TYPE_AGNOSTIC
            elif receiver and node.KIND == "PropGet" and expected == "exception" \
                    and actual not in ("exception", "instance"):
                return None
            elif actual in (None, "instance"):
                total += TYPE_UNKNOWN
            else:
                total += TYPE_MATCH if actual == expected else TYPE_MISMATCH
        return total

    def choose(self, node, views):
        best = None
        for key, operands in views:
            for operation, shape in self.table.candidates(node.origin, key):
                found = self.read(node, shape, operands)
                if found is None:
                    continue
                slots, score = found
                fit = self.score(node, operation, slots)
                if not self.table.written(operation, self.target):
                    score += UNSPELLED
                if fit is not None and (best is None or score + fit > best[0]):
                    best = (score + fit, operation, slots)
            if best is not None:
                return best
        return None

    def visit(self, node):
        self.forward(node)
        if self.define(node) or self.bound(node) or self.prototype(node):
            return
        label, views = self.views(node)
        if label is None:
            return
        name = node.attrs.get("name")
        if node.KIND in ("MethodCall", "PropGet"):
            receiver = self.types.of(self.program.slots[node.operands[0]])
            if receiver in (None, "instance") and name in self.members:
                views = [v for v in views if v[0][0] not in ("method", "prop")]
                if not views:
                    return
        choice = self.choose(node, views)
        if choice is None:
            if node.KIND == "PropGet":
                if views[0][0][0] == "member":
                    owner, name = views[0][0][1:]
                    function = self.callable(node, ("static", owner, name))
                    if function is not None:
                        self.replace(node, "Assign", [self.program.new_slot(function)])
                        self.rewritten += 1
                        return
                    self.missed(label)
                    self.neutralise(node)
            elif name not in self.members | self.attached:
                self.missed(label)
                self.neutralise(node)
            return
        _, operation, slots = choice
        self.callbacks(node, operation, slots)
        returns = self.table.table[operation].get("returns")
        if returns is not None:
            self.types.known[node.nid] = None if returns == "any" else returns
        construct = self.table.construct(operation, self.target)
        if construct is not None and self.build(node, construct, slots):
            self.rewritten += 1
            return
        shape = self.table.spelling(operation, self.target)
        if shape is None:
            self.missed(label)
            self.neutralise(node)
            return
        receiver = self.program.slots[slots[0]] if 0 in slots else None
        self.program.nodes[node.nid] = _rebuild(self.program, node, shape, slots)
        self.adapted.add(node.nid)
        self.rewritten += 1
        if shape["kind"] == "core" and shape["node"] in ("Assign", "Literal"):
            self.approximated += 1
        done = self.settle(node, shape, receiver)
        if shape.get("mutates"):
            self.write_back(done)
        if "requires" in shape:
            self.require(shape["requires"], node.origin)

    def settle(self, node, shape, receiver):
        name = shape.get("name")
        if receiver is None or not (
                self.target == "php" and name in SILENT
                or node.origin == "ruby" and self.target != "ruby" and name in GROWERS) \
                or not self.program.users(node.nid):
            return node.nid
        place = self.anchor(node.nid)
        if place is None:
            return node.nid
        built = self.program.nodes[node.nid]
        effect = self.program.new_node(built.KIND, origin=node.origin, operands=built.operands,
                                       attrs=built.attrs)
        self.replace(node, "Assign", [self.program.new_slot(receiver)])
        self.types.known[node.nid] = self.types.of(receiver)
        seq, index = place
        seq.items.insert(index, effect.nid)
        return effect.nid

    def cut(self, node):
        key = self.feed(node.operands[1])
        if key.KIND != "Range" or self.target == "ruby":
            return
        kind = self.types.of(self.program.slots[node.operands[0]])
        operation = {"string": "string.slice", "array": "array.slice"}.get(kind, "any.slice")
        ends = [self.feed(s) for s in key.operands]
        low, high = (n.attrs["value"] if n.KIND == "Literal" and n.attrs["type"] == "int" else None
                     for n in ends)
        slots = {0: node.operands[0]}
        expansion = Expansion(self.program, node.origin, {})
        slots[1] = expansion.literal(0) if ends[0].attrs.get("type") == "special" \
            else self.program.new_slot(ends[0].nid)
        start = 0 if ends[0].attrs.get("type") == "special" else low
        if start is not None and high is not None and 0 <= start <= high:
            stop = high if key.attrs["exclusive"] else high + 1
            slots[2] = expansion.literal(stop if self.target == "js" else stop - start)
        shape = self.table.spelling(operation, self.target)
        self.program.nodes[node.nid] = _rebuild(self.program, node, shape, slots)
        self.adapted.add(node.nid)
        self.types.known[node.nid] = kind
        self.rewritten += 1

    def append(self, node):
        if node.origin != "ruby":
            return
        left = self.types.of(self.program.slots[node.operands[0]])
        if left == "string":
            node.attrs["op"] = "concat"
        elif left == "array":
            receiver = self.program.slots[node.operands[0]]
            shape = self.table.spelling("array.push", self.target)
            slots = dict(enumerate(node.operands))
            self.program.nodes[node.nid] = _rebuild(self.program, node, shape, slots)
            self.adapted.add(node.nid)
            self.rewritten += 1
            done = self.settle(node, shape, receiver)
            if shape.get("mutates"):
                self.write_back(done)

    def replace(self, node, kind, operands=(), attrs=None):
        self.program.nodes[node.nid] = KINDS[kind](node.nid, node.origin, node.var, operands, (),
                                                   attrs)

    def neutralise(self, node):
        self.neutralised += 1
        self.adapted.add(node.nid)
        kind = node.KIND
        operands = list(node.operands)
        if kind in ("New", "VarRef"):
            shape = self.table.spelling("class.object", self.target)
            if kind == "New":
                shape = self.table.spelling("object.create", self.target)
            elif not CLASS_NAME.match(node.attrs["name"]):
                shape = NOTHING
            self.discard(node, operands)
            self.program.nodes[node.nid] = _rebuild(self.program, node, shape, {})
            return
        if kind == "PropGet":
            self.replace(node, "Literal", attrs=_literal_attrs(None))
            return
        if kind == "MethodCall" and self.named_global(self.feed(operands[0])) is not None:
            del operands[0]
        usable = [s for s in operands if self.feed(s).CATEGORY == "data"
                  and self.feed(s).KIND != "Spread"]
        kept = operands[:1] if kind == "MethodCall" and len(operands) == len(node.operands) \
            else usable[:1]
        self.discard(node, [s for s in operands if s not in kept])
        if kept:
            self.replace(node, "Assign", kept)
        else:
            self.replace(node, "Literal", attrs=_literal_attrs(None))

    def discard(self, node, slots):
        feeds = [self.program.slots[s] for s in slots]
        feeds = [f for f in dict.fromkeys(feeds) if self.program.nodes[f].KIND in EFFECTS]
        place = self.program.locate(node.nid) if feeds else None
        if place is None:
            return
        seq, index = place
        fresh = [f for f in feeds if self.program.locate(f) is None]
        seq.items[index:index] = fresh

    def build(self, node, shape, slots):
        place = self.program.locate(node.nid)
        expansion = Expansion(self.program, node.origin, slots)
        if place is None or any(self.types.of(self.program.slots[slots[i]]) != "function"
                                for i in (shape["block"],) if i in slots) \
                or shape["block"] not in slots:
            return False
        make = expansion.create
        slot_of = self.program.new_slot
        fed = [s for p in shape.get("args", ()) for s in expansion.position(p)]
        function = expansion.canonical(shape["block"])
        seq, index = place
        if shape["name"] == "attempt":
            call = make("Call", [function], {"dynamic": True})
            attempt = make("Try")
            handler = self.program.new_node("Catch", origin=node.origin, structural=(attempt.nid,))
            caught = self.program.new_node("Param", origin=node.origin, structural=(handler.nid,),
                                           attrs={"role": "exception"})
            self.replace(node, "Assign", [slot_of(call.nid)])
            seq.items[index:index + 1] = [
                Seq(attempt.nid, [call.nid, node.nid], role="body"),
                Seq(handler.nid, [caught.nid], role="body")]
            return True
        start, limit, stride = fed
        counter = make("Assign", [start])
        bound = make("Assign", [limit])
        test = make("BinaryOp", [slot_of(counter.nid), slot_of(bound.nid)], shape["attrs"])
        loop = make("For", [slot_of(test.nid)])
        step = self.program.new_node("Assign", origin=node.origin, var=counter.var,
                                     operands=[stride, slot_of(counter.nid)], attrs={"op": "add"})
        call = make("Call", [function, slot_of(counter.nid)], {"dynamic": True})
        self.replace(node, "Assign", [slot_of(self.program.slots[slots[0]])])
        seq.items[index + 1:index + 1] = [Seq(loop.nid, [
            Seq(loop.nid, [counter.nid, bound.nid], role="init"),
            Seq(loop.nid, [test.nid], role="cond"),
            Seq(loop.nid, [step.nid], role="step"),
            call.nid], role="body")]
        return True

    def require(self, library, origin):
        if library in self.required:
            return
        self.required.add(library)
        name = self.program.new_node("Literal", origin=origin, attrs=_literal_attrs(library))
        call = self.program.new_node("Call", origin=origin, attrs={"name": "require"},
                                     operands=[self.program.new_slot(name.nid)])
        self.program.root.items.insert(0, call.nid)

    def write_back(self, nid):
        node = self.program.nodes[nid]
        if not node.operands:
            return
        source = self.feed(node.operands[0])
        place = self.program.locate(nid)
        if place is None or source.KIND not in ("PropGet", "Index"):
            return
        value = self.program.new_slot(source.nid)
        inputs = [self.program.new_slot(n) for n in self.program.operand_nids(source)]
        if source.KIND == "PropGet":
            attrs = {"name": source.attrs["name"], "member": source.attrs["member"]}
            store = self.program.new_node("PropSet", origin=node.origin, attrs=attrs,
                                          operands=[inputs[0], value] + inputs[1:])
        else:
            store = self.program.new_node("IndexStore", origin=node.origin,
                                          operands=[inputs[0], value, inputs[1]])
        seq, index = place
        seq.items.insert(index + 1, store.nid)

    def class_name(self, origin, name, kinds):
        folded = _spelling(origin, name)
        for kind in kinds:
            for operation, _ in self.table.candidates(origin, (kind, folded)):
                shape = self.table.spelling(operation, self.target)
                if shape is not None and shape["kind"] in ("new", "class"):
                    return shape["cls"]
        return None

    def reference(self, node):
        name = self.named_global(node)
        if name is None or _spelling(node.origin, name) in self.classes:
            return
        bare = name.lstrip("\\")
        value = self.constants.get(bare)
        if value is not None and not self.program.depends_on(value, node.nid):
            self.replace(node, "Assign", [self.program.new_slot(value)])
            self.rewritten += 1
            return
        if node.origin == "js" and (bare[0].islower() or self.passed(node)):
            function = self.callable(node, ("call", bare))
            if function is not None:
                self.replace(node, "Assign", [self.program.new_slot(function)])
                self.rewritten += 1
                return
        for kind in CONTEXT_FREE_SCOPES:
            for operation, _ in self.table.candidates(node.origin, (kind, bare)):
                shape = self.table.spelling(operation, self.target)
                if shape is not None:
                    self.program.nodes[node.nid] = _rebuild(self.program, node, shape, {})
                    self.rewritten += 1
                    return
        found = self.class_name(node.origin, name, ("class", "new"))
        if found is None:
            self.missed(name)
            self.neutralise(node)
            return
        node.attrs["name"] = found
        node.attrs["scope"] = "global" if self.target == "js" else "constant"
        self.rewritten += 1

    def join_strings(self, node):
        if node.KIND in ("BinaryOp", "Assign") and self.types.binary(node, 0) == "string":
            node.attrs["op"] = "concat"

    def parent(self, node):
        name = node.attrs["parent"]
        if name is None or node.structural or _spelling(node.origin, name) in self.classes:
            return
        found = self.class_name(node.origin, name, ("new", "class"))
        if found is None or found in FINAL_CLASSES:
            self.missed(name)
            node.attrs["parent"] = self.table.spelling("class.object", self.target)["cls"]
            return
        node.attrs["parent"] = found
        self.rewritten += 1

    def handler(self, node):
        types = []
        for name in node.attrs["types"]:
            found = None
            if isinstance(name, str) and _spelling(node.origin, name) not in self.classes:
                found = self.class_name(node.origin, name, ("class", "new"))
                if found is None:
                    self.missed(name)
                else:
                    self.rewritten += 1
            types.append(name if found is None else found)
        node.attrs["types"] = list(dict.fromkeys(types))


def adapt_builtins(program, target, rng=None):
    if target not in LANGUAGES:
        raise ValueError(f"unknown language {target!r}")
    return Adapter(program, target).run()


class Pool:
    def __init__(self):
        self.programs = {language: [] for language in LANGUAGES}
        self.rng = None
        self._index = {}
        self._extracted = {}

    @classmethod
    def from_programs(cls, programs):
        pool = cls()
        for program in programs:
            pool.programs[program.origin].append(program)
        return pool

    @classmethod
    def load(cls, directory, limit=None):
        groups = {}
        for path in sorted(Path(directory).rglob("*.json")):
            groups.setdefault(path.parent, []).append(path)
        ordered = [p for row in zip_longest(*groups.values()) for p in row if p is not None]
        loaded = []
        for path in ordered:
            if limit is not None and len(loaded) >= limit:
                break
            try:
                loaded.append(Program.load(path))
            except (AttributeError, KeyError, TypeError, ValueError):
                continue
        return cls.from_programs(loaded)

    def seeded(self, rng):
        view = copy.copy(self)
        view.rng = rng
        return view

    def sample(self, target, category, rng, want_value=True):
        tiers = self._tiers(target, category, want_value)
        if not tiers:
            return None
        names = list(tiers)
        bounds = list(accumulate(TIER_WEIGHTS[n] for n in names))
        tier = tiers[names[bisect.bisect_right(bounds, rng.randrange(bounds[-1]))]]
        position, nid = tier[rng.randrange(len(tier))]
        return self._extract(target, position, nid), nid

    def _tiers(self, target, category, want_value):
        key = (target, category, want_value)
        if key not in self._index:
            tiers = {}
            for position, program in enumerate(self.programs[target]):
                for nid, tier in _donors(program, target, category):
                    if program.nodes[nid].VALUE or not want_value:
                        tiers.setdefault(tier, []).append((position, nid))
            self._index[key] = {name: tiers[name] for name in TIER_WEIGHTS if name in tiers}
        return self._index[key]

    def _extract(self, target, position, nid):
        key = (target, position, nid)
        if key not in self._extracted:
            donor = self.programs[target][position].clone()
            body = donor.seq_of(nid)
            if body is not None:
                donor.detach(body)
            donor.library.append(donor.root)
            donor.root = Seq(None, [nid if body is None else body])
            if body is None:
                for place in donor.sequences(library=True):
                    if place.seq is not donor.root:
                        place.seq.items = [i for i in place.seq.items if i != nid]
            donor.prune()
            self._extracted[key] = donor
        return self._extracted[key]


def _native(node, target):
    if node.origin != target or not node.is_native(target):
        return False
    if node.KIND == "VarRef":
        return node.attrs["scope"] in CONTEXT_FREE_SCOPES \
            and builtins().names(target, node.attrs["name"]) \
            and not builtins().harness(target, "global", node.attrs["name"])
    if node.KIND == "Call" and node.attrs["name"] in DIRECT_EXITS:
        return False
    if node.KIND in NAMED_BY:
        name = node.attrs[NAMED_BY[node.KIND]]
        return name != "__super" and (name is None or not builtins().harness(
            target, node.KIND.replace("Call", "").lower() or "call", name))
    if node.KIND == "Opaque":
        return node.attrs["is_expr"]
    return node.attrs.get("cls") != "__super"


def _closure(program, starts, target, limit, inside=frozenset()):
    seen = set()
    stack = list(starts)
    while stack:
        nid = stack.pop()
        if nid in seen:
            continue
        seen.add(nid)
        if len(seen) > limit:
            return None
        node = program.nodes[nid]
        if not _native(node, target):
            return None
        if nid not in inside:
            if node.CATEGORY != "data" or node.structural or node.NEEDS is not None:
                return None
        elif any(link not in inside for link in node.structural):
            return None
        stack.extend(program.operand_nids(node))
    return seen


def _tier(node):
    if node.DIALECT is not None:
        return "dialect"
    if node.KIND in CALL_KINDS:
        return "call"
    if node.KIND in COMPOSITE_KINDS and node.operands:
        return "composite"
    return "literal" if node.KIND in ("Literal",) + COMPOSITE_KINDS else "other"


def _donors(program, target, category):
    if category == "control":
        for place in program.sequences(library=True):
            seq = place.seq
            if seq.role != "body":
                continue
            node = program.nodes[seq.head]
            if any(program.nodes[n].KIND in CHAINED for n in node.structural):
                continue
            inside = set()
            for inner in seq.walk():
                inside.add(inner.seq.head)
                inside.update(i for i in inner.seq.items if not isinstance(i, Seq))
            if len(inside) <= CONTROL_CLOSURE and _closure(
                    program, inside, target, CONTROL_CLOSURE, inside) is not None:
                yield seq.head, _tier(node)
        return
    for nid in sorted(program.nodes):
        node = program.nodes[nid]
        if node.CATEGORY == category and _closure(
                program, (nid,), target, DATA_CLOSURE,
                frozenset() if category == "data" else frozenset((nid,))) is not None:
            yield nid, _tier(node)


def _substitute(node, target, program, pool):
    if not isinstance(pool, Pool):
        return None
    rng = pool.rng or random.Random(f"{target}:{node.KIND}:{node.nid}")
    donor = pool.sample(target, "data", rng)
    if donor is None:
        return None
    source, nid = donor
    remap = program.absorb(source)
    kept = []
    for feed in dict.fromkeys(program.operand_nids(node)):
        if program.nodes[feed].CATEGORY == "data" and program.locate(feed) is None:
            kept.append(program.nodes[feed])
    slot = program.new_slot(remap["nodes"][nid])
    return kept + [KINDS["Assign"](node.nid, node.origin, node.var, [slot])]


def _enclosing_def(program, nid):
    parents = {}
    listed = {}
    for place in program.sequences(library=True):
        parents[id(place.seq)] = place.parent
        for item in place.seq.items:
            if isinstance(item, Seq):
                if item.role == "body":
                    listed[item.head] = place.seq
            else:
                listed[item] = place.seq
    seen = set()
    stack = [nid]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        seq = listed.get(current)
        if seq is None:
            stack.extend(user for user, _ in program.users(current))
            continue
        while seq is not None:
            head = None if seq.head is None else program.nodes[seq.head]
            if head is not None and head.KIND in ("Func", "Method"):
                return head, seq
            if seq.isolated:
                break
            seq = parents[id(seq)]
    return None


def _calls_with_block(program, definition):
    name = definition.attrs["name"]
    for node in program.nodes.values():
        if not node.attrs.get("block"):
            continue
        count = len(node.operands) - 1
        if definition.KIND == "Func":
            if node.KIND == "Call" and node.structural == [definition.nid]:
                yield count
        elif node.KIND == "MethodCall" and node.attrs["name"] == name:
            yield count - 1
        elif node.KIND in ("New", "StaticCall") and node.structural == definition.structural \
                and name == node.attrs.get("name", "__constructor"):
            yield count


def _block_param(program, definition, seq):
    params = [program.nodes[i] for i in seq.items if not isinstance(i, Seq)
              and program.nodes[i].KIND == "Param"
              and program.nodes[i].structural == [definition.nid]]
    for param in params:
        if param.attrs["role"] == "block":
            return param
    if any(p.attrs["role"] != "positional" or p.operands for p in params):
        return None
    if len(params) not in _calls_with_block(program, definition):
        return None
    null = program.new_node("Literal", origin=definition.origin,
                            attrs={"type": "special", "value": "NULL"})
    param = program.new_node("Param", origin=definition.origin, structural=(definition.nid,),
                             operands=(program.new_slot(null.nid),), attrs={"role": "block"})
    index = seq.items.index(params[-1].nid) + 1 if params else 0
    seq.items.insert(index, param.nid)
    return param


def _resolve_typeof(node, target, program, pool):
    found = _spell(program, node, "type.name", target, node.operands)
    return None if found is None else [found]


def _resolve_yield(node, target, program, pool):
    enclosing = _enclosing_def(program, node.nid)
    param = None if enclosing is None else _block_param(program, *enclosing)
    if param is None:
        return _substitute(node, target, program, pool)
    operands = [program.new_slot(param.nid)] + node.operands
    return [KINDS["Call"](node.nid, node.origin, node.var, operands, (), {"dynamic": True})]


def _resolve_range(node, target, program, pool):
    parts = node.degrade(target, program)
    if parts is not None:
        return parts
    low, high = node.operands
    feeds = [program.nodes[program.slots[s]] for s in (low, high)]
    values = [f.attrs["value"] if f.KIND == "Literal" and f.attrs["type"] in ("int", "bigint")
              else None for f in feeds]
    special = any(f.KIND == "Literal" and f.attrs["type"] == "special" for f in feeds)
    wide = None not in values and abs(values[1] - values[0]) > RANGE_SPAN
    if not wide and not special:
        if node.attrs["exclusive"] and Types(program).of(feeds[1].nid) == "number":
            one = program.new_node("Literal", origin=node.origin,
                                   attrs={"type": "int", "value": 1})
            last = program.new_node("BinaryOp", origin=node.origin, attrs={"op": "sub"},
                                    operands=(high, program.new_slot(one.nid)))
            high = program.new_slot(last.nid)
        found = _spell(program, node, "array.range", target, (low, high))
        if found is not None:
            return [found]
    return [KINDS["ArrayLit"](node.nid, node.origin, node.var, node.operands)]


def _resolve_varvar(node, target, program, pool):
    if len(node.operands) < 2:
        return _substitute(node, target, program, pool)
    name = program.slots[node.operands[0]]
    table = program.new_node("MapLit", origin=node.origin, operands=node.operands)
    operands = (program.new_slot(table.nid), program.new_slot(name))
    return [KINDS["Index"](node.nid, node.origin, node.var, operands)]


RESOLVERS = {
    "TypeOf": _resolve_typeof,
    "BlockYield": _resolve_yield,
    "Range": _resolve_range,
    "VarVar": _resolve_varvar,
    "GenYield": _substitute,
    "Opaque": _substitute,
}


def resolve(node, target, program, pool):
    resolver = RESOLVERS.get(node.KIND)
    if resolver is None or node.is_native(target):
        return None
    return resolver(node, target, program, pool)


def prepare(program, target, pool=None, rng=None):
    prepared = program.clone()
    adapt_builtins(prepared, target, rng)
    if pool is not None and rng is not None:
        pool = pool.seeded(rng)
    adapt(prepared, target, resolve, pool)
    prepared.prune()
    problems = validate(prepared)
    if problems:
        raise ValueError("prepared program is invalid: " + "; ".join(problems))
    return prepared


def corpus_paths(root, language, sample, seed):
    paths = sorted(p for p in (Path(root) / language).glob("*.json"))
    if sample and sample < len(paths):
        paths = sorted(random.Random(f"{seed}:{language}").sample(paths, sample))
    return paths


def measure(root, sample=None, seed=0):
    totals = {}
    for origin in LANGUAGES:
        for path in corpus_paths(root, origin, sample, seed):
            program = Program.load(path)
            for target in LANGUAGES:
                if target == origin:
                    continue
                counts = adapt_builtins(program.clone(), target)
                total = totals.setdefault((origin, target), [0, 0, Counter()])
                total[0] += counts["rewritten"]
                total[1] += counts["approximated"]
                total[2].update(counts["unmapped"])
    return totals


def coverage_report(totals, top):
    lines = ["| origin | target | rewritten | of these to a constant or a plain copy | unmapped "
             "| distinct unmapped | rewritten % |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    names = []
    for (origin, target), (rewritten, plain, unmapped) in totals.items():
        missed = sum(unmapped.values())
        share = 100 * rewritten / max(1, rewritten + missed)
        lines.append(f"| {origin} | {target} | {rewritten} | {plain} | {missed} | {len(unmapped)} "
                     f"| {share:.1f} |")
        shown = sorted(unmapped.items(), key=lambda entry: (-entry[1], entry[0]))[:top]
        names.append(f"Unmapped {origin} -> {target}: "
                     + ", ".join(f"`{name}` {count}" for name, count in shown))
    return "\n".join(lines + [""] + names)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m lifting.degrade")
    parser.add_argument("--coverage", metavar="DIR", required=True)
    parser.add_argument("--sample", type=int, default=3000)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--top", type=int, default=30)
    options = parser.parse_args(argv)
    print(coverage_report(measure(options.coverage, options.sample, options.seed), options.top))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

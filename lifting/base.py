import re
import sys
from abc import ABC, abstractmethod
from collections import namedtuple

from nodes import registry
from nodes.base import KINDS, LANGUAGES
from nodes.program import Seq

CHAINS = {"If": ("ElseIf", "Else"), "Try": ("Catch", "Finally")}
CHAIN_MEMBERS = {member for members in CHAINS.values() for member in members}
SINGLE = ("Else", "Finally")
CASES = ("Case", "Default")
LOOPS = ("While", "DoWhile", "For", "ForEach")
FRAMES = ("Func", "Closure", "Method", "Block")
CONSTANT_KINDS = ("Literal", "ArrayLit", "MapLit", "UnaryOp", "BinaryOp", "VarRef", "Symbol",
                  "RegexLit", "MagicConst", "Range")
HANDLED_BY_BASE = ("Param",)
ADAPT_ROUNDS = 8
RECURSION = 100000
RAW_NEWLINE = "\ue000"

Cond = namedtuple("Cond", "pre expr")
Step = namedtuple("Step", "exprs stmts")
Callee = namedtuple("Callee", "kind text")
ParamText = namedtuple("ParamText", "node role name key default by_ref type first used")
PropText = namedtuple("PropText", "name member visibility default")
BlockText = namedtuple("BlockText", "node params body")


class LiftError(Exception):
    pass


class Emitter(ABC):
    language = None
    indent = "    "
    toplevel_return = False
    inline_literals = False
    isolated_kinds = frozenset(("Func", "Method", "Class"))
    toplevel_kinds = frozenset()

    @abstractmethod
    def prelude(self):
        ...

    def epilogue(self):
        return ""

    @abstractmethod
    def var_name(self, var):
        ...

    @abstractmethod
    def spell_op(self, op):
        ...

    @abstractmethod
    def spell_special(self, token):
        ...

    @abstractmethod
    def assign(self, name, expr, first):
        ...

    @abstractmethod
    def assign_expr(self, name, expr):
        ...

    def func_ref(self, name):
        return name

    def class_ref(self, name):
        return name

    def member_name(self, name):
        clean = re.sub(r"[^A-Za-z0-9_]", "_", name) or "_"
        return f"_{clean}" if clean[0].isdigit() else clean

    def def_name(self, node):
        name = self.member_name(node.attrs["name"])
        if node.origin == self.language:
            return name
        return f"{name}_{node.nid}"


def missing_emitters(emitter):
    missing = []
    for kind in registry.core_kinds() + registry.dialect_kinds(emitter.language):
        if kind in HANDLED_BY_BASE:
            continue
        category = KINDS[kind].CATEGORY
        if category == "control":
            missing.extend(f"{verb}_{kind}" for verb in ("open", "close")
                           if not callable(getattr(emitter, f"{verb}_{kind}", None)))
        elif category == "jump" or kind == "Print":
            if not callable(getattr(emitter, f"emit_{kind}", None)):
                missing.append(f"emit_{kind}")
        elif kind == "Spread":
            if not callable(getattr(emitter, "expr_Spread", None)):
                missing.append("expr_Spread")
        elif not callable(getattr(emitter, f"emit_{kind}", None)) \
                and not callable(getattr(emitter, f"expr_{kind}", None)):
            missing.append(f"expr_{kind}")
    return missing


def _drop(program, node):
    null = KINDS["Literal"](node.nid, node.origin, node.var,
                            attrs={"type": "special", "value": "NULL"})
    if node.CATEGORY != "control":
        program.replace(node.nid, [null])
        return
    seq = program.seq_of(node.nid)
    program.nodes[node.nid] = null
    if seq is None:
        return
    parent = program.parent_of(seq)
    if parent is None:
        seq.head = None
        seq.role = None
        return
    index = next(i for i, item in enumerate(parent.items) if item is seq)
    parent.items[index:index + 1] = [node.nid] + seq.items


def adapt(program, target, resolver=None, pool=None):
    for _ in range(ADAPT_ROUNDS):
        foreign = [n for n in sorted(program.nodes) if not program.nodes[n].is_native(target)]
        if not foreign:
            return program
        for nid in foreign:
            node = program.nodes[nid]
            if node.is_native(target):
                continue
            parts = None
            if resolver is not None:
                parts = resolver(node, target, program, pool)
            if parts is None:
                parts = node.degrade(target, program)
            if parts is None:
                _drop(program, node)
            else:
                program.replace(nid, parts)
    for nid in sorted(program.nodes):
        if not program.nodes[nid].is_native(target):
            _drop(program, program.nodes[nid])
    return program


class Frame:
    def __init__(self, node, region, barrier, parent):
        self.node = node
        self.kind = node.KIND if node is not None else None
        self.region = region
        self.barrier = barrier
        self.parent = parent
        self.blocks = [BlockScope()]
        self.defined = set()
        self.pending = set()
        self.captured = {}
        self.targets = []
        self.rescues = 0

    def chain(self):
        frame = self
        while frame is not None:
            yield frame
            frame = frame.parent


class BlockScope:
    def __init__(self):
        self.lines = []
        self.emitted = set()


class Target:
    def __init__(self, node):
        self.node = node
        self.kind = node.KIND
        self.labelled = False


class Ctx:
    def __init__(self, lifter, node, texts=(), first=False):
        self._lifter = lifter
        self._texts = list(texts)
        self._cond = None
        self._step = None
        self.node = node
        self.program = lifter.program
        self.emitter = lifter.emitter
        self.first = first
        self.name = lifter.emitter.var_name(node.var)
        self.used = lifter.is_used(node.nid)
        self.captures = []
        self.chain_prev = None
        self.chain_next = None
        self.level = None
        self.target_kind = None
        self.label = None
        frame = lifter.frame
        self.frame_kind = frame.kind
        self.in_method = any(f.kind == "Method" for f in frame.chain())

    def arg(self, role):
        found = self.args(role)
        return found[0] if found else None

    def args(self, role="args"):
        indexes = self.node.role_indexes(role)
        if self.node.attrs.get("dynamic") and role == "args":
            indexes = indexes[1:]
        if role == "args" and self._lifter.deferred_block(self.node) is not None:
            indexes = indexes[:-1]
        return [self._texts[i] for i in indexes]

    def operand(self, role, position=0):
        indexes = self.node.role_indexes(role)
        if position >= len(indexes):
            return None
        return self.program.nodes[self.program.slots[self.node.operands[indexes[position]]]]

    def callee(self):
        attrs = self.node.attrs
        if attrs.get("dynamic"):
            return Callee("value", self._texts[0])
        if self.node.structural:
            return Callee("defined", self._lifter.names[self.node.structural[0]])
        if attrs.get("cls") == "__super":
            return Callee("super", "__super")
        return Callee("builtin", attrs["cls"] if "cls" in attrs else attrs["name"])

    def parent_class(self):
        if self.node.structural:
            return Callee("defined", self._lifter.names[self.node.structural[0]])
        if self.node.attrs["parent"] is None:
            return None
        return Callee("builtin", self.node.attrs["parent"])

    def def_name(self):
        return self._lifter.names[self.node.nid]

    def params(self):
        return self._lifter.param_texts(self.node.nid)

    def props(self):
        found = []
        for prop in self.node.attrs["props"]:
            default = None
            if prop["default"] is not None:
                default = self._lifter.constant(self.node.operands[prop["default"]])
            found.append(PropText(prop["name"], prop["member"], prop["visibility"], default))
        return found

    def cond(self):
        return self._cond

    def step(self):
        return self._step

    def block(self):
        return self._lifter.block_text(self.node)

    def raw(self, text):
        return text.replace("\n", RAW_NEWLINE)

    def indent(self, text):
        return self._lifter.indented(text)


class Lifter:
    def __init__(self, program, target, emitter, hoist):
        self.program = program
        self.target = target
        self.emitter = emitter
        self.hoist = hoist
        self.missing = set()
        self.done = set()
        self.progress = set()
        self.bodies = {}
        self.params = {}
        self.listed = set()
        self.regions = {}
        self.uses = {}
        self.blocks = {}
        self.first_params = {}
        self.prepared = {}
        self._index()
        self._name_definitions()
        self.frame = Frame(None, None, True, None)

    def _index(self):
        program = self.program
        for seq in [program.root] + program.library:
            self._index_seq(seq, None if seq is program.root else -1)
        for node in program.nodes.values():
            for slot in node.operands:
                nid = program.slots[slot]
                self.uses[nid] = self.uses.get(nid, 0) + 1
        for node in program.nodes.values():
            if not node.attrs.get("block") or not node.operands:
                continue
            block = program.slots[node.operands[-1]]
            if program.nodes[block].KIND == "Block" and self.uses[block] == 1 \
                    and block in self.bodies:
                self.blocks[block] = node.nid
        self.group_size = {}
        for node in program.nodes.values():
            self.group_size[node.var] = self.group_size.get(node.var, 0) + 1

    def _index_seq(self, seq, region):
        node = self.program.nodes.get(seq.head)
        if node is not None and seq.role == "body":
            self.bodies[seq.head] = seq
            if node.KIND in FRAMES:
                region = node.nid
        for item in seq.items:
            if isinstance(item, Seq):
                self._index_seq(item, region)
                nid = item.head
                if nid is None or item.role != "body":
                    continue
            else:
                nid = item
            self.listed.add(nid)
            entry = self.program.nodes[nid]
            if entry.VALUE:
                self.regions.setdefault(entry.var, set()).add(region)
            if entry.KIND == "Param" and entry.structural == [seq.head]:
                self.params.setdefault(seq.head, []).append(nid)

    def _name_definitions(self):
        taken = set()
        self.names = {}
        for nid in sorted(self.program.nodes):
            node = self.program.nodes[nid]
            if node.KIND not in ("Func", "Class"):
                continue
            name = self.emitter.def_name(node)
            if name.lower() in taken:
                name = f"{name}_{nid}"
            while name.lower() in taken:
                name = f"{name}_"
            taken.add(name.lower())
            self.names[nid] = name

    def is_used(self, nid):
        return self.uses.get(nid, 0) > 0 or self.group_size[self.program.nodes[nid].var] > 1

    def named(self, nid):
        return nid in self.listed or self.group_size[self.program.nodes[nid].var] > 1

    def indented(self, text):
        return "\n".join(self.emitter.indent + line if line else line
                         for line in text.split("\n")) if text else ""

    def line(self, text):
        if text:
            self.frame.blocks[-1].lines.append(text)

    def at_top(self):
        return self.frame.parent is None and len(self.frame.blocks) == 1

    def run(self):
        for nid in sorted(self.hoist):
            self.define(nid)
        self.items(self.program.root)
        parts = [self.emitter.prelude()] + self.frame.blocks[0].lines + [self.emitter.epilogue()]
        return "\n".join(p for p in parts if p).replace(RAW_NEWLINE, "\n") + "\n"

    def items(self, seq):
        chains = {}
        members = set()
        heads = {i.head for i in seq.items if isinstance(i, Seq) and i.role == "body"}
        for item in seq.items:
            if not isinstance(item, Seq) or item.head is None:
                continue
            node = self.program.nodes[item.head]
            if node.KIND in CHAIN_MEMBERS and node.structural[0] in heads:
                chains.setdefault(node.structural[0], []).append(item)
                members.add(id(item))
        for item in list(seq.items):
            if not isinstance(item, Seq):
                self.item(item, seq.head)
            elif item.head is None:
                self.items(item)
            elif id(item) not in members and not (item.head == seq.head and item.is_header()):
                self.sequence(item, chains.get(item.head, []))

    def item(self, nid, owner):
        node = self.program.nodes[nid]
        if node.KIND == "Param" and node.structural == [owner]:
            return
        if node.KIND == "Spread":
            self.resolve(node.operands[0])
            return
        if self.group_size[node.var] == 1 and any(nid in b.emitted for b in self.frame.blocks):
            return
        self.emit(nid)

    def sequence(self, seq, chain):
        node = self.program.nodes[seq.head]
        kind = node.KIND
        if kind in ("Func", "Class"):
            self.define(seq.head)
        elif kind in ("Closure", "Block"):
            if seq.head not in self.blocks \
                    and not any(seq.head in b.emitted for b in self.frame.blocks):
                self.closure(seq.head)
        elif kind == "Method":
            return
        elif kind == "If":
            self.conditional(seq, chain)
        elif kind == "Try":
            self.attempt(seq, chain)
        elif kind == "Switch":
            self.switch(seq)
        elif kind in LOOPS:
            self.loop(seq)
        else:
            self.items(seq)

    def pushed(self, body):
        self.frame.blocks.append(BlockScope())
        try:
            body()
            return "\n".join(self.frame.blocks[-1].lines)
        finally:
            self.frame.blocks.pop()

    def assemble(self, node, ctx, body):
        opened = getattr(self.emitter, f"open_{node.KIND}")(node, ctx)
        closed = getattr(self.emitter, f"close_{node.KIND}")(node, ctx)
        return "\n".join(p for p in (opened, self.indented(body), closed) if p)

    def define(self, nid):
        if nid in self.done:
            return
        seq = self.bodies.get(nid)
        if seq is None:
            return
        node = self.program.nodes[nid]
        if node.KIND in self.emitter.toplevel_kinds and not self.at_top():
            self.missing.add(nid)
            return
        self.done.add(nid)
        self.frame.blocks[-1].emitted.add(nid)
        if node.KIND == "Class":
            self.klass(seq, node)
        else:
            body, frame = self.function(seq, node)
            ctx = self.function_ctx(node, frame)
            self.line(self.assemble(node, ctx, body))

    def need(self, nid):
        if nid not in self.done:
            if nid not in self.bodies:
                return
            if self.at_top():
                self.define(nid)
            elif nid not in self.hoist:
                self.missing.add(nid)
            return
        for frame in self.frame.chain():
            if any(nid in b.emitted for b in frame.blocks):
                return
        self.missing.add(nid)

    def bind_param(self, nid):
        node = self.program.nodes[nid]
        owner = self.program.nodes[node.structural[0]]
        if owner.KIND in FRAMES:
            self.first_params[nid] = node.var not in self.frame.defined
            self.frame.defined.add(node.var)
        else:
            self.first_params[nid] = self.define_var(node)
        self.frame.blocks[-1].emitted.add(nid)

    def param_texts(self, owner):
        found = []
        for nid in self.params.get(owner, []):
            node = self.program.nodes[nid]
            default = self.constant(node.operands[0]) if node.operands else None
            found.append(ParamText(node, node.attrs["role"], self.emitter.var_name(node.var),
                                   node.attrs["name"], default, node.attrs["by_ref"],
                                   node.attrs["type"], self.first_params.get(nid, True),
                                   self.is_used(nid)))
        return found

    def function(self, seq, node):
        barrier = seq.isolated or node.KIND in self.emitter.isolated_kinds
        frame = Frame(node, node.nid, barrier, self.frame)
        outer = self.frame
        self.frame = frame
        try:
            for nid in self.params.get(node.nid, []):
                self.bind_param(nid)
            self.items(seq)
            return "\n".join(frame.blocks[0].lines), frame
        finally:
            self.frame = outer

    def function_ctx(self, node, frame, first=False):
        ctx = Ctx(self, node, first=first)
        ctx.captures = [self.emitter.var_name(v) for v in frame.captured]
        return ctx

    def closure(self, nid):
        seq = self.bodies.get(nid)
        node = self.program.nodes[nid]
        if seq is None or nid in self.progress:
            return
        self.progress.add(nid)
        self.frame.pending.add(node.var)
        try:
            body, frame = self.function(seq, node)
            first = self.define_var(node)
            ctx = self.function_ctx(node, frame, first)
            self.line(self.assemble(node, ctx, body))
            self.frame.blocks[-1].emitted.add(nid)
        finally:
            self.frame.pending.discard(node.var)
            self.progress.discard(nid)

    def deferred_block(self, node):
        if not node.attrs.get("block") or not node.operands:
            return None
        nid = self.program.slots[node.operands[-1]]
        return nid if self.blocks.get(nid) == node.nid else None

    def block_text(self, node):
        nid = self.deferred_block(node)
        if nid is None:
            return None
        if nid not in self.prepared:
            raise LiftError("block text requested outside its call")
        return self.prepared[nid]

    def prepare_block(self, node):
        nid = self.deferred_block(node)
        if nid is None:
            return
        body, _ = self.function(self.bodies[nid], self.program.nodes[nid])
        self.prepared = {**self.prepared,
                         nid: BlockText(self.program.nodes[nid], self.param_texts(nid), body)}

    def klass(self, seq, node):
        if node.structural:
            self.need(node.structural[0])
        methods = []
        others = Seq(None)
        for item in seq.items:
            if isinstance(item, Seq) and item.head is not None \
                    and self.program.nodes[item.head].KIND == "Method":
                methods.append(item)
            else:
                others.items.append(item)
        barrier = seq.isolated or "Class" in self.emitter.isolated_kinds
        outer = self.frame
        frame = Frame(node, -2, barrier, outer)
        self.frame = frame
        try:
            for method in methods:
                head = self.program.nodes[method.head]
                body, inner = self.function(method, head)
                self.line(self.assemble(head, self.function_ctx(head, inner), body))
            body = "\n".join(frame.blocks[0].lines)
        finally:
            self.frame = outer
        self.line(self.assemble(node, self.function_ctx(node, frame), body))
        self.items(others)

    def arranged(self, kind, chain):
        ordered = []
        for member in CHAINS[kind]:
            found = [s for s in chain if self.program.nodes[s.head].KIND == member]
            ordered.extend(found[:1] if member in SINGLE else found)
        return ordered

    def linked(self, seqs, conds, texts):
        parts = []
        heads = [self.program.nodes[s.head] for s in seqs]
        for position, seq in enumerate(seqs):
            node = heads[position]

            def fill(seq=seq, node=node):
                for nid in self.params.get(node.nid, []):
                    self.bind_param(nid)
                rescue = node.KIND == "Catch"
                self.frame.rescues += rescue
                self.items(seq)
                self.frame.rescues -= rescue

            body = self.pushed(fill)
            ctx = Ctx(self, node, texts.get(node.nid, ()))
            ctx._cond = conds.get(node.nid)
            ctx.chain_prev = heads[position - 1] if position else None
            ctx.chain_next = heads[position + 1] if position + 1 < len(heads) else None
            parts.append(self.assemble(node, ctx, body))
        self.line("\n".join(parts))

    def conditional(self, seq, chain):
        seqs = [seq] + self.arranged("If", chain)
        conds = {}
        texts = {}
        for member in seqs:
            node = self.program.nodes[member.head]
            if not node.operands:
                continue
            header = member.header("cond")
            text = self.try_inline_cond(node, header) if member is not seq else None
            if text is None:
                if header is not None:
                    self.items(Seq(None, header.items))
                text = self.resolve(node.operands[0])
            conds[node.nid] = Cond("", text)
            texts[node.nid] = [text]
        self.linked(seqs, conds, texts)

    def attempt(self, seq, chain):
        self.linked([seq] + self.arranged("Try", chain), {}, {})

    def switch(self, seq):
        node = self.program.nodes[seq.head]
        cases = []
        default = False
        for item in seq.items:
            kind = self.program.nodes[item.head].KIND \
                if isinstance(item, Seq) and item.head is not None else None
            if kind == "Default" and default:
                continue
            default = default or kind == "Default"
            if kind in CASES:
                cases.append(item)
        others = Seq(None, [i for i in seq.items if not (
            isinstance(i, Seq) and i.head is not None
            and self.program.nodes[i.head].KIND in CASES)])
        self.items(others)
        subject = self.resolve(node.operands[0])
        tests = {}
        for case in cases:
            head = self.program.nodes[case.head]
            if head.operands:
                text = self.try_inline_cond(head, None)
                tests[head.nid] = self.resolve(head.operands[0]) if text is None else text
        target = Target(node)
        self.frame.targets.append(target)
        parts = []
        heads = [self.program.nodes[c.head] for c in cases]
        for position, case in enumerate(cases):
            head = heads[position]
            body = self.pushed(lambda case=case: self.items(case))
            text = tests.get(head.nid)
            ctx = Ctx(self, head, [text] if text is not None else ())
            ctx._cond = Cond("", text)
            ctx.chain_prev = heads[position - 1] if position else None
            ctx.chain_next = heads[position + 1] if position + 1 < len(heads) else None
            parts.append(self.assemble(head, ctx, body))
        self.frame.targets.pop()
        ctx = Ctx(self, node, [subject])
        ctx._cond = Cond("", subject)
        ctx.label = f"L{node.nid}" if target.labelled else None
        self.line(self.assemble(node, ctx, "\n".join(parts)))

    def loop(self, seq):
        node = self.program.nodes[seq.head]
        init = seq.header("init")
        header = seq.header("cond")
        step = seq.header("step")
        if init is not None:
            self.items(Seq(None, init.items))
        texts = []
        inlined = None
        if node.KIND == "ForEach":
            texts = [self.resolve(node.operands[0], mutates=node.attrs["by_ref"])]
        elif node.KIND in ("While", "For") and node.operands:
            inlined = self.try_inline_cond(node, header)
        target = Target(node)
        self.frame.targets.append(target)
        result = {"cond": Cond("", inlined)}
        outer = self.frame.blocks[-1]

        def late_cond():
            scope = self.frame.blocks[-1]
            kept = scope.lines
            scope.lines = []
            if header is not None:
                self.items(Seq(None, header.items))
            expr = self.resolve(node.operands[0]) if node.operands else None
            result["cond"] = Cond("\n".join(scope.lines), expr)
            scope.lines = kept

        def fill():
            if node.KIND in ("While", "For") and inlined is None \
                    and (node.operands or header is not None):
                late_cond()
            for nid in self.params.get(node.nid, []):
                self.bind_param(nid)
            self.items(seq)
            if node.KIND == "DoWhile":
                text = self.try_inline_cond(node, header, outer)
                if text is None:
                    late_cond()
                else:
                    result["cond"] = Cond("", text)
            if node.KIND == "For":
                result["step"] = self.step_text(step, outer)

        body = self.pushed(fill)
        self.frame.targets.pop()
        ctx = Ctx(self, node, texts or [result["cond"].expr])
        ctx._cond = result["cond"]
        ctx._step = result.get("step")
        ctx.label = f"L{node.nid}" if target.labelled else None
        self.line(self.assemble(node, ctx, body))

    def step_text(self, step, outer):
        if step is None or not step.items:
            return Step([], "")
        accepted = {}
        if all(not isinstance(i, Seq) and self.can_inline(i, accepted) and i in accepted
               and (not self.uses.get(i) or self.group_size[self.program.nodes[i].var] > 1)
               for i in step.items):
            return Step([self.inline(i, outer) for i in step.items], "")
        scope = self.frame.blocks[-1]
        kept = scope.lines
        scope.lines = []
        self.items(Seq(None, step.items))
        text = "\n".join(scope.lines)
        scope.lines = kept
        return Step(None, text)

    def try_inline_cond(self, node, header, scope=None):
        nid = self.program.slots[node.operands[0]]
        accepted = {}
        if not self.can_inline(nid, accepted):
            return None
        if header is not None and any(isinstance(i, Seq) or i not in accepted
                                      for i in header.items):
            return None
        return self.inline(nid, scope or self.frame.blocks[-1])

    def can_inline(self, nid, accepted):
        if nid in accepted:
            return True
        node = self.program.nodes[nid]
        if node.KIND in ("Func", "Class"):
            return True
        if self.available(nid, commit=False):
            return True
        if node.CATEGORY != "data" or node.KIND in ("Param", "Spread") \
                or nid in self.progress or not self.legal(node) \
                or not callable(getattr(self.emitter, f"expr_{node.KIND}", None)) \
                or self.deferred_block(node) is not None:
            return False
        for index, slot in enumerate(node.operands):
            feed = self.program.slots[slot]
            if node.operand_spec(index).mutates and not (
                    self.available(feed, commit=False)
                    and self.program.nodes[feed].KIND not in ("Func", "Class")):
                return False
            if not self.can_inline(feed, accepted):
                return False
        accepted[nid] = True
        return True

    def inline(self, nid, scope):
        node = self.program.nodes[nid]
        if node.KIND in ("Func", "Class"):
            return self.reference(node)
        if self.available(nid):
            return self.emitter.var_name(node.var)
        for link in node.structural:
            self.need(link)
        texts = [self.inline(self.program.slots[s], scope) for s in node.operands]
        expr = getattr(self.emitter, f"expr_{node.KIND}")(node, Ctx(self, node, texts))
        if self.uses.get(nid, 0) > 1 or self.group_size[node.var] > 1:
            name = self.emitter.var_name(node.var)
            if self.define_var(node):
                self.predeclare(self.frame, node.var)
            expr = self.emitter.assign_expr(name, expr)
            scope.emitted.add(nid)
        return expr

    def constant(self, slot, depth=0):
        node = self.program.nodes[self.program.slots[slot]]
        expr = getattr(self.emitter, f"expr_{node.KIND}", None)
        if node.KIND not in CONSTANT_KINDS or not callable(expr) or depth > 50 \
                or (node.KIND == "VarRef" and node.attrs["scope"] != "constant"):
            return self.null()
        texts = [self.constant(s, depth + 1) for s in node.operands]
        return expr(node, Ctx(self, node, texts))

    def null(self):
        return self.emitter.spell_special("NULL")

    def available(self, nid, commit=True):
        node = self.program.nodes[nid]
        var = node.var
        named = self.named(nid)
        frame, crossed = self.owner(var)
        if frame is None or not (named or any(nid in b.emitted for b in frame.blocks)):
            return False
        if commit:
            self.capture(frame, crossed, var)
        return True

    def owner(self, var):
        found = None, []
        crossed = []
        for frame in self.frame.chain():
            if var in frame.defined:
                return frame, crossed
            if frame is not self.frame and self.expects(frame, var):
                found = frame, list(crossed)
            if frame.barrier:
                break
            crossed.append(frame)
        return found

    def expects(self, frame, var):
        return var in frame.pending or frame.region in self.regions.get(var, ())

    def predeclare(self, frame, var):
        text = self.emitter.assign(self.emitter.var_name(var), self.null(), True)
        frame.blocks[0].lines.insert(0, text)

    def capture(self, frame, crossed, var):
        if var not in frame.defined:
            self.predeclare(frame, var)
            frame.defined.add(var)
        for inner in crossed:
            inner.captured[var] = True

    def define_var(self, node):
        var = node.var
        frame, crossed = self.owner(var)
        if frame is not None:
            self.capture(frame, crossed, var)
            return False
        self.frame.defined.add(var)
        return True

    def reference(self, node):
        self.need(node.nid)
        name = self.names[node.nid]
        if node.KIND == "Func":
            return self.emitter.func_ref(name)
        return self.emitter.class_ref(name)

    def resolve(self, slot, mutates=False, spread=False):
        nid = self.program.slots[slot]
        node = self.program.nodes[nid]
        name = self.emitter.var_name(node.var)
        if node.KIND in ("Func", "Class"):
            text = self.reference(node)
            if not mutates:
                return text
            first = self.define_var(node)
            self.line(self.emitter.assign(name, text, first))
            return name
        if node.KIND == "Spread":
            if not spread:
                return self.resolve(node.operands[0], mutates)
            inner = self.resolve(node.operands[0])
            return self.emitter.expr_Spread(node, Ctx(self, node, [inner]))
        if self.available(nid):
            return name
        if self.emitter.inline_literals and node.KIND == "Literal" and not mutates \
                and not self.named(nid):
            return self.emitter.expr_Literal(node, Ctx(self, node))
        if node.KIND in ("Closure", "Block") and nid in self.bodies \
                and nid not in self.progress:
            self.closure(nid)
        elif node.CATEGORY == "data" and node.KIND != "Param" and nid not in self.progress:
            self.emit(nid)
        elif node.var not in self.frame.defined:
            first = self.define_var(node)
            self.line(self.emitter.assign(name, self.null(), first))
            if nid not in self.progress:
                self.frame.blocks[-1].emitted.add(nid)
        return name

    def legal(self, node):
        need = node.NEEDS
        frame = self.frame
        if need is None:
            return True
        if need == "function":
            return self.emitter.toplevel_return or any(f.kind in FRAMES for f in frame.chain())
        if need in ("generator", "async"):
            return frame.node is not None and bool(frame.node.attrs.get(need))
        if need == "def":
            for f in frame.chain():
                if f.kind in ("Func", "Method"):
                    return True
                if f.barrier:
                    return False
            return False
        if need == "rescue":
            return frame.rescues > 0
        return bool(frame.targets) or frame.kind == "Block"

    def aim(self, node, ctx):
        targets = self.frame.targets
        attrs = node.attrs
        proceed = node.KIND in ("Continue", "Redo") or attrs.get("jump") == "continue"
        level = attrs.get("level", 1)
        if level > len(targets):
            leaves = self.frame.kind in ("Block", "Closure") and node.KIND in ("Break", "Continue")
            level = 0 if leaves else len(targets)
        while proceed and level and targets[-level].kind == "Switch":
            level += 1
            if level > len(targets):
                level = 0
        if not level:
            if self.frame.kind == "Block":
                ctx.level = 1
                ctx.target_kind = "Block"
                return True
            return False
        target = targets[-level]
        plain = level == 1 or (proceed and all(t.kind == "Switch" for t in targets[-level + 1:]))
        ctx.level = level
        ctx.target_kind = target.kind
        if not plain:
            target.labelled = True
            ctx.label = f"L{target.node.nid}"
        return True

    def as_return(self, node):
        if self.frame.kind != "Closure" or node.KIND not in ("Break", "Continue"):
            return
        twin = KINDS["Return"](node.nid, node.origin, node.var, node.operands)
        texts = [self.resolve(s) for s in twin.operands]
        self.line(self.emitter.emit_Return(twin, Ctx(self, twin, texts)))

    def emit(self, nid):
        node = self.program.nodes[nid]
        self.progress.add(nid)
        try:
            if node.CATEGORY == "jump":
                self.emit_jump(node)
            else:
                self.emit_data(node)
        finally:
            self.progress.discard(nid)

    def texts(self, node):
        found = []
        block = self.deferred_block(node)
        last = len(node.operands) - 1
        for index, slot in enumerate(node.operands):
            if index == last and block is not None:
                found.append(None)
                continue
            spec = node.operand_spec(index)
            spread = spec.variadic and spec.role in ("args", "items") \
                and not (index == 0 and node.attrs.get("dynamic"))
            found.append(self.resolve(slot, spec.mutates, spread))
        return found

    def emit_jump(self, node):
        if node.NEEDS in ("breakable", "loop"):
            ctx = Ctx(self, node)
            if not self.aim(node, ctx):
                self.as_return(node)
                return
            ctx._texts = self.texts(node)
        else:
            if not self.legal(node):
                return
            ctx = Ctx(self, node, self.texts(node))
        self.line(getattr(self.emitter, f"emit_{node.KIND}")(node, ctx))

    def emit_data(self, node):
        name = self.emitter.var_name(node.var)
        if node.KIND == "Param" or not self.legal(node):
            text = self.resolve(node.operands[0]) if node.operands else self.null()
            first = self.define_var(node)
            self.line(self.emitter.assign(name, text, first))
        else:
            for link in node.structural:
                self.need(link)
            texts = self.texts(node)
            self.prepare_block(node)
            first = self.define_var(node)
            ctx = Ctx(self, node, texts, first)
            custom = getattr(self.emitter, f"emit_{node.KIND}", None)
            if custom is not None:
                text = custom(node, ctx)
                self.line(ctx.raw(text) if node.KIND == "Opaque" else text)
            else:
                expr = getattr(self.emitter, f"expr_{node.KIND}")(node, ctx)
                if node.KIND == "Opaque":
                    expr = ctx.raw(expr)
                self.line(self.emitter.assign(name, expr, first))
        self.frame.blocks[-1].emitted.add(node.nid)


def _complete_tries(program):
    for place in list(program.sequences(library=True)):
        seq = place.seq
        guarded = {program.nodes[i.head].structural[0] for i in seq.items
                   if isinstance(i, Seq) and i.head is not None
                   and program.nodes[i.head].KIND in CHAINS["Try"]}
        fresh = []
        for item in seq.items:
            fresh.append(item)
            if isinstance(item, Seq) and item.head is not None and item.role == "body" \
                    and program.nodes[item.head].KIND == "Try" and item.head not in guarded:
                origin = program.nodes[item.head].origin
                catch = program.new_node("Catch", origin=origin, structural=(item.head,))
                param = program.new_node("Param", origin=origin, structural=(catch.nid,),
                                         attrs={"role": "exception"})
                fresh.append(Seq(catch.nid, [param.nid], role="body"))
        seq.items = fresh


def lift(program, target, emitter, pool=None, resolver=None):
    if target not in LANGUAGES or emitter.language != target:
        raise LiftError(f"emitter for {emitter.language!r} cannot lift to {target!r}")
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(limit, RECURSION))
    try:
        work = adapt(program.clone(), target, resolver, pool)
        _complete_tries(work)
        hoist = set()
        while True:
            lifter = Lifter(work, target, emitter, hoist)
            text = lifter.run()
            if lifter.missing <= hoist:
                return text
            hoist = hoist | lifter.missing
    except RecursionError as error:
        raise LiftError("program is nested too deeply") from error
    finally:
        sys.setrecursionlimit(limit)


__all__ = ["BlockText", "Callee", "Cond", "Ctx", "Emitter", "LiftError", "ParamText", "PropText",
           "Step", "adapt", "lift", "missing_emitters"]

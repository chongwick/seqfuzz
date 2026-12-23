import math
from contextlib import contextmanager

from nodes.base import KINDS, LANGUAGES
from nodes.program import Program, Seq
from nodes.validate import validate
from translation.errors import TranslationError


class Scope:
    def __init__(self, seq, function, barrier):
        self.seq = seq
        self.function = function
        self.barrier = barrier
        self.names = {}


class Builder:
    def __init__(self, origin):
        if origin not in LANGUAGES:
            raise TranslationError(f"unknown origin {origin!r}")
        self.program = Program(origin)
        self.origin = origin
        self._scopes = [Scope(self.program.root, True, True)]
        self._bound = set()
        self._listed = set()
        self._funcs = {}
        self._classes = {}
        self._temps = 0

    @property
    def seq(self):
        return self._scopes[-1].seq

    def node(self, nid):
        return self.program.nodes[nid]

    def _new(self, kind, operands, structural, attrs):
        if kind not in KINDS:
            raise TranslationError(f"unknown KIND {kind}")
        if any(n not in self.program.nodes for n in operands):
            raise TranslationError(f"{kind} got an operand that is not a node: {list(operands)}")
        slots = [self.program.new_slot(n) for n in operands]
        return self.program.new_node(kind, operands=slots, structural=structural, attrs=attrs).nid

    def data(self, kind, operands=(), structural=(), **attrs):
        if kind in KINDS and KINDS[kind].CATEGORY == "control":
            raise TranslationError(f"{kind} is a control node; use control()")
        return self._new(kind, operands, structural, attrs)

    def control(self, kind, operands=(), structural=(), **attrs):
        if kind in KINDS and KINDS[kind].CATEGORY != "control":
            raise TranslationError(f"{kind} is not a control node; use data()")
        return self._new(kind, operands, structural, attrs)

    def jump(self, kind, operands=(), **attrs):
        return self.emit(self.data(kind, operands, **attrs))

    def set_operands(self, nid, operands):
        self.node(nid).operands = [self.program.new_slot(n) for n in operands]

    def literal(self, value):
        if value is None or isinstance(value, bool):
            token = {None: "NULL", True: "TRUE", False: "FALSE"}[value]
            return self.special(token)
        if isinstance(value, int):
            return self.data("Literal", type="int", value=value)
        if isinstance(value, float):
            if math.isnan(value):
                return self.special("NAN")
            if math.isinf(value):
                return self.special("INF" if value > 0 else "NEG_INF")
            if value == 0 and math.copysign(1, value) < 0:
                return self.special("NEG_ZERO")
            return self.data("Literal", type="float", value=value)
        if isinstance(value, str):
            return self.data("Literal", type="str", value=value)
        if isinstance(value, (bytes, bytearray)):
            return self.data("Literal", type="bytes", value=bytes(value).decode("latin-1"))
        raise TranslationError(f"no literal for {type(value).__name__}")

    def special(self, token):
        return self.data("Literal", type="special", value=token)

    def open_seq(self, head, isolated=None, role=None, lexical=True):
        node = self.node(head)
        role = role or "body"
        if role == "body":
            isolated = node.ISOLATED if isolated is None else isolated
            function = node.KIND in ("Func", "Closure", "Method", "Block", "Class")
        else:
            if self.seq.head != head:
                raise TranslationError(f"open the body of {node.KIND} before its {role} sequence")
            isolated = False
            function = False
        seq = Seq(head, isolated=isolated, role=role)
        self.seq.items.append(seq)
        self._scopes.append(Scope(seq, function, isolated or not lexical))
        return seq

    def close_seq(self):
        if len(self._scopes) == 1:
            raise TranslationError("close_seq without open_seq")
        return self._scopes.pop().seq

    @contextmanager
    def body(self, head, isolated=None, role=None, lexical=True):
        seq = self.open_seq(head, isolated, role, lexical)
        yield seq
        if self.seq is not seq:
            raise TranslationError("unbalanced open_seq inside body()")
        self.close_seq()

    def emit(self, nid):
        if self.node(nid).CATEGORY == "control":
            raise TranslationError("control nodes are placed by open_seq, not emit")
        if nid not in self._listed:
            self._listed.add(nid)
            self.seq.items.append(nid)
        return nid

    def param(self, owner, name=None, default=None, **attrs):
        if self.seq.head != owner:
            raise TranslationError("param must be called inside the body of its owner")
        if attrs.get("role") == "keyword":
            attrs["name"] = name
        nid = self.data("Param", () if default is None else (default,), (owner,), **attrs)
        self.emit(nid)
        if name is not None:
            self.bind(name, nid, local=self._scopes[-1].function)
        return nid

    def _find(self, name, through=False):
        for scope in reversed(self._scopes):
            if name in scope.names:
                return scope
            if scope.barrier and not through:
                return None
        return None

    def _function_scope(self):
        return next(s for s in reversed(self._scopes) if s.function)

    def _adoptable(self, nid):
        node = self.node(nid)
        return nid not in self._bound and node.KIND not in ("Func", "Class", "Spread")

    def bind(self, name, nid, local=False):
        if not self._adoptable(nid):
            nid = self.data("Assign", (nid,))
        node = self.node(nid)
        scope = None if local else self._find(name)
        inner = self._function_scope()
        if scope is None:
            scope = self._scopes[-1] if local else inner
        else:
            node.var = self.node(scope.names[name]).var
            if self._scopes.index(scope) < self._scopes.index(inner):
                scope = inner
        scope.names[name] = nid
        self._bound.add(nid)
        if node.CATEGORY == "data":
            self.emit(nid)
        return nid

    def declare(self, name, local=False):
        return self.bind(name, self.special("NULL"), local)

    def lookup(self, name):
        scope = self._find(name)
        return None if scope is None else scope.names[name]

    def lookup_outer(self, name):
        scope = self._find(name, through=True)
        return None if scope is None else scope.names[name]

    def capture(self, name, by_ref=False):
        inner = self._function_scope()
        outer = None
        for scope in reversed(self._scopes[:self._scopes.index(inner)]):
            if name in scope.names:
                outer = scope.names[name]
                break
            if scope.barrier:
                break
        if outer is None:
            return self.bind(name, self.special("NULL"), local=True)
        if by_ref:
            inner.names[name] = outer
            return outer
        return self.bind(name, self.data("Assign", (outer,)), local=True)

    def temp(self):
        self._temps += 1
        return f"%{self._temps}"

    def select(self, cond, then, otherwise):
        name = self.temp()
        self.declare(name, local=True)
        head = self.control("If", (cond,))
        with self.body(head):
            self.bind(name, then())
        tail = self.control("Else", (), (head,))
        with self.body(tail):
            self.bind(name, otherwise())
        return self.lookup(name)

    def short_circuit(self, op, left, right):
        if op not in ("and", "or", "coalesce"):
            raise TranslationError(f"{op} does not short-circuit")
        name = self.temp()
        self.bind(name, self.data("Assign", (left,)), local=True)
        value = self.lookup(name)
        if op == "or":
            value = self.data("UnaryOp", (value,), op="not")
        elif op == "coalesce":
            value = self.data("BinaryOp", (value, self.literal(None)), op="eq")
        with self.body(self.control("If", (value,))):
            self.bind(name, right())
        return self.lookup(name)

    def declare_func(self, name, nid):
        self._funcs[name] = nid

    def lookup_func(self, name):
        return self._funcs.get(name)

    def declare_class(self, name, nid):
        self._classes[name] = nid

    def lookup_class(self, name):
        return self._classes.get(name)

    def call(self, name, args=(), **attrs):
        func = self.lookup_func(name)
        return self.data("Call", args, () if func is None else (func,), name=name, **attrs)

    def new(self, cls, args=(), **attrs):
        nid = self.lookup_class(cls)
        return self.data("New", args, () if nid is None else (nid,), cls=cls, **attrs)

    def static_call(self, cls, name, args=(), **attrs):
        nid = self.lookup_class(cls)
        return self.data("StaticCall", args, () if nid is None else (nid,),
                         cls=cls, name=name, **attrs)

    def opaque(self, text, uses=(), is_expr=False):
        known = [n for n in uses if self.lookup(n) is not None]
        nid = self.data("Opaque", [self.lookup(n) for n in known], lang=self.origin,
                        text=text, names=known, is_expr=is_expr)
        return nid if is_expr else self.emit(nid)

    def finish(self):
        if len(self._scopes) != 1:
            raise TranslationError(f"{len(self._scopes) - 1} sequences left open")
        problems = validate(self.program)
        if problems:
            raise TranslationError("invalid SeqIR", problems)
        return self.program

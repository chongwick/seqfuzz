import json
from collections import namedtuple

from nodes.base import KINDS, Node, copy_value

VERSION = 1

Place = namedtuple("Place", "seq parent depth")


class Seq:
    def __init__(self, head=None, items=(), isolated=False, role=None):
        self.head = head
        self.items = list(items)
        self.isolated = isolated
        self.role = role

    def __repr__(self):
        return f"Seq({self.head}, {self.items}, {self.isolated}, {self.role})"

    def to_json(self):
        return {
            "head": self.head,
            "items": [i.to_json() if isinstance(i, Seq) else i for i in self.items],
            "isolated": self.isolated,
            "role": self.role,
        }

    @classmethod
    def from_json(cls, data):
        items = [cls.from_json(i) if isinstance(i, dict) else i for i in data["items"]]
        return cls(data["head"], items, data["isolated"], data["role"])

    def remap(self, mapping):
        items = [i.remap(mapping) if isinstance(i, Seq) else mapping[i] for i in self.items]
        head = None if self.head is None else mapping[self.head]
        return Seq(head, items, self.isolated, self.role)

    def copy(self):
        items = [i.copy() if isinstance(i, Seq) else i for i in self.items]
        return Seq(self.head, items, self.isolated, self.role)

    def walk(self, parent=None, depth=0):
        yield Place(self, parent, depth)
        for item in self.items:
            if isinstance(item, Seq):
                yield from item.walk(self, depth + 1)

    def is_header(self):
        return self.head is not None and self.role != "body"

    def header(self, role):
        for item in self.items:
            if isinstance(item, Seq) and item.head == self.head and item.role == role:
                return item
        return None


class Program:
    def __init__(self, origin, version=VERSION):
        self.version = version
        self.origin = origin
        self.nodes = {}
        self.slots = []
        self.root = Seq()
        self.library = []
        self._next = 0

    def __eq__(self, other):
        return isinstance(other, Program) and self.fields() == other.fields()

    __hash__ = None

    def _fresh(self):
        self._next += 1
        return self._next

    def add(self, node):
        self.nodes[node.nid] = node
        self._next = max(self._next, node.nid, node.var)
        return node

    def new_node(self, kind, origin=None, var=None, operands=(), structural=(), attrs=None):
        return self.add(KINDS[kind](self._fresh(), origin or self.origin, var, operands,
                                    structural, attrs))

    def new_slot(self, nid):
        if nid not in self.nodes:
            raise KeyError(f"no node {nid}")
        self.slots.append(nid)
        return len(self.slots) - 1

    def operand_nids(self, node):
        return [self.slots[s] for s in node.operands]

    def sequences(self, library=False):
        yield from self.root.walk()
        if library:
            for seq in self.library:
                yield from seq.walk()

    def seq_of(self, nid):
        for place in self.sequences(library=True):
            if place.seq.head == nid and place.seq.role == "body":
                return place.seq
        return None

    def parent_of(self, seq):
        for place in self.sequences(library=True):
            if place.seq is seq:
                return place.parent
        return None

    def locate(self, nid):
        for place in self.sequences(library=True):
            for index, item in enumerate(place.seq.items):
                if not isinstance(item, Seq) and item == nid:
                    return place.seq, index
        return None

    def data_nodes(self):
        return [self.nodes[n] for n in sorted(self.nodes) if self.nodes[n].CATEGORY == "data"]

    def value_nodes(self):
        return [self.nodes[n] for n in sorted(self.nodes) if self.nodes[n].VALUE]

    def control_seqs(self):
        return [p.seq for p in self.sequences() if p.seq.role == "body"]

    def visible_data(self, seq, index=None):
        chain = {id(p.seq): p.parent for p in self.sequences(library=True)}
        if id(seq) not in chain:
            raise ValueError("seq is not part of this program")
        found = []
        limit = len(seq.items) if index is None else index
        while seq is not None:
            level = []
            for item in seq.items[:limit]:
                if not isinstance(item, Seq):
                    level.append(item)
                elif item.head == seq.head and item.role in ("init", "cond"):
                    level.extend(i for i in item.items if not isinstance(i, Seq))
            found = level + found
            parent = chain[id(seq)]
            if seq.isolated or parent is None:
                break
            limit = next(i for i, item in enumerate(parent.items) if item is seq)
            seq = parent
        return [self.nodes[n] for n in found if self.nodes[n].CATEGORY == "data"]

    def users(self, nid):
        return [(node.nid, index) for node in self.nodes.values()
                for index, slot in enumerate(node.operands) if self.slots[slot] == nid]

    def depends_on(self, nid, other):
        seen = set()
        stack = [nid]
        while stack:
            current = stack.pop()
            if current == other:
                return True
            if current not in seen:
                seen.add(current)
                stack.extend(self.operand_nids(self.nodes[current]))
        return False

    def would_cycle(self, slot, nid):
        return any(self.depends_on(nid, owner.nid) for owner in self.nodes.values()
                   if slot in owner.operands)

    def absorb(self, other):
        nodes = {}
        for nid in sorted(other.nodes):
            nodes[nid] = self._fresh()
        extra = {}
        for nid in sorted(other.nodes):
            var = other.nodes[nid].var
            if var not in nodes and var not in extra:
                extra[var] = self._fresh()
        variables = {n.var: nodes.get(n.var, extra.get(n.var)) for n in other.nodes.values()}
        offset = len(self.slots)
        slots = {s: s + offset for s in range(len(other.slots))}
        self.slots.extend(nodes[nid] for nid in other.slots)
        for nid in sorted(other.nodes):
            node = other.nodes[nid].copy()
            node.nid = nodes[nid]
            node.var = variables[node.var]
            node.operands = [slots[s] for s in node.operands]
            node.structural = [nodes[n] for n in node.structural]
            self.add(node)
        root = other.root.remap(nodes)
        self.library.append(root)
        self.library.extend(seq.remap(nodes) for seq in other.library)
        return {"nodes": nodes, "slots": slots, "vars": variables, "root": root}

    def detach(self, seq):
        for index, item in enumerate(self.library):
            if item is seq:
                del self.library[index]
                return
        parent = self.parent_of(seq)
        if parent is None:
            return
        index = next(i for i, item in enumerate(parent.items) if item is seq)
        del parent.items[index]

    def attach(self, seq, parent, index=None):
        if any(place.seq is parent for place in seq.walk()):
            raise ValueError("cannot attach a sequence inside itself")
        self.detach(seq)
        index = len(parent.items) if index is None else index
        parent.items[index:index] = seq.items if seq.head is None else [seq]

    def replace(self, nid, parts):
        replacement = [p for p in parts if isinstance(p, Node) and p.nid == nid]
        if len(replacement) != 1:
            raise ValueError("replacement must contain exactly one node with the original nid")
        self.add(replacement[0])
        for part in parts:
            if isinstance(part, Node):
                self.add(part)
        place = self.locate(nid)
        if place is None:
            self.library.extend(p for p in parts if isinstance(p, Seq))
            return
        seq, index = place
        seq.items[index:index + 1] = [p.nid if isinstance(p, Node) else p for p in parts]

    def prune(self):
        heads = {p.seq.head: p.seq for p in self.sequences(library=True) if p.seq.role == "body"}
        reached = set()
        kept = []
        stack = []

        def enter(seq):
            for place in seq.walk():
                if place.seq.head is not None:
                    stack.append(place.seq.head)
                stack.extend(i for i in place.seq.items if not isinstance(i, Seq))

        enter(self.root)
        placed = {id(p.seq) for p in self.sequences()}
        while stack:
            nid = stack.pop()
            if nid in reached:
                continue
            reached.add(nid)
            node = self.nodes[nid]
            stack.extend(self.operand_nids(node))
            stack.extend(node.structural)
            seq = heads.get(nid)
            if seq is not None and id(seq) not in placed:
                kept.append(seq)
                enter(seq)
        inner = {id(p.seq) for seq in kept for p in seq.walk() if p.seq is not seq}
        kept = sorted((s for s in kept if id(s) not in inner), key=lambda s: s.head)
        self.library = kept
        self.nodes = {nid: self.nodes[nid] for nid in sorted(reached)}
        slots = []
        for node in self.nodes.values():
            fresh = []
            for slot in node.operands:
                fresh.append(len(slots))
                slots.append(self.slots[slot])
            node.operands = fresh
        self.slots = slots

    def clone(self):
        twin = Program(self.origin, self.version)
        twin.nodes = {nid: node.copy() for nid, node in self.nodes.items()}
        twin.slots = list(self.slots)
        twin.root = self.root.copy()
        twin.library = [seq.copy() for seq in self.library]
        twin._next = self._next
        return twin

    def fields(self):
        return {
            "version": self.version,
            "origin": self.origin,
            "nodes": [self.nodes[nid].fields() for nid in sorted(self.nodes)],
            "slots": self.slots,
            "root": self.root.to_json(),
            "library": [seq.to_json() for seq in self.library],
        }

    def to_json(self):
        return copy_value(self.fields())

    @classmethod
    def from_json(cls, data):
        if data["version"] != VERSION:
            raise ValueError(f"unsupported SeqIR version {data['version']}")
        program = cls(data["origin"], data["version"])
        for entry in data["nodes"]:
            program.add(Node.from_json(entry))
        program.slots = list(data["slots"])
        program.root = Seq.from_json(data["root"])
        program.library = [Seq.from_json(s) for s in data["library"]]
        return program

    def dumps(self, indent=None):
        separators = (",", ":") if indent is None else (",", ": ")
        return json.dumps(self.fields(), sort_keys=True, separators=separators,
                          indent=indent, allow_nan=False)

    @classmethod
    def loads(cls, text):
        return cls.from_json(json.loads(text))

    def save(self, path, indent=None):
        with open(path, "w", encoding="ascii") as handle:
            handle.write(self.dumps(indent))
            handle.write("\n")

    @classmethod
    def load(cls, path):
        with open(path, encoding="ascii") as handle:
            return cls.loads(handle.read())

from mutation.dataflow import LOOPS, SILENT, bring, point_slot
from nodes.program import Seq

CHAINED = ("ElseIf", "Else", "Catch", "Finally")
CASES = ("Case", "Default")
PARTIAL = CHAINED + CASES + ("Method",)
DEFINITIONS = ("Func", "Class", "Closure", "Block")
DISPATCHERS = ("Switch", "Class")
CONDITIONAL = ("If", "ElseIf", "Switch", "Ternary") + LOOPS
REPEATERS = LOOPS + ("ForEach",)
IMPURE = ("Call", "MethodCall", "StaticCall", "New", "GenYield", "Await", "BlockYield", "Opaque",
          "NativeHint", "UpdateOp", "VarVar")
SKIPPING = ("Continue", "Redo", "Retry", "LabeledJump")
INCREMENTS = ("pre_inc", "post_inc")


def textual(items):
    for item in items:
        if isinstance(item, Seq):
            if item.head is not None and item.role == "body":
                yield item.head
            yield from textual(item.items)
        else:
            yield item


def everything(program):
    for seq in [program.root] + program.library:
        yield from textual([seq])


def index_of(seq, wanted):
    return next(i for i, item in enumerate(seq.items) if item is wanted)


def unlist(program, nid):
    place = program.locate(nid)
    if place is not None:
        seq, index = place
        del seq.items[index]


def is_fixed(program, seq, item):
    if isinstance(item, Seq):
        if item.head == seq.head and item.is_header():
            return True
        return program.nodes[item.head].KIND in CASES + ("Method",)
    return program.nodes[item].KIND == "Param"


def unit_of(program, item, siblings):
    if not isinstance(item, Seq):
        return [item]
    kind = program.nodes[item.head].KIND
    if kind in PARTIAL:
        return None
    if kind not in ("If", "Try"):
        return [item]
    return [item] + [s for s in siblings if isinstance(s, Seq) and s is not item
                     and s.head is not None and program.nodes[s.head].KIND in CHAINED
                     and program.nodes[s.head].structural == [item.head]]


def containers(program):
    return [p.seq for p in program.sequences(library=True)
            if p.seq is program.root
            or (p.seq.role == "body" and program.nodes[p.seq.head].KIND not in DISPATCHERS)]


def gaps(program, seq):
    start = 0
    for index, item in enumerate(seq.items):
        if not isinstance(item, Seq) and program.nodes[item].KIND == "Param":
            start = index + 1
    found = []
    for index in range(start, len(seq.items)):
        item = seq.items[index]
        if is_fixed(program, seq, item):
            continue
        if isinstance(item, Seq) and program.nodes[item.head].KIND in CHAINED:
            continue
        found.append(index)
    return found + [len(seq.items)]


def statements(program):
    found = []
    for seq in containers(program):
        for item in seq.items:
            if not is_fixed(program, seq, item):
                unit = unit_of(program, item, seq.items)
                if unit is not None:
                    found.append((seq, unit))
    return found


def shelve(program, seq, items):
    for item in items:
        if isinstance(item, Seq):
            program.detach(item)
            program.library.append(item)
        else:
            unlist(program, item)


def unshelve(program, items):
    for item in items:
        if isinstance(item, Seq):
            program.detach(item)
        else:
            unlist(program, item)
    return items


def settle(program, imported, items, seq, index, rng, config, carry=None):
    order = {imported.nodes[nid]: at for at, nid in enumerate(everything(imported.source))}
    originals = {new: old for old, new in imported.nodes.items()} if imported.own else {}
    inside = set(textual(items))
    visible = program.visible_data(seq, index)
    scope = {n.var for n in visible}
    external = {}
    shared = {}
    seen = set(inside)
    stack = sorted(inside)
    while stack:
        node = program.nodes[stack.pop()]
        node.structural = [originals.get(n, n) if n not in inside else n for n in node.structural]
        for slot in node.operands:
            feed = program.slots[slot]
            if feed in inside:
                continue
            if feed not in order:
                if feed not in seen:
                    seen.add(feed)
                    stack.append(feed)
                continue
            target = program.nodes[feed]
            old = program.nodes.get(originals.get(feed))
            if old is not None and (target.CATEGORY == "control" or old.var in scope):
                program.slots[slot] = old.nid
                shared[target.var] = old.var
            elif target.CATEGORY == "data":
                external.setdefault(target.var, {}).setdefault(feed, []).append(slot)
    for nid in sorted(inside):
        node = program.nodes[nid]
        node.var = shared.get(node.var, node.var)
    choices = [n.nid for n in visible if n.KIND not in SILENT or n.KIND == "Param"]
    carried = []
    rewired = 0
    for var in sorted(external):
        group = external[var]
        orphaned = all(program.nodes[n].KIND == "Param" for n in group)
        if choices and (orphaned or rng.random() < config.rewire_probability):
            chosen = rng.choice(choices)
            rewired += 1
            for slots in group.values():
                for slot in slots:
                    program.slots[slot] = chosen
        else:
            carried.extend(n for n in group if program.nodes[n].KIND != "Param")
    carried.sort(key=order.get)
    for nid in carried:
        unlist(program, nid)
    seq.items[index:index] = items
    home, at = carry or (seq, index)
    home.items[at:at] = carried
    return rewired


def constructs(program, kinds=None):
    found = []
    for place in program.sequences(library=True):
        if place.seq.role != "body":
            continue
        kind = program.nodes[place.seq.head].KIND
        if kind not in PARTIAL and (kinds is None or kind in kinds):
            found.append(place.seq.head)
    return found


def take_unit(program, head):
    seq = program.seq_of(head)
    parent = program.parent_of(seq)
    siblings = program.library if parent is None else parent.items
    return unshelve(program, unit_of(program, seq, siblings))


def pick_place(program, rng):
    seq = rng.choice(containers(program))
    return seq, rng.choice(gaps(program, seq))


def describe(program, seq, **extra):
    kind = None if seq.head is None else program.nodes[seq.head].KIND
    return {"nid": seq.head, "kind": kind, **extra}


def splice_controlflow(program, source, rng, config):
    heads = constructs(source.program)
    active = [h for h in heads if source.program.nodes[h].KIND not in DEFINITIONS]
    if active and rng.random() < 0.85:
        heads = active
    if not heads:
        return None
    picked = rng.choice(heads)
    seq, index = pick_place(program, rng)
    imported = bring(program, source)
    unit = take_unit(program, imported.nodes[picked])
    rewired = settle(program, imported, unit, seq, index, rng, config)
    return describe(program, seq, index=index, construct=picked, rewired=rewired,
                    construct_kind=source.program.nodes[picked].KIND)


def condition_values(program):
    return [n.nid for n in program.data_nodes() if n.KIND not in SILENT]


def replace_condition(program, source, rng, config):
    heads = [n for n in sorted(program.nodes) if program.nodes[n].KIND in CONDITIONAL]
    values = condition_values(source.program)
    if not heads or not values:
        return None
    node = program.nodes[rng.choice(heads)]
    if node.KIND in LOOPS:
        picked = rng.choice(values)
        rewired = replace_loop_condition(program, node, source, picked, rng, config)
    else:
        picked = point_slot(program, node.operands[0], source, values, rng)
        rewired = 0
        if picked is None:
            return None
    return {"nid": node.nid, "kind": node.KIND, "value": picked, "rewired": rewired,
            "value_kind": source.program.nodes[picked].KIND}


def replace_loop_condition(program, node, source, picked, rng, config):
    seq = program.seq_of(node.nid)
    header = seq.header("cond")
    if header is None:
        header = Seq(node.nid, role="cond")
        seq.items.insert(0, header)
    parent = program.parent_of(seq)
    imported = bring(program, source)
    fresh = imported.nodes[picked]
    unlist(program, fresh)
    carry = None if parent is None else (parent, index_of(parent, seq))
    rewired = settle(program, imported, [fresh], header, len(header.items), rng, config, carry)
    if node.operands:
        program.slots[node.operands[0]] = fresh
    else:
        node.operands.append(program.new_slot(fresh))
    return rewired


def contents(program, seq):
    return [i for i in seq.items
            if not (isinstance(i, Seq) and i.head == seq.head and i.is_header())
            and not (not isinstance(i, Seq) and program.nodes[i].KIND == "Param"
                     and program.nodes[i].structural == [seq.head])]


def own_params(program, seq):
    return [i for i in seq.items if not isinstance(i, Seq) and program.nodes[i].KIND == "Param"
            and program.nodes[i].structural == [seq.head]]


def body_group(program, seq):
    kind = program.nodes[seq.head].KIND
    return kind if kind in DISPATCHERS else "statements"


def replace_body(program, source, rng, config):
    targets = [p.seq for p in program.sequences(library=True) if p.seq.role == "body"]
    if not targets:
        return None
    target = rng.choice(targets)
    group = body_group(program, target)
    heads = [p.seq.head for p in source.program.sequences(library=True)
             if p.seq.role == "body" and body_group(source.program, p.seq) == group
             and contents(source.program, p.seq)
             and (source.index is not None or p.seq.head != target.head)]
    if not heads:
        return None
    picked = rng.choice(heads)
    imported = bring(program, source)
    donor = program.seq_of(imported.nodes[picked])
    items = contents(program, donor)
    params = dict(zip(own_params(program, donor), own_params(program, target)))
    for slot in imported.slots.values():
        program.slots[slot] = params.get(program.slots[slot], program.slots[slot])
    unshelve(program, items)
    shelve(program, target, contents(program, target))
    after = [i for i, item in enumerate(target.items) if not isinstance(item, Seq)]
    index = after[-1] + 1 if after else 0
    while index < len(target.items) and target.items[index].role in ("init", "cond"):
        index += 1
    rewired = settle(program, imported, items, target, index, rng, config)
    for item in items:
        if isinstance(item, Seq) and program.nodes[item.head].KIND in CASES + ("Method",):
            program.nodes[item.head].structural = [target.head]
    return describe(program, target, body_of=picked, rewired=rewired,
                    body_of_kind=source.program.nodes[picked].KIND)


def duplicate_statement(program, source, rng, config):
    found = statements(program)
    if not found:
        return None
    _, unit = rng.choice(found)
    names = [i.head if isinstance(i, Seq) else i for i in unit]
    seq, index = pick_place(program, rng)
    imported = bring(program, source)
    copies = [program.seq_of(imported.nodes[n]) if isinstance(i, Seq) else imported.nodes[n]
              for n, i in zip(names, unit)]
    unshelve(program, copies)
    rewired = settle(program, imported, copies, seq, index, rng, config)
    return describe(program, seq, index=index, statement=names[0], rewired=rewired,
                    statement_kind=program.nodes[names[0]].KIND)


def delete_statement(program, source, rng, config):
    found = statements(program)
    if len(found) < 2:
        return None
    seq, unit = rng.choice(found)
    first = unit[0].head if isinstance(unit[0], Seq) else unit[0]
    shelve(program, seq, unit)
    return describe(program, seq, statement=first, statement_kind=program.nodes[first].KIND)


def wrap_in_loop(program, source, rng, config):
    found = statements(program)
    heads = constructs(source.program, REPEATERS)
    if not found or not heads:
        return None
    seq, unit = rng.choice(found)
    index = next(i for i, item in enumerate(seq.items) if item is unit[0])
    picked = rng.choice(heads)
    imported = bring(program, source)
    loop = take_unit(program, imported.nodes[picked])[0]
    if program.nodes[loop.head].KIND in ("For", "ForEach"):
        shelve(program, loop, contents(program, loop))
    rewired = settle(program, imported, [loop], seq, index, rng, config)
    unshelve(program, unit)
    at = gaps(program, loop)[0]
    loop.items[at:at] = unit
    first = unit[0].head if isinstance(unit[0], Seq) else unit[0]
    return describe(program, seq, statement=first, loop=picked, rewired=rewired,
                    loop_kind=source.program.nodes[picked].KIND)


def identity(node):
    if node.KIND == "VarRef":
        return node.attrs["scope"], node.attrs["name"]
    return node.var


def spell(program, nid):
    node = program.nodes[nid]
    return nid, node.KIND, node.var, repr(sorted(node.attrs.items())), program.operand_nids(node)


def reach(program, start, stop):
    seen = set(start)
    stack = list(start)
    while stack:
        nid = stack.pop()
        if nid in stop:
            continue
        for feed in program.operand_nids(program.nodes[nid]):
            if feed not in seen:
                seen.add(feed)
                stack.append(feed)
    return seen


def sole_writer(program, counter):
    writes = sum(program.nodes[user].operand_spec(index).mutates
                 for user, index in program.users(counter.nid))
    return writes == 1 and sum(n.var == counter.var for n in program.nodes.values()) == 1


def find_guard(program, seq, parent, bound):
    before = parent.items[:index_of(parent, seq)]
    updated = set()
    for item in seq.items:
        if not isinstance(item, Seq):
            node = program.nodes[item]
            if node.KIND == "UpdateOp" and node.attrs["op"] in INCREMENTS:
                updated.add(program.slots[node.operands[0]])
            elif node.CATEGORY == "jump":
                return False
            continue
        if item.is_header():
            continue
        if any(program.nodes[n].KIND in SKIPPING for n in textual(item.items)):
            return False
        head = program.nodes[item.head]
        if head.KIND != "If" or not item.items or isinstance(item.items[0], Seq):
            continue
        leave = program.nodes[item.items[0]]
        test = program.nodes[program.slots[head.operands[0]]]
        if leave.KIND != "Break" or leave.attrs["level"] != 1 \
                or test.KIND != "BinaryOp" or test.attrs["op"] != "gt":
            continue
        counter, limit = (program.nodes[n] for n in program.operand_nids(test))
        if counter.nid in updated and counter.nid in before and counter.KIND == "Literal" \
                and counter.attrs == {"type": "int", "value": 0} and limit.KIND == "Literal" \
                and limit.attrs["type"] == "int" and limit.attrs["value"] <= bound \
                and sole_writer(program, counter):
            return True
    return False


def profile_loop(program, seq, listed):
    node = program.nodes[seq.head]
    region = set(textual(seq.items))
    active = reach(program, sorted(region), listed - region)
    header = seq.header("cond")
    rebuilt = set(textual(header.items)) if header is not None else set()
    start = program.operand_nids(node)
    fixed = listed - rebuilt
    slice_ = reach(program, start, fixed)
    evaluated = slice_ - fixed
    reads = {identity(program.nodes[n]) for n in slice_
             if n in fixed or program.nodes[n].KIND == "VarRef"}
    changes = {}
    for nid in active:
        entry = program.nodes[nid]
        if nid in region and entry.VALUE:
            changes.setdefault(identity(entry), set()).add(nid)
        for index, slot in enumerate(entry.operands):
            if entry.operand_spec(index).mutates \
                    or (index == 0 and entry.KIND in ("PropSet", "MethodCall")):
                key = identity(program.nodes[program.slots[slot]])
                changes.setdefault(key, set()).add(nid)
    movers = {nid for key in reads for nid in changes.get(key, ())}
    stalled = not movers and not any(program.nodes[n].KIND in IMPURE for n in evaluated)
    skips = {n for n in region if program.nodes[n].KIND in SKIPPING}
    shown = active | slice_ if stalled else slice_ | reach(program, sorted(movers), fixed) | skips
    return stalled, [spell(program, n) for n in sorted(shown)]


def loop_profiles(program, bound):
    listed = set(everything(program))
    found = {}
    for place in program.sequences(library=True):
        seq, parent = place.seq, place.parent
        if seq.role != "body" or parent is None or program.nodes[seq.head].KIND not in LOOPS:
            continue
        stalled, signature = profile_loop(program, seq, listed)
        found[seq.head] = (stalled, signature, find_guard(program, seq, parent, bound))
    return found


def add_guard(program, seq, parent, bound):
    origin = program.nodes[seq.head].origin

    def make(kind, feeds=(), **attrs):
        slots = [program.new_slot(f) for f in feeds]
        return program.new_node(kind, origin=origin, operands=slots, attrs=attrs).nid

    counter = make("Literal", type="int", value=0)
    update = make("UpdateOp", (counter,), op="pre_inc")
    limit = make("Literal", type="int", value=bound)
    branch = make("If", (make("BinaryOp", (counter, limit), op="gt"),))
    index = 0
    while index < len(seq.items) and is_fixed(program, seq, seq.items[index]):
        index += 1
    seq.items[index:index] = [update, Seq(branch, [make("Break")], role="body")]
    parent.items.insert(index_of(parent, seq), counter)


def guard_loops(program, before, bound, suspicious=False):
    added = 0
    for head, (stalled, signature, guarded) in loop_profiles(program, bound).items():
        if guarded:
            continue
        if head in before:
            _, old_signature, was_guarded = before[head]
            risky = was_guarded or signature != old_signature
        else:
            risky = stalled or suspicious
        if risky:
            seq = program.seq_of(head)
            add_guard(program, seq, program.parent_of(seq), bound)
            added += 1
    return added

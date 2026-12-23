from nodes.base import ATTR_TYPES, LANGUAGES, json_clean
from nodes.program import Program, Seq


MAX_ID = 1 << 63


def _is_id(value):
    return isinstance(value, int) and not isinstance(value, bool) and -MAX_ID < value < MAX_ID


def _show(value):
    try:
        return repr(value)
    except ValueError:
        return "a huge value"


def _check_operands(program, node, where, problems):
    fixed = [o for o in node.OPERANDS if not o.variadic]
    least = sum(1 for o in fixed if not o.optional)
    variadic = len(fixed) != len(node.OPERANDS)
    count = len(node.operands)
    if count < least or (count > len(fixed) and not variadic):
        problems.append(f"{where}: bad operand count {count}")
    for slot in node.operands:
        if not _is_id(slot) or not 0 <= slot < len(program.slots):
            problems.append(f"{where}: operand {_show(slot)} is not a slot")
            continue
        target = program.nodes.get(program.slots[slot])
        if target is not None and not target.VALUE:
            problems.append(f"{where}: operand slot {slot} feeds {target.KIND}, which has no value")


def _check_links(program, node, where, problems):
    least = sum(1 for link in node.LINKS if not link.optional)
    if not least <= len(node.structural) <= len(node.LINKS):
        problems.append(f"{where}: bad structural count {len(node.structural)}")
    for nid, link in zip(node.structural, node.LINKS):
        target = program.nodes.get(nid) if _is_id(nid) else None
        if target is None:
            problems.append(f"{where}: structural ref {_show(nid)} does not resolve")
        elif target.KIND not in link.kinds:
            problems.append(f"{where}: structural ref {nid} is {target.KIND}, "
                            f"expected {'/'.join(link.kinds)}")


def _check_attrs(node, where, problems):
    good = True
    if not json_clean(node.attrs):
        problems.append(f"{where}: attrs are not JSON-clean")
        good = False
    for name in node.attrs:
        if name not in node.ATTRS:
            problems.append(f"{where}: unknown attr {name}")
            good = False
    for name, spec in node.ATTRS.items():
        if name not in node.attrs:
            problems.append(f"{where}: missing attr {name}")
            good = False
            continue
        value = node.attrs[name]
        if not ATTR_TYPES[spec.type](value):
            problems.append(f"{where}: attr {name} is not {spec.type}")
            good = False
        elif spec.choices is not None and value is not None and value not in spec.choices:
            problems.append(f"{where}: attr {name} has bad value {_show(value)}")
            good = False
    if good:
        problems.extend(f"{where}: {p}" for p in node.check())


def _check_sequences(program, problems):
    placed = set()
    heads = set()
    for place in program.sequences(library=True):
        seq, parent = place.seq, place.parent
        head = None
        if parent is None and place.seq is program.root:
            if seq.head is not None:
                problems.append("root sequence must not have a head")
        elif seq.head is None:
            if parent is not None:
                problems.append("non-root sequence without a head")
        if seq.head is None:
            if seq.role is not None:
                problems.append("a headless sequence must not have a role")
        else:
            head = program.nodes.get(seq.head)
            if head is None:
                problems.append(f"sequence head {_show(seq.head)} does not resolve")
            elif head.CATEGORY != "control":
                problems.append(f"sequence head {seq.head} is {head.KIND}, not a control node")
            elif seq.role == "body":
                if seq.head in heads:
                    problems.append(f"control node {seq.head} heads two body sequences")
                heads.add(seq.head)
                headers = [i.role for i in seq.items if isinstance(i, Seq) and i.head == seq.head]
                if len(headers) != len(set(headers)):
                    problems.append(f"control node {seq.head} has a repeated header sequence")
            elif seq.role not in head.HEADERS:
                problems.append(f"{head.KIND} {seq.head} has no sequence role {_show(seq.role)}")
            elif parent is None or parent.head != seq.head or parent.role != "body":
                problems.append(f"header {seq.role} of {seq.head} is not inside its body sequence")
        for item in seq.items:
            if isinstance(item, Seq):
                continue
            node = program.nodes.get(item) if _is_id(item) else None
            if node is None:
                problems.append(f"item {_show(item)} does not resolve")
                continue
            if node.CATEGORY == "control":
                problems.append(f"control node {item} listed as an item; it must head a sequence")
            if item in placed:
                problems.append(f"node {item} is an item in two places")
            placed.add(item)
    for nid, node in program.nodes.items():
        if node.CATEGORY == "control" and nid not in heads:
            problems.append(f"{node.KIND} {nid}: control node without a body sequence")


def _check_cycles(program, problems):
    state = {}
    for start in program.nodes:
        if start in state:
            continue
        state[start] = 1
        stack = [(start, iter(program.operand_nids(program.nodes[start])))]
        while stack:
            nid, feeds = stack[-1]
            following = next(feeds, None)
            if following is None:
                state[nid] = 2
                stack.pop()
            elif state.get(following) == 1:
                problems.append(f"operand cycle through node {following}")
            elif following not in state:
                state[following] = 1
                stack.append((following, iter(program.operand_nids(program.nodes[following]))))


def validate(program):
    try:
        return _problems(program)
    except (ValueError, TypeError, AttributeError, KeyError, RecursionError) as error:
        return [f"malformed program: {type(error).__name__}: {error}"]


def _problems(program):
    problems = []
    if not _is_id(program.version):
        problems.append("version is not an int")
    if program.origin not in LANGUAGES:
        problems.append(f"unknown program origin {_show(program.origin)}")
    for slot, nid in enumerate(program.slots):
        if not _is_id(nid) or nid not in program.nodes:
            problems.append(f"slot {slot} points at missing node {_show(nid)}")
    for nid, node in program.nodes.items():
        where = f"{node.KIND} {_show(nid)}"
        if not _is_id(nid) or node.nid != nid:
            problems.append(f"{where}: nid does not match its key")
        if node.origin not in LANGUAGES:
            problems.append(f"{where}: unknown origin {_show(node.origin)}")
        if not _is_id(node.var):
            problems.append(f"{where}: var is not an int")
        _check_operands(program, node, where, problems)
        _check_links(program, node, where, problems)
        _check_attrs(node, where, problems)
    _check_sequences(program, problems)
    if problems:
        return problems
    _check_cycles(program, problems)
    if Program.loads(program.dumps()) != program:
        problems.append("program does not survive a JSON round trip")
    return problems

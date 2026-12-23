# SeqIR contract

This document is the interface between `nodes/`, `translation/`, `mutation/`, `lifting/` and `testing/`. Languages are always spelled `"php"`, `"js"`, `"ruby"`.

## 1. Data model

### Node

| field | meaning |
| --- | --- |
| `nid` | int, unique in the Program |
| `origin` | language of the seed the node came from |
| `var` | variable group; defaults to `nid`; every node with the same `var` lifts to the same variable |
| `operands` | list of **slot ids**, never node ids |
| `structural` | list of nids of definitions this node needs (see the `structural` column in section 4) |
| `attrs` | JSON scalars, lists and dicts; every attr in the schema is always present, with defaults filled in |

`CATEGORY` is `data`, `control` or `jump`. `VALUE` says whether an operand slot may feed from the node: all data nodes, plus `Func`, `Closure`, `Class` and `Block`. Pass a function or class around by using its nid as an operand; the lifter prints a reference to it.

`DIALECT` is `None` for core kinds, otherwise the primary language, or `"any"` for `Opaque`. `node.is_native(target)` is the only correct test for "can this target print it": `GenYield` is native in php and js, `RegexLit` in js and ruby, and `Opaque` only in `attrs["lang"]`.

### Program

`Program(origin)` has `version`, `origin`, `nodes` (nid -> Node), `slots` (slot -> nid), `root` (Seq) and `library` (list of Seqs that are **not executed**, only used on demand).

`slots` is the indirection table: operand -> slot -> nid. Every operand owns its own slot. Data-flow splicing is `program.slots[s] = nid`; check `program.would_cycle(s, nid)` first and make sure `program.nodes[nid].VALUE` is true.

| method | effect |
| --- | --- |
| `new_node(kind, origin=, var=, operands=slots, structural=nids, attrs={})` | creates and registers a Node, returns it |
| `new_slot(nid)` | returns a new slot id |
| `operand_nids(node)` | nids currently feeding the node |
| `sequences(library=False)` | yields `Place(seq, parent, depth)`, root first |
| `control_seqs()` | body Seqs in the root tree |
| `seq_of(nid)`, `parent_of(seq)`, `locate(nid)` | body Seq headed by nid; parent Seq; `(seq, index)` of an item, or None |
| `data_nodes()`, `value_nodes()` | all data nodes; all nodes with `VALUE` |
| `visible_data(seq, index=None)` | listed data nodes in scope at that point; stops at an isolated Seq; does not look inside sibling branches |
| `users(nid)` | list of `(user nid, operand index)` |
| `depends_on(nid, other)`, `would_cycle(slot, nid)` | operand reachability |
| `absorb(other)` | see below |
| `attach(seq, parent, index=None)` | detaches `seq` from wherever it is and inserts it; a headless Seq is inserted as its items |
| `detach(seq)` | removes a Seq from its parent or the library; its nodes stay registered |
| `replace(nid, parts)` | installs the output of a degradation (section 8) |
| `prune()` | drops nodes, slots and library Seqs unreachable from `root`; renumbers slots, keeps nids |
| `clone()`, `dumps(indent=None)`, `loads(s)`, `save(path)`, `load(path)` | copy and deterministic JSON |

`absorb(other)` copies everything from `other` under fresh ids and returns `{"nodes": {old: new}, "slots": {old: new}, "vars": {old: new}, "root": Seq}`. The copied root is put in `library`, so nothing runs until you use it:

- data splice: `program.slots[s] = remap["nodes"][n]`. Dependencies, functions, classes and closures come along; the lifter finds them in the library.
- control splice: `program.attach(seq, parent, index)` with a Seq from inside `remap["root"]`.
- then `prune()` before saving. `prune()` invalidates slot ids you hold.

To duplicate a Seq within one program, absorb `program.clone()`.

### Seq

`Seq(head, items, isolated, role)`. An item is a nid ("evaluate this node here") or a nested Seq. Only data and jump nids are items; a control node appears only as a head. A nid is an item at most once. Seqs compare by identity.

- The root has `head=None`, `role=None`. So do absorbed roots in the library. All other Seqs have a control head.
- Each control node heads exactly one Seq with `role="body"`. That Seq is the whole construct; moving it moves everything.
- Header Seqs (`role` `init`, `cond` or `step`; see the `sequences` column) have the same head and are direct items of the body Seq. Position among the items does not matter; put them first.
- `isolated=True` means the body cannot see enclosing variables. Default from the schema: `Func`, `Method`, `Class`. JS front-ends pass `isolated=False` for all three.
- `Param` nodes are items of their owner's body Seq, in parameter order, with `structural=[owner]`. `ForEach` binds its variables with Params of role `key` and `value`, `Catch` with role `exception`.

A node used as an operand but listed nowhere is evaluated immediately before its first user. Leave plain subexpressions unlisted. List statements and variable definitions. An unlisted expression reads its variables when its first user runs, so list it before reassigning a variable it reads.

### Chained constructs

These are sibling Seqs in the same parent. Every member links to the **first** Seq, not to its neighbour:

- `ElseIf`, `Else`: `structural=[If nid]`
- `Catch`, `Finally`: `structural=[Try nid]`
- `Case`, `Default`: items of the `Switch` body, `structural=[Switch nid]`

`Switch` has C semantics: cases fall through, `Break` ends one. Ruby and PHP `match` front-ends append `Break`; a multi-value `when 1, 2` is an empty `Case` followed by a full one.

### Loop conditions

The condition of `While`, `DoWhile` and `For` is evaluated on every iteration. Build it inside the `cond` header, then set it as the operand. Anything listed there (assignments, closures, nested `If`) is re-evaluated too. `For.step` runs after each iteration including after `Continue`. `If`, `Switch` and `ForEach` operands are evaluated once, before the construct. An `ElseIf` condition that cannot be printed as an expression is evaluated before the whole `If`.

## 2. Variables and versions

1. Every assignment to a source variable is a **new node**. All of them share one `var`.
2. An operand names a node, but at run time it reads the **variable** `var`. There are no phi nodes: after a branch or loop, use the textually latest definition. All definitions print to the same name, so it is right whichever path ran.
3. It follows that an operand is not a snapshot. Pointing a slot at an older version of `x` still reads the current `x`.
4. `y = x` must be a copy: `Assign(op=None)` with operand `x` and a new `var`. `Builder.bind` does this for you.
5. `x += e` is `Assign(op="add")` with operands `(e, previous x)` and the `var` of `x`. Its value is always `previous op value`. When splicing has made `previous` a different variable, print `name = previous op value`; the compound spelling is legal only when `ctx.arg("previous") == ctx.name`.
6. Kinds with a `(mutated)` operand change that variable in place and are **not** new versions: `UpdateOp`, `IndexStore`, `Unset`, `Destructure`, `Opaque`. Their own value is the expression's result. (`RefAssign` marks its source the same way only because a reference needs a variable; the node itself is a definition of the left-hand variable.) The lifter always passes a variable name for a mutated operand.
7. Array assignment through a property, `$this->list[] = 1`, is `t = PropGet; IndexStore(t, ...); PropSet(t)`, because arrays are values in PHP. Nested stores `$a[1][2] = v` use one `IndexStore` with two keys.

Worked example:

```
x = 1               n1 Literal 1            var 1   listed
while (x < 10) {    n2 While, cond operand -> n3
                    n3 BinaryOp lt(n1, 10)          unlisted
  x = x + 3         n5 BinaryOp add(n1, 3)  var 1   listed in the body
}
print(x)            n7 Print(n5)
```

`n3` and `n5` both read `n1`, the latest definition in the text at that point, although on later iterations the value came from `n5`. Both are `var 1`, so the output is `v1 = 1; while (v1 < 10) { v1 = v1 + 3; } print(v1)`. Fixtures: `reassign_straight`, `reassign_in_branch`, `reassign_in_loop`, `loop_statement_condition`, `closure_capture`, `closure_value_capture`.

## 3. Conventions

- **Literal**: `type` is `int`, `bigint`, `float`, `str`, `bytes` (latin-1 text, one character per byte) or `special`. null, true, false, NaN, infinities and -0.0 are always `special`. Integers are limited to ±10^4000 (`nodes.base.INT_BOUND`), because Python refuses to print longer ones: creating or loading a Literal clamps to that range, and `validate` rejects anything larger that is written into attrs directly. A mutator writes a token with `attrs = {"type": "special", "value": "INT_MAX"}`.
- **Special tokens** (`nodes.ops.SPECIALS`): INT_MAX INT_MIN FLOAT_MAX FLOAT_EPSILON NAN INF NEG_INF NEG_ZERO EMPTY_STR HUGE_STR NULL TRUE FALSE EMPTY_ARRAY.
- **Operators** (`nodes.ops`): `BINARY`, `UNARY`, `UPDATE`, `COMPOUND` (binary names allowed in an `op` attr for compound assignment). `same_arity(op, compound=False)` lists safe replacements within the same family. `and`, `or`, `coalesce` and `Ternary` evaluate **all** operands first, because operands are statements. If a branch can call, throw, mutate or recurse, use `Builder.select` or `Builder.short_circuit`.
- **Calls**: `Call.name` with an optional `Func` link. `dynamic=True` means operand 0 is the callee and `name` is None. `New` works the same way with `cls`. `block=True` means the last argument is the Ruby block (`Block`) or a closure standing in for it. `arg_names` is empty or has one entry per argument (None for positional).
- **Super calls**: `StaticCall(cls="__super", name=...)`. Constructors are `Method(role="constructor", name="__constructor")` and are called by that name in super calls.
- **Intrinsics**, spelled by each prelude: `Call __assert(actual)` or `__assert(actual, expected)`, which must never throw or stop the program; `__instanceof(value, class)`; `__clone(value)`.
- **VarRef** reads a name the program does not define. `scope` is `self` (`$this`, `this`, `self`), `global` (`Math`, Ruby `$stdout`), `constant` (`PHP_EOL`, `Float::MAX`) or `local` (a name defined inside an `Opaque` text).
- **PropGet / PropSet**: exactly one of the `name` attr and the `key` operand. For `member` `static` or `const` the object is a Class nid or a `VarRef` constant.
- **Class.props**: `{"name", "member", "visibility", "default"}`, where `default` is None or an index into the operands, in increasing order.
- **Class.interfaces** lists names of implemented interfaces (`ArrayAccess`, `Iterator`, `Countable`, ...). Languages without them ignore it.
- **Destructure**: targets are existing variables; `declare` new names first. `keys` has one int or str per target; with `rest=True` the last target has no key and takes the remainder. Nest by chaining.
- **Break / Continue**: `level` counts enclosing loops **and** switches, starting at 1, as in PHP. Inside a Ruby `Block`, the block itself is one further target: a `Break` with a level one above the number of enclosing loops and switches leaves the block, so `break` inside `case` inside a block is level 2, while level 1 only ends the case. Once the block has become a Closure, or in any Closure, such a jump lifts to `Return`. `value` is Ruby's `next v` / `break v`.
- **Opaque**: the only node holding source text. `names[i]` is the source name for operand `i`. The native emitter must bind those names before the text and copy them back after it. Use it for constructs you cannot lower, not for whole files.
- **Spread** is valid only directly in `args` or `ArrayLit.items`; elsewhere the lifter prints its operand.

Enums too long for the table: `Superglobal.name` is `nodes.dialect_php.SUPERGLOBALS`. `BinaryOp.op`, `UnaryOp.op`, `UpdateOp.op` and compound `op` come from `nodes.ops`.

## 4. KIND table

Generated by `python3 -m nodes.registry --markdown`; a test keeps it current. `*` variadic, `?` optional, `= x` default. `needs` is the context without which the lifter drops the node (section 7).

| KIND | category | dialect | value | operands | attrs | sequences | structural | needs | degradation |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Literal | data | core | yes | - | `type`: str {int, float, str, bytes, bigint, special}; `value`: scalar | - | - | - | - |
| ArrayLit | data | core | yes | items* | - | - | - | - | - |
| MapLit | data | core | yes | entries* | - | - | - | - | - |
| Index | data | core | yes | base, key | - | - | - | - | - |
| IndexStore | data | core | yes | base (mutated), value, keys* | `append`: bool = False; `op`: str? {see enums} = None | - | - | - | - |
| BinaryOp | data | core | yes | left, right | `op`: str {see enums} | - | - | - | - |
| UnaryOp | data | core | yes | value | `op`: str {not, bit_not, neg, pos} | - | - | - | - |
| UpdateOp | data | core | yes | target (mutated) | `op`: str {pre_inc, pre_dec, post_inc, post_dec} | - | - | - | - |
| Assign | data | core | yes | value, previous? | `op`: str? {see enums} = None | - | - | - | - |
| Ternary | data | core | yes | cond, then, otherwise | - | - | - | - | - |
| StrInterp | data | core | yes | values* | `parts`: list | - | - | - | - |
| Convert | data | core | yes | value | `to`: str {int, float, str, bool, array, object} | - | - | - | - |
| VarRef | data | core | yes | - | `scope`: str {global, constant, self, local}; `name`: str | - | - | - | - |
| Call | data | core | yes | args* | `name`: str? = None; `dynamic`: bool = False; `block`: bool = False; `arg_names`: list = [] | - | func -> Func? | - | - |
| MethodCall | data | core | yes | receiver, args* | `name`: str; `safe`: bool = False; `block`: bool = False; `arg_names`: list = [] | - | - | - | - |
| StaticCall | data | core | yes | args* | `cls`: str; `name`: str; `block`: bool = False; `arg_names`: list = [] | - | class -> Class? | - | - |
| New | data | core | yes | args* | `cls`: str? = None; `dynamic`: bool = False; `block`: bool = False; `arg_names`: list = [] | - | class -> Class? | - | - |
| PropGet | data | core | yes | object, key? | `name`: str? = None; `member`: str {instance, static, const} = 'instance'; `safe`: bool = False | - | - | - | - |
| PropSet | data | core | yes | object, value, key? | `name`: str? = None; `member`: str {instance, static, const} = 'instance'; `op`: str? {see enums} = None | - | - | - | - |
| Param | data | core | yes | default? | `role`: str {positional, rest, keyword, keyword_rest, block, key, value, exception} = 'positional'; `name`: str? = None; `by_ref`: bool = False; `type`: str? = None | - | owner -> Func/Closure/Method/Block/ForEach/Catch | - | - |
| Destructure | data | core | yes | source, targets* (mutated) | `keys`: list; `rest`: bool = False | - | - | - | - |
| Spread | data | core | yes | value | - | - | - | - | - |
| Unset | data | core | yes | target (mutated), keys* | `name`: str? = None | - | - | - | - |
| Print | data | core | yes | values* | `newline`: bool = False | - | - | - | - |
| If | control | core | no | cond | - | body | - | - | - |
| ElseIf | control | core | no | cond | - | body, cond | if -> If | - | - |
| Else | control | core | no | - | - | body | if -> If | - | - |
| While | control | core | no | cond | - | body, cond | - | - | - |
| DoWhile | control | core | no | cond | - | body, cond | - | - | - |
| For | control | core | no | cond? | - | body, init, cond, step | - | - | - |
| ForEach | control | core | no | iterable | `by_ref`: bool = False | body | - | - | - |
| Switch | control | core | no | subject | - | body | - | - | - |
| Case | control | core | no | test | - | body | switch -> Switch | - | - |
| Default | control | core | no | - | - | body | switch -> Switch | - | - |
| Try | control | core | no | - | - | body | - | - | - |
| Catch | control | core | no | - | `types`: list = [] | body | try -> Try | - | - |
| Finally | control | core | no | - | - | body | try -> Try | - | - |
| Func | control | core | yes | - | `name`: str; `async`: bool = False; `generator`: bool = False; `by_ref`: bool = False | body (isolated) | - | - | - |
| Closure | control | core | yes | - | `arrow`: bool = False; `async`: bool = False; `generator`: bool = False; `by_ref`: bool = False | body | - | - | - |
| Class | control | core | yes | defaults* | `name`: str; `parent`: str? = None; `interfaces`: list = []; `abstract`: bool = False; `final`: bool = False; `props`: list = [] | body (isolated) | parent -> Class? | - | - |
| Method | control | core | no | - | `name`: str; `role`: str {method, constructor, getter, setter} = 'method'; `static`: bool = False; `abstract`: bool = False; `visibility`: str {public, protected, private} = 'public'; `async`: bool = False; `generator`: bool = False | body (isolated) | class -> Class | - | - |
| Return | jump | core | no | value? | - | - | - | function | - |
| Break | jump | core | no | value? | `level`: int = 1 | - | - | breakable | - |
| Continue | jump | core | no | value? | `level`: int = 1 | - | - | loop | - |
| Throw | jump | core | no | value | - | - | - | - | - |
| Opaque | data | any | yes | uses* (mutated) | `lang`: str {php, js, ruby}; `text`: str; `names`: list = []; `is_expr`: bool = False | - | - | - | none |
| VarVar | data | php | yes | name, value? | - | - | - | - | none |
| RefAssign | data | php | yes | source (mutated) | - | - | - | - | Assign copying the source |
| ErrorSuppress | data | php | yes | value | - | - | - | - | Assign copying the operand |
| Isset | data | php | yes | first, rest* | - | - | - | - | BinaryOp ne NULL, joined by BinaryOp and |
| Empty | data | php | yes | value | - | - | - | - | UnaryOp not |
| MagicConst | data | php | yes | - | `name`: str {__LINE__, __FILE__, __DIR__, __FUNCTION__, __CLASS__, __METHOD__, __NAMESPACE__, __TRAIT__} | - | - | - | str Literal holding the constant's name |
| Superglobal | data | php | yes | - | `name`: str {see enums} | - | - | - | empty MapLit |
| GenYield | data | php/js | yes | value?, key? | `delegate`: bool = False | - | - | generator | native in php and js; none for ruby |
| Await | data | js | yes | value | - | - | - | async | Assign copying the operand |
| TypeOf | data | js | yes | value | - | - | - | - | none |
| RegexLit | data | js/ruby | yes | - | `pattern`: str; `flags`: str = '' | - | - | - | native in js and ruby; for php a str Literal /pattern/flags |
| NativeHint | data | js | yes | function, args* | `name`: str | - | - | - | names starting with Optimize: NULL Literal plus a For calling the function 200 times inside Try/Catch; other names: NULL Literal |
| LabeledJump | jump | js | no | - | `jump`: str {break, continue}; `level`: int = 1 | - | - | breakable | Break or Continue with the same level |
| Block | control | ruby | yes | - | - | body | - | - | Closure in place; the call keeps it as its last argument |
| BlockYield | data | ruby | yes | args* | - | - | - | def | none |
| Symbol | data | ruby | yes | - | `name`: str | - | - | - | str Literal |
| Range | data | ruby | yes | low, high | `exclusive`: bool = False | - | - | - | ArrayLit when both bounds are int Literals and it has at most 64 items; else none |
| Retry | jump | ruby | no | - | - | - | - | rescue | Continue |
| Redo | jump | ruby | no | - | - | - | - | loop | Continue |


`nodes.registry`: `REGISTRY`, `get(kind)`, `core_kinds()`, `dialect_kinds(lang)` (kinds native to lang), `all_dialect_kinds()`, `by_category()`. `nodes.validate.validate(program)` returns a list of problems; empty means valid.

## 5. Builder (`translation/builder.py`)

A front-end is `translation/<lang>.py::translate(path: str) -> Program`. It raises `TranslationError` when it cannot translate. All Builder methods take and return **nids**; slots are allocated for you.

| method | use |
| --- | --- |
| `Builder(origin)` | |
| `data(kind, operands=(), structural=(), **attrs)` | create a data or jump node, not listed |
| `control(kind, operands=(), structural=(), **attrs)` | create a control node; place it with `body` |
| `set_operands(nid, operands)` | set the operands later (loop conditions) |
| `literal(value)`, `special(token)` | from a Python value; from a token |
| `with body(head, isolated=None, role=None, lexical=True)` | open and close a Seq; `open_seq` / `close_seq` do the same by hand |
| `emit(nid)` | list as a statement here; does nothing if already listed |
| `jump(kind, operands=(), **attrs)` | `data` + `emit` |
| `param(owner, name=None, default=None, **attrs)` | create, list and bind a Param; call inside the owner's body |
| `bind(name, nid, local=False)` | assign: sets `var`, lists the node, copies when nid is already a variable. `local=True` declares a new variable in the current Seq that shadows and disappears on close (JS `let`) |
| `declare(name, local=False)` | bind to NULL; use for `let x;`, hoisted names and self-referencing closures |
| `lookup(name)` | latest definition, or None if not visible |
| `lookup_outer(name)` | same, ignoring isolation (PHP `global $x`) |
| `capture(name, by_ref=False)` | PHP `use`: inside a closure body opened with `lexical=False` |
| `select(cond, then, otherwise)` | ternary whose branches are callables returning a nid, lowered to If/Else |
| `short_circuit(op, left, right)` | `and` / `or` / `coalesce` with a callable right side |
| `temp()` | fresh internal name for `bind` |
| `declare_func(name, nid)`, `lookup_func`, `declare_class`, `lookup_class` | create the control node early to resolve forward references |
| `call(name, args)`, `new(cls, args)`, `static_call(cls, name, args)` | add the structural link when the target is known |
| `opaque(text, uses=(), is_expr=False)` | statements are listed automatically |
| `finish()` | validates, returns the Program |

`isolated` is recorded in the IR and also blocks name lookup. `lexical=False` blocks lookup only; use it for PHP closures. Bindings made inside a function body do not leak out, even for captured variables.

Example:

```
total = 0
i = 0
while (i < 5) {
  total += i; i++
}
print(total)
```

```python
b = Builder("js")
b.bind("total", b.literal(0))
b.bind("i", b.literal(0))
loop = b.control("While")
with b.body(loop):
    with b.body(loop, role="cond"):
        test = b.data("BinaryOp", (b.lookup("i"), b.literal(5)), op="lt")
    b.set_operands(loop, (test,))
    b.bind("total", b.data("Assign", (b.lookup("i"), b.lookup("total")), op="add"))
    b.emit(b.data("UpdateOp", (b.lookup("i"),), op="post_inc"))
b.emit(b.data("Print", (b.lookup("total"),), newline=True))
program = b.finish()
```

`testing/tests/make_fixtures.py` has an example of every KIND.

## 6. Emitter (`lifting/base.py`)

`lift(program, target, emitter, pool=None, resolver=None) -> str` never modifies `program` and is deterministic. `missing_emitters(emitter)` lists the methods still to write; it must be empty.

Methods to implement:

| method | returns |
| --- | --- |
| `prelude()`, `epilogue()` | text around the program (`<?php`, intrinsics, helpers) |
| `var_name(var)` | variable name, distinct per `var` |
| `spell_op(op)`, `spell_special(token)` | for your own use; the base calls `spell_special("NULL")` |
| `assign(name, expr, first)` | an assignment statement; `first` is true when `name` is new in this function |
| `assign_expr(name, expr)` | an assignment usable inside an expression, parenthesised |
| `expr_<KIND>(node, ctx)` | expression text for a data KIND, safe to embed (parenthesise it) |
| `emit_<KIND>(node, ctx)` | full statement for a jump KIND, `Print`, or a data KIND that has no expression form |
| `open_<KIND>(node, ctx)`, `close_<KIND>(node, ctx)` | text before and after a control body |

Each data KIND needs `expr_` or `emit_`. With `expr_`, the statement is `assign(name, expr, first)`, and the KIND can also be inlined into loop conditions, steps and defaults. With `emit_`, the text must leave the value in `ctx.name` when `ctx.used`. If both exist, statements use `emit_`. `Param` has no method. `Spread` needs `expr_Spread`.

Optional overrides: `func_ref(name)`, `class_ref(name)` (a function or class as a value), `member_name(name)` (legal method and property names), `def_name(node)` (proposed function or class name; by default the original for native nodes and `name_nid` for foreign ones, and the base makes it unique), and the class attributes:

| attribute | default | meaning |
| --- | --- | --- |
| `indent` | 4 spaces | |
| `toplevel_return` | False | `Return` is legal outside functions |
| `inline_literals` | False | print unlisted Literals in place instead of as variables |
| `isolated_kinds` | Func, Method, Class | bodies that cannot see enclosing variables in this language, whatever the Seq says. JS sets it to an empty frozenset |
| `toplevel_kinds` | empty | definitions that may only appear at the top level; elsewhere they are hoisted. Suggested: PHP `Func`, `Class`; Ruby `Class` |

### ctx

| member | meaning |
| --- | --- |
| `name`, `first`, `used` | this node's variable; whether it is new; whether anything reads it |
| `arg(role)` | text of a single operand, or None when absent |
| `args(role="args")` | list of texts for a variadic role; leaves out the callee of a dynamic call and a block returned by `block()` |
| `operand(role, position=0)` | the Node feeding an operand |
| `callee()` | `Callee(kind, text)` for Call, New, StaticCall; kind is `value`, `defined`, `builtin` or `super` |
| `def_name()`, `parent_class()` | final name of this Func or Class; parent as a Callee, or None |
| `params()` | `ParamText(node, role, name, key, default, by_ref, type, first, used)` for Func, Closure, Method, Block, ForEach, Catch; `name` is the variable, `key` the source keyword |
| `props()` | `PropText(name, member, visibility, default)` for Class |
| `captures` | outer variables used by a Closure, Block or non-isolated Func. PHP prints `use (&$a, ...)`. They are always assigned before the closure |
| `block()` | `BlockText(node, params, body)` when a native Ruby block is attached to this call, else None. Print it as `do \|...\| ... end` |
| `cond()` | `Cond(pre, expr)` for If, ElseIf, Case, While, DoWhile, For, Switch |
| `step()` | `Step(exprs, stmts)` for For |
| `chain_prev`, `chain_next` | neighbouring nodes of a chain or among the cases |
| `label` | on a loop or switch: label to print, or None. On a jump: label to jump to, or None when a plain jump is enough |
| `level`, `target_kind` | on a jump: resolved level; KIND of the target (`Block` inside a native block) |
| `in_method`, `frame_kind` | inside a Method; KIND of the enclosing function, or None |
| `indent(text)` | text indented by one level |
| `raw(text)` | protects newlines inside multi-line string literals from indentation; applied to `Opaque` automatically |

- **Loops**: if `cond().pre` is empty, print a normal header with `cond().expr`. Otherwise the condition needs statements: print an endless loop, then `pre`, then `if (!expr) break`. For `DoWhile`, print `pre` at the end of the body, in `close_`. A `For` without a condition has `expr` None.
- **For step**: `exprs` is a list of expressions for a C-style header, or None when the step needs statements, given in `stmts`. `init` is always printed before the loop by the base. Languages without a C-style `for` must still run the step after `Continue`; a "first iteration" flag at the top of the loop does it.
- **Chains**: the base joins the parts with newlines. In Ruby, `close_If` and `close_Try` print `end` only when `chain_next` is None. In JS, which allows one catch clause, use `chain_prev` and `chain_next` to print later Catch nodes as `else if` branches of the first.
- **Ruby jumps**: `case` is not breakable; print nothing for a `Break` whose `target_kind` is `Switch`.
- **Catch and ForEach variables** may be read after the construct. JS should copy them into a function-scoped `var`.

## 7. What the base guarantees

- Dependencies are emitted before users. A node that is out of scope is rebuilt in place with its whole dependency chain, including closures. A Param out of its function is NULL.
- A captured variable belongs to the outermost visible function that assigns it, and closures share it. If it is captured before its first assignment, it is initialised to NULL at the start of that function.
- A function or class used where it is not visible is moved to the start of the program.
- A Try without handlers gets an empty Catch. Orphaned ElseIf, Else, Catch, Finally, Case and Default bodies are inlined; orphaned Methods are dropped. Items of a Switch that are not cases are printed before it; items of a Class that are not methods are printed after it, because they may refer to the class.
- Nodes without their `needs` context are dropped (jumps) or replaced by a copy of the first operand (data): `breakable` loop or switch, `loop`, `function`, `generator` and `async` (the enclosing function has the flag), `def` (Func or Method, possibly through closures), `rescue` (inside a Catch). `Break` and `Continue` in a Closure without a loop become `Return`.

## 8. Foreign dialect nodes

Before traversal, on a private clone, every node with `not node.is_native(target)` is replaced:

1. `resolver(node, target, program, pool)`, if given
2. `node.degrade(target, program)`
3. fallback: data and jump nodes become a NULL Literal; a control node's body is inlined

Steps 1 and 2 return None to pass to the next step, or a list of Nodes and Seqs that replaces the node in order. The list must contain exactly one Node with the original `nid` (and `var`, `origin`); users keep pointing at it. Create helpers with `program.new_node` and `program.new_slot`. The program they receive may be modified freely. A result may contain further foreign nodes; it is resolved again, up to 8 rounds. A control node is replaced by a single control Node with the same nid. `lifting.base.adapt(program, target, resolver, pool)` runs only this step, in place.

## 9. Runner (`testing/runners/base.py`)

Subclass `Runner`; set `language`, `extension`, `binary_env_var`, `default_binary`; implement `command(path) -> list[str]` (use `self.binary()`) and `syntax_check(path) -> bool`. `run(path, timeout=10.0, cwd=None)` returns `RunResult(status, exit_code, signal, stdout_tail, stderr_tail, duration)`. `execute(command, timeout, cwd=None)` runs any command the same way and is meant for `syntax_check`.

- `status`: `sanitizer` (a report on stderr) wins over `timeout`, then `crash` (SIGSEGV, SIGABRT, SIGBUS, SIGILL, SIGFPE, SIGTRAP, SIGSYS), `error` (other signals or non-zero exit), `ok`.
- `exit_code` is None when a signal ended the process; `signal` is its name.
- The whole process group is killed at the end of every run.
- `signal_exit_codes = True` reads exit codes above 128 as signals; set it only when running through a shell.
- `benign_aborts`: stderr substrings that turn a crash into `error`, such as V8's out-of-memory message. They apply only to SIGABRT, SIGTRAP and SIGILL, never to SIGSEGV, SIGBUS or SIGFPE, because a program can print the same text before a real crash. Override `is_benign(signal_name, stderr)` for a different rule.
- `cwd` sets the working directory; give an absolute path for the script when using it. Runners from `testing.runners.registry` otherwise use a fresh directory under `/tmp/seqfuzz-work` (`SEQFUZZ_WORK_DIR`).

## 10. Commands

```
testing/docker/run.sh python3 -m pytest testing/tests -q
testing/docker/run.sh python3 -m nodes.registry --markdown
testing/docker/run.sh python3 -m testing.tests.make_fixtures
```

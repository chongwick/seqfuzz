from lifting.base import Emitter


class DebugEmitter(Emitter):
    def __init__(self, language, **options):
        self.language = language
        for name, value in options.items():
            setattr(self, name, value)

    def prelude(self):
        return "program"

    def epilogue(self):
        return "end program"

    def var_name(self, var):
        return f"v{var}"

    def spell_op(self, op):
        return op

    def spell_special(self, token):
        return token

    def assign(self, name, expr, first):
        return f"{'let ' if first else ''}{name} = {expr}"

    def assign_expr(self, name, expr):
        return f"({name} := {expr})"

    def func_ref(self, name):
        return f"&{name}"

    def listing(self, values):
        return ", ".join(v if v is not None else "?" for v in values)

    def flags(self, node, *names):
        return "".join(f"{n} " for n in names if node.attrs[n])

    def params(self, params):
        shown = []
        for p in params:
            text = {"rest": "*", "keyword_rest": "**", "block": "&"}.get(p.role, "") + p.name
            if p.role == "keyword":
                text = f"{p.key}: {text}"
            if p.by_ref:
                text = f"ref {text}"
            if p.default is not None:
                text += f" = {p.default}"
            shown.append(text)
        return f"({', '.join(shown)})"

    def expr_Literal(self, node, ctx):
        if node.attrs["type"] == "special":
            return self.spell_special(node.attrs["value"])
        return ascii(node.attrs["value"])

    def expr_ArrayLit(self, node, ctx):
        return f"[{self.listing(ctx.args('items'))}]"

    def expr_MapLit(self, node, ctx):
        entries = ctx.args("entries")
        pairs = zip(entries[::2], entries[1::2])
        return "{" + ", ".join(f"{k}: {v}" for k, v in pairs) + "}"

    def expr_Index(self, node, ctx):
        return f"{ctx.arg('base')}[{ctx.arg('key')}]"

    def expr_IndexStore(self, node, ctx):
        path = "".join(f"[{k}]" for k in ctx.args("keys")) + ("[]" if node.attrs["append"] else "")
        return f"({ctx.arg('base')}{path} {node.attrs['op'] or ''}= {ctx.arg('value')})"

    def expr_BinaryOp(self, node, ctx):
        return f"({ctx.arg('left')} {self.spell_op(node.attrs['op'])} {ctx.arg('right')})"

    def expr_UnaryOp(self, node, ctx):
        return f"({self.spell_op(node.attrs['op'])} {ctx.arg('value')})"

    def expr_UpdateOp(self, node, ctx):
        return f"{node.attrs['op']}({ctx.arg('target')})"

    def expr_Assign(self, node, ctx):
        if node.attrs["op"] is None:
            return ctx.arg("value")
        return f"({ctx.arg('previous')} {self.spell_op(node.attrs['op'])} {ctx.arg('value')})"

    def expr_Ternary(self, node, ctx):
        return f"({ctx.arg('cond')} ? {ctx.arg('then')} : {ctx.arg('otherwise')})"

    def expr_StrInterp(self, node, ctx):
        values = iter(ctx.args("values"))
        return "interp(" + self.listing(
            next(values) if p is None else ascii(p) for p in node.attrs["parts"]) + ")"

    def expr_Convert(self, node, ctx):
        return f"{node.attrs['to']}({ctx.arg('value')})"

    def expr_VarRef(self, node, ctx):
        return f"{node.attrs['scope']}:{node.attrs['name']}"

    def arguments(self, node, ctx):
        texts = ctx.args()
        names = node.attrs["arg_names"]
        if names:
            texts = [f"{n}: {t}" if n else t for n, t in zip(names, texts)]
        text = f"({self.listing(texts)})"
        block = ctx.block()
        if block is not None:
            text += f" do {self.params(block.params)}\n{ctx.indent(block.body)}\nend"
        return text

    def expr_Call(self, node, ctx):
        return f"{ctx.callee().text}{self.arguments(node, ctx)}"

    def expr_MethodCall(self, node, ctx):
        name = self.member_name(node.attrs["name"])
        return f"{ctx.arg('receiver')}.{name}{self.arguments(node, ctx)}"

    def expr_StaticCall(self, node, ctx):
        return f"{ctx.callee().text}::{node.attrs['name']}{self.arguments(node, ctx)}"

    def expr_New(self, node, ctx):
        return f"new {ctx.callee().text}{self.arguments(node, ctx)}"

    def expr_PropGet(self, node, ctx):
        return f"{ctx.arg('object')}.{node.attrs['name'] or ctx.arg('key')}"

    def expr_PropSet(self, node, ctx):
        name = node.attrs["name"] or ctx.arg("key")
        return f"({ctx.arg('object')}.{name} {node.attrs['op'] or ''}= {ctx.arg('value')})"

    def emit_Destructure(self, node, ctx):
        keys = [ascii(k) for k in node.attrs["keys"]] + ["*"] * node.attrs["rest"]
        pairs = ", ".join(f"{k}: {t}" for k, t in zip(keys, ctx.args("targets")))
        text = f"destructure {{{pairs}}} = {ctx.arg('source')}"
        if ctx.used:
            text += "\n" + self.assign(ctx.name, ctx.arg("source"), ctx.first)
        return text

    def expr_Spread(self, node, ctx):
        return f"...{ctx.arg('value')}"

    def emit_Unset(self, node, ctx):
        path = "".join(f"[{k}]" for k in ctx.args("keys"))
        name = f".{node.attrs['name']}" if node.attrs["name"] else ""
        text = f"unset {ctx.arg('target')}{path}{name}"
        if ctx.used:
            text += "\n" + self.assign(ctx.name, self.spell_special("NULL"), ctx.first)
        return text

    def emit_Print(self, node, ctx):
        text = f"print {self.listing(ctx.args('values'))}"
        if ctx.used:
            text += "\n" + self.assign(ctx.name, self.spell_special("NULL"), ctx.first)
        return text

    def close(self, node, ctx):
        return "end" if ctx.chain_next is None else ""

    def open_If(self, node, ctx):
        return f"if {ctx.cond().expr}"

    close_If = close

    def open_ElseIf(self, node, ctx):
        return f"elseif {ctx.cond().expr}"

    close_ElseIf = close

    def open_Else(self, node, ctx):
        return "else"

    close_Else = close

    def labelled(self, ctx, text):
        return f"{ctx.label}: {text}" if ctx.label else text

    def guarded(self, ctx, text):
        cond = ctx.cond()
        if not cond.pre:
            return self.labelled(ctx, f"{text} {cond.expr}")
        return self.labelled(ctx, f"{text} TRUE") + "\n" \
            + ctx.indent(f"{cond.pre}\nif not {cond.expr} break")

    def open_While(self, node, ctx):
        return self.guarded(ctx, "while")

    def close_While(self, node, ctx):
        return "end"

    def open_DoWhile(self, node, ctx):
        return self.labelled(ctx, "do")

    def close_DoWhile(self, node, ctx):
        cond = ctx.cond()
        lead = ctx.indent(cond.pre) + "\n" if cond.pre else ""
        return f"{lead}while {cond.expr}"

    def open_For(self, node, ctx):
        return self.guarded(ctx, "for")

    def close_For(self, node, ctx):
        step = ctx.step()
        text = step.stmts if step.exprs is None else self.listing(step.exprs)
        return f"step\n{ctx.indent(text)}\nend" if text else "end"

    def open_ForEach(self, node, ctx):
        ref = "ref " if node.attrs["by_ref"] else ""
        return self.labelled(ctx, f"foreach {ctx.arg('iterable')} as {ref}{self.params(ctx.params())}")

    def close_ForEach(self, node, ctx):
        return "end"

    def open_Switch(self, node, ctx):
        return self.labelled(ctx, f"switch {ctx.arg('subject')}")

    def close_Switch(self, node, ctx):
        return "end"

    def open_Case(self, node, ctx):
        return f"case {ctx.arg('test')}"

    def close_Case(self, node, ctx):
        return ""

    def open_Default(self, node, ctx):
        return "default"

    def close_Default(self, node, ctx):
        return ""

    def open_Try(self, node, ctx):
        return "try"

    close_Try = close

    def open_Catch(self, node, ctx):
        return f"catch {'|'.join(node.attrs['types'])}{self.params(ctx.params())}"

    close_Catch = close

    def open_Finally(self, node, ctx):
        return "finally"

    close_Finally = close

    def open_Func(self, node, ctx):
        flags = self.flags(node, "async", "generator")
        return f"{flags}function {ctx.def_name()}{self.params(ctx.params())}"

    def close_Func(self, node, ctx):
        return "end"

    def open_Closure(self, node, ctx):
        flags = self.flags(node, "async", "generator")
        head = f"{flags}closure{self.params(ctx.params())} uses [{self.listing(ctx.captures)}]"
        return self.assign(ctx.name, head, ctx.first)

    def close_Closure(self, node, ctx):
        return "end"

    def open_Class(self, node, ctx):
        parent = ctx.parent_class()
        lines = [f"class {ctx.def_name()}" + (f" < {parent.text}" if parent else "")]
        for prop in ctx.props():
            lines.append(ctx.indent(f"{prop.visibility} {prop.member} {prop.name} = {prop.default}"))
        return "\n".join(lines)

    def close_Class(self, node, ctx):
        return "end"

    def open_Method(self, node, ctx):
        return f"{node.attrs['role']} {node.attrs['name']}{self.params(ctx.params())}"

    def close_Method(self, node, ctx):
        return "end"

    def emit_Return(self, node, ctx):
        return f"return {ctx.arg('value') or ''}".rstrip()

    def jump(self, word, ctx):
        return f"{word} {ctx.label or ''}".rstrip()

    def emit_Break(self, node, ctx):
        return self.jump("break", ctx)

    def emit_Continue(self, node, ctx):
        return self.jump("continue", ctx)

    def emit_Throw(self, node, ctx):
        return f"throw {ctx.arg('value')}"

    def expr_Opaque(self, node, ctx):
        uses = ", ".join(f"{n}={v}" for n, v in zip(node.attrs["names"], ctx.args("uses")))
        return f"opaque<{node.attrs['lang']}|{uses}|{node.attrs['text']}>"

    def expr_VarVar(self, node, ctx):
        text = f"$${{{ctx.arg('name')}}}"
        return f"({text} = {ctx.arg('value')})" if ctx.arg("value") else text

    def expr_RefAssign(self, node, ctx):
        return f"ref {ctx.arg('source')}"

    def expr_ErrorSuppress(self, node, ctx):
        return f"suppress({ctx.arg('value')})"

    def expr_Isset(self, node, ctx):
        return f"isset({self.listing([ctx.arg('first')] + ctx.args('rest'))})"

    def expr_Empty(self, node, ctx):
        return f"empty({ctx.arg('value')})"

    def expr_MagicConst(self, node, ctx):
        return node.attrs["name"]

    def expr_Superglobal(self, node, ctx):
        return f"superglobal {node.attrs['name']}"

    def expr_GenYield(self, node, ctx):
        word = "yield*" if node.attrs["delegate"] else "yield"
        return f"({word} {self.listing(a for a in (ctx.arg('key'), ctx.arg('value')) if a)})"

    def expr_Await(self, node, ctx):
        return f"(await {ctx.arg('value')})"

    def expr_TypeOf(self, node, ctx):
        return f"typeof({ctx.arg('value')})"

    def expr_RegexLit(self, node, ctx):
        return f"/{node.attrs['pattern']}/{node.attrs['flags']}"

    def expr_NativeHint(self, node, ctx):
        return f"%{node.attrs['name']}({self.listing([ctx.arg('function')] + ctx.args())})"

    def emit_LabeledJump(self, node, ctx):
        return self.jump(node.attrs["jump"], ctx)

    def open_Block(self, node, ctx):
        return self.assign(ctx.name, f"proc{self.params(ctx.params())}", ctx.first)

    def close_Block(self, node, ctx):
        return "end"

    def expr_BlockYield(self, node, ctx):
        return f"block_yield({self.listing(ctx.args())})"

    def expr_Symbol(self, node, ctx):
        return f":{node.attrs['name']}"

    def expr_Range(self, node, ctx):
        dots = "..." if node.attrs["exclusive"] else ".."
        return f"({ctx.arg('low')}{dots}{ctx.arg('high')})"

    def emit_Retry(self, node, ctx):
        return "retry"

    def emit_Redo(self, node, ctx):
        return "redo"

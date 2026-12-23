import functools
import math
import re
import sys

from lifting import base
from nodes.ops import INTRINSICS
from nodes.program import Program, Seq

PRELUDE = r'''class SeqThrown < StandardError
    attr_reader :value
    def initialize(value)
        @value = value
        super("thrown value")
    end
end
SEQ_FUNCTIONS = %w[Array Float Integer String caller format printf rand sprintf srand].freeze
SEQ_DENIED = %w[
    ARGF Binding Dir ENV Etc Fiddle File FileTest FileUtils Gem IO Kernel ObjectSpace Open3 PTY Pathname
    Process RbConfig RubyVM Signal Socket Tempfile TracePoint
].freeze
SEQ_EVALUATORS = %w[class_eval class_exec eval instance_eval instance_exec module_eval module_exec].freeze
SEQ_PUBLIC = %w[
    class dup equal? freeze frozen? inspect instance_variable_defined? instance_variables is_a? itself methods
    nil? object_id respond_to? tap to_s
].freeze
SEQ_TOLERATED = [
    TypeError, ArgumentError, NameError, IndexError, RangeError, FrozenError, RegexpError, EncodingError,
    ZeroDivisionError
].freeze
SEQ_METHOD = Kernel.instance_method(:method)
SEQ_ALIASES = {
    "getMessage" => "message", "toString" => "to_s", "__toString" => "to_s", "forEach" => "each",
    "indexOf" => "index", "lastIndexOf" => "rindex", "toUpperCase" => "upcase", "toLowerCase" => "downcase",
    "charAt" => "slice", "charCodeAt" => "getbyte", "includes" => "include?", "has" => "include?",
    "hasOwnProperty" => "key?", "some" => "any?", "every" => "all?", "findIndex" => "index",
    "trim" => "strip", "test" => "match?", "exec" => "match", "startsWith" => "start_with?",
    "endsWith" => "end_with?", "substring" => "slice", "replaceAll" => "gsub", "add" => "push",
    "get" => "fetch", "set" => "store", "toFixed" => "round", "valueOf" => "itself", "flatMap" => "flat_map",
    "__invoke" => "call", "ceil" => "ceil", "random" => "rand"
}.freeze
SEQ_BLOCK_METHODS = %w[each any? all? index rindex flat_map map filter find reduce sort select sort_by].freeze
def __assert(actual, *expected)
    expected.empty? ? !!actual : !!(actual == expected[0])
rescue StandardError, SystemStackError
    false
end
def __instanceof(value, cls)
    cls = __const(cls) if String === cls
    Module === cls && cls === value
end
def __clone(value)
    value.dup
rescue StandardError
    value
end
def __copy(value)
    Array === value || Hash === value ? value.dup : value
end
def __js_true(value)
    case value
    when nil, false, "" then false
    when Integer, Float then value != 0 && value == value
    else true
    end
end
def __php_true(value)
    case value
    when nil, false, "", "0", [], {} then false
    when Integer, Float then value != 0
    else true
    end
end
def __js_and(left, right)
    __js_true(left) ? right : left
end
def __js_or(left, right)
    __js_true(left) ? left : right
end
def __coalesce(left, right)
    left.nil? ? right : left
end
def __ushr(left, right)
    (__to_i(left) & 0xffffffff) >> (__to_i(right) & 31)
end
def __num(value)
    case value
    when Integer, Float then value
    when true then 1
    when String
        value = value[0, 64]
        value.include?(".") ? value.to_f : value.to_i
    else 0
    end
end
def __math(op, left, right)
    if %i[& | ^ << >>].include?(op)
        left = __to_i(left)
        right = __to_i(right)
        right &= 31 if op == :<< || op == :>>
    end
    left.public_send(op, right)
end
def __js_op(op, left, right)
    plain = [left, right].all? { |value| Numeric === value || value.nil? || value == true || value == false }
    return "#{left}#{right}" if op == :+ && !plain
    return false if %i[< <= > >=].include?(op) && (left.nil? || right.nil?)
    left = __num(left)
    right = __num(right)
    left = left.to_f if op == :/ || op == :% || op == :**
    __math(op, left, right)
rescue StandardError
    0
end
def __js_try(op, left, right)
    left.public_send(op, right)
rescue StandardError
    __js_op(op, left, right)
end
def __php_try(op, left, right)
    left.public_send(op, right)
rescue StandardError
    __php_op(op, left, right)
end
def __php_op(op, left, right)
    return right.merge(left) if op == :+ && Hash === left && Hash === right
    __math(op, __num(left), __num(right))
rescue ZeroDivisionError
    raise
rescue StandardError
    0
end
def __to_i(value)
    case value
    when true then 1
    when Float then value.finite? ? value.to_i : 0
    else value.respond_to?(:to_i) ? value.to_i : 0
    end
end
def __to_f(value)
    case value
    when true then 1.0
    else value.respond_to?(:to_f) ? value.to_f : 0.0
    end
end
def __to_object(value)
    case value
    when nil then {}
    when Hash then value
    when Array then value.each_with_index.to_h { |item, index| [index, item] }
    when Integer, Float, String, true, false then { "scalar" => value }
    else value
    end
end
def __regex(source, flags)
    options = (flags.include?("i") ? 1 : 0) | (flags.include?("x") ? 2 : 0) | (flags.include?("m") ? 4 : 0)
    Regexp.new(source, options)
rescue RegexpError, ArgumentError
    Regexp.new(Regexp.escape(source))
end
def __const(name)
    path = name.to_s.delete_prefix("\\").gsub("\\", "::")
    path.split("::").any? { |part| SEQ_DENIED.include?(part) } ? nil : Object.const_get(path)
rescue NameError, LoadError
    nil
end
def __klass(object)
    Module === object ? object : object.class
end
def __parent(name)
    found = __const(name)
    Class === found && found != Class && !found.singleton_class? ? found : Object
end
def __super(object, name, ...)
    parent = Module === object ? object.singleton_class.superclass : object.class.superclass
    return nil unless parent.method_defined?(name) || parent.private_method_defined?(name)
    parent.instance_method(name).bind_call(object, ...)
end
def __reach(object, name)
    return nil if SEQ_EVALUATORS.include?(name) || !object.respond_to?(name)
    found = SEQ_METHOD.bind_call(object, name)
    return found if SEQ_PUBLIC.include?(name)
    return nil if [Kernel, BasicObject, Object].include?(found.owner)
    Kernel.method_defined?(name) && !__own?(found.source_location) ? nil : found
rescue TypeError, NameError
    nil
end
def __own?(place)
    !place.nil? && (place[0] == __FILE__ || place[0].start_with?("(eval"))
end
def __apply(found, args, named, block)
    if found.arity >= 0 && args.size != found.arity && named.empty?
        args = args.first(found.arity) + [nil] * [found.arity - args.size, 0].max
    end
    if block || __own?(found.source_location) || found.name == :new || Proc === found.receiver || Method === found.receiver
        return found.call(*args, **named, &block)
    end
    begin
        found.call(*args, **named)
    rescue *SEQ_TOLERATED
        return nil if args.empty? || !args.last.nil?
        args = args.reverse.drop_while(&:nil?).reverse
        retry
    end
end
def __clean(name)
    clean = name.to_s.scrub("_").tr("^A-Za-z0-9_", "_")
    clean.empty? || clean.match?(/\A[0-9]/) ? "_#{clean}" : clean
end
def __prop(object, name)
    case object
    when nil then return nil
    when Hash
        return object[name] if object.key?(name)
        return object[name.to_sym] if String === name && object.key?(name.to_sym)
    when Array
        return object[name] if Integer === name
        return object[name.to_i] if String === name && name.match?(/\A[0-9]{1,9}\z/)
    when Module
        return __const("#{object}::#{name}") if String === name && name.match?(/\A[A-Z]\w*\z/) && object.const_defined?(name)
    end
    ivar = :"@#{__clean(name)}"
    return object.instance_variable_get(ivar) if object.instance_variable_defined?(ivar)
    found = __reach(object, name.to_s)
    return found if found.nil?
    found.arity.between?(-1, 0) ? __apply(found, [], {}, nil) : found
end
def __prop_set(object, name, value)
    if Hash === object || (Array === object && Integer === name)
        object[name] = value
    elsif object.respond_to?("#{name}=")
        object.public_send("#{name}=", value)
    elsif !object.frozen?
        object.instance_variable_set(:"@#{__clean(name)}", value)
    end
    value
end
def __store(object, key, value)
    case object
    when nil, true, false, Numeric, Symbol, String then value
    when Array then Integer === key ? value : __prop_set(object, key, value)
    else __prop_set(object, key, value)
    end
rescue *SEQ_TOLERATED
    value
end
def __at(object, key)
    object[key]
rescue StandardError
    __prop(object, key)
end
def __put(object, key, value)
    object[key] = value
rescue StandardError
    __store(object, key, value)
end
def __prop_update(object, name)
    __prop_set(object, name, yield(__prop(object, name)))
end
def __static(object, name)
    owner = __klass(object)
    field = :"@@#{__clean(name)}"
    owner.class_variable_defined?(field) ? owner.class_variable_get(field) : __prop(owner, name)
end
def __static_set(object, name, value)
    __klass(object).class_variable_set(:"@@#{__clean(name)}", value)
end
def __static_update(object, name)
    __static_set(object, name, yield(__static(object, name)))
end
def __const_name(name)
    clean = __clean(name)
    clean.start_with?("_") || %w[BEGIN END].include?(clean) ? "C#{clean}" : clean[0].upcase + clean[1..]
end
def __constant(object, name)
    owner = __klass(object)
    name = __const_name(name)
    owner.const_defined?(name) ? owner.const_get(name) : nil
end
def __constant_set(object, name, value)
    owner = __klass(object)
    name = __const_name(name)
    return value if owner == Object
    owner.send(:remove_const, name) if owner.const_defined?(name, false)
    owner.const_set(name, value)
end
def __constant_update(object, name)
    __constant_set(object, name, yield(__constant(object, name)))
end
def __update(object, key)
    __put(object, key, yield(__at(object, key)))
end
def __path(object, *keys)
    keys.each do |key|
        inner = __at(object, key)
        inner = __put(object, key, {}) if inner.nil?
        object = inner
    end
    object
end
def __append(object, value)
    if Hash === object
        object[(object.keys.grep(Integer).max || -1) + 1] = value
    elsif object.respond_to?(:<<)
        object << value
    end
    value
rescue *SEQ_TOLERATED
    value
end
def __unset(object, keys, name = nil)
    last = name.nil? ? keys.pop : nil
    keys.each { |key| object = __at(object, key) }
    if Hash === object
        object.delete(name.nil? ? last : name)
    elsif object.frozen?
        nil
    elsif !name.nil?
        ivar = :"@#{__clean(name)}"
        object.remove_instance_variable(ivar) if object.instance_variable_defined?(ivar)
    elsif Array === object && Integer === last && last.abs < object.size
        object[last] = nil
    end
    nil
end
def __rest(object, keys)
    case object
    when Hash then object.reject { |key, _| keys.include?(key) || keys.include?(key.to_s) }
    else Array(object).drop(keys.grep(Integer).size)
    end
end
def __values(object)
    case object
    when nil then []
    when Hash then object.values
    when Array then object.dup
    when String then object.chars
    else object.respond_to?(:each) ? object : object.instance_variables.map { |name| object.instance_variable_get(name) }
    end
end
def __pairs(object)
    case object
    when Hash then object.to_a
    when nil, Array, String then __values(object).each_with_index.map { |item, index| [index, item] }
    else
        return object.instance_variables.map { |name| [name.to_s.delete_prefix("@"), object.instance_variable_get(name)] } unless object.respond_to?(:each)
        Enumerator.new do |sink|
            index = -1
            object.each { |item| sink.yield(index += 1, item) }
        end
    end
end
def __foreign(name, *args, **named, &block)
    if SEQ_FUNCTIONS.include?(name)
        begin
            __send__(name, *args, **named)
        rescue *SEQ_TOLERATED
            nil
        end
    elsif !name.start_with?("__") && (Object.private_method_defined?(name, false) || Object.method_defined?(name, false))
        __send__(name, *args, **named, &block)
    end
end
def __block(value)
    value.respond_to?(:to_proc) ? value : nil
end
def __invoke(value, ...)
    value.respond_to?(:call) ? value.call(...) : nil
end
def __foreign_send(object, name, *args, **named, &block)
    found = __reach(object, name)
    if found.nil? && SEQ_ALIASES.key?(name)
        name = SEQ_ALIASES[name]
        found = __reach(object, name)
    end
    if block.nil? && (Proc === args.last || Method === args.last) && SEQ_BLOCK_METHODS.include?(name)
        block = args.pop.to_proc
    end
    return __apply(found, args, named, block) if found
    return __foreign_send(args[0], name, *args.drop(1)) if Math == object && Numeric === args[0]
    __invoke(__prop(object, name), *args, **named, &block)
end
def __foreign_static(cls, name, ...)
    found = __const(cls)
    found.nil? ? nil : __foreign_send(found, name, ...)
end
def __foreign_new(cls, *args, **named, &block)
    cls = __const(cls) if String === cls
    if Class === cls && cls.respond_to?(:new)
        return cls.new(*args, **named, &block) if __own?(cls.instance_method(:initialize).source_location)
        return args if cls == Array && args.size > 1
        args = args.first(1) if cls <= Exception
        if block.nil? && [Proc, Fiber, Enumerator].include?(cls) && (Proc === args.last || Method === args.last)
            block = args.pop.to_proc
        end
        begin
            return cls.new(*args, **named, &block)
        rescue *SEQ_TOLERATED
            return Object.new
        end
    end
    __invoke(cls, *args, **named, &block)
    Object.new
end
def __thrown(value)
    Exception === value || (Class === value && value <= Exception) ? value : SeqThrown.new(value)
end
def __caught(error)
    SeqThrown === error ? error.value : error
end
def __rescues(*names)
    found = names.map { |name| __const(name) }.select { |cls| Class === cls && cls <= Exception }
    found.empty? ? [StandardError] : found
end
def __local(scope, name)
    scope.local_variable_defined?(name) ? scope.local_variable_get(name) : nil
end
def __opaque(scope, text)
    eval(text, scope)
rescue SyntaxError
    nil
end'''

RESERVED = frozenset(
    "__ENCODING__ __LINE__ __FILE__ BEGIN END alias and begin break case class def defined? do "
    "else elsif end ensure false for if in module next nil not or redo rescue retry return self "
    "super switch then true undef unless until when while yield".split())
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
LOCAL = re.compile(r"[a-z_][A-Za-z0-9_]*")
OWN_LOCAL = re.compile(r"_[1-9]|(?:v|sw|blk|brk|nxt|rdo|rty|dup)_?\d+|seq_scope")
METHOD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*[?!]?")
SETTER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
CONSTANT = re.compile(r"(?:::)?[A-Z][A-Za-z0-9_]*(?:::[A-Z][A-Za-z0-9_]*)*")
GLOBAL = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*|[1-9][0-9]{0,3}|[~*$?!@/\\;,.=:<>\"&`'+0]|-[A-Za-z0])")
MEMBER = re.compile(r"@{0,2}[a-z_A-Z][A-Za-z0-9_]*")
PLAIN_VARIABLE = re.compile(r"v\d+")
RESERVED_METHOD = re.compile(r"_[1-9]")
REPEATABLE = re.compile(r'v\d+|@{1,2}\w+|old|nil|true|false|\(-[\d.]+\)|[\d.]+|"[^"#\\]{0,30}"')
NUMBER = re.compile(r"\(-[\d.]+\)|[\d.]+")
HELPER = re.compile(r"\b(?:__[a-z_]+|SEQ_[A-Z_]+|SeqThrown)\b")
SAFE_REGEX = re.compile(
    r"(?:[\^$]|\\[AzZbB]|(?:[A-Za-z0-9_ ,:;!@%&'\"<>~-]|\.|\\[dwsDWS.]"
    r"|\[\^?(?:A-Z|a-z|0-9|\\[dws]|[A-Za-z0-9_])+\])[*+?]?)+")
OPERATOR_METHODS = frozenset(
    "+ - * / % ** == != < <= > >= <=> === =~ !~ << >> & | ^ ~ ! [] []= +@ -@".split())

OPERATORS = {
    "add": "+", "sub": "-", "mul": "*", "div": "/", "mod": "%", "pow": "**", "concat": "+",
    "eq": "==", "ne": "!=", "strict_eq": "eql?", "strict_ne": "eql?", "lt": "<", "le": "<=",
    "gt": ">", "ge": ">=", "cmp": "<=>", "and": "&&", "or": "||", "xor": "^", "bit_and": "&",
    "bit_or": "|", "bit_xor": "^", "shl": "<<", "shr": ">>", "ushr": "__ushr",
    "coalesce": "__coalesce", "not": "!", "bit_not": "~", "neg": "-", "pos": "+",
    "pre_inc": "+=", "pre_dec": "-=", "post_inc": "+=", "post_dec": "-=",
}
SPECIAL_CALLS = frozenset(("concat", "strict_eq", "strict_ne", "xor", "ushr", "coalesce"))
BOOLEAN_OPS = frozenset("eq ne strict_eq strict_ne lt le gt ge xor".split())
SPECIALS = {
    "INT_MAX": "9223372036854775807", "INT_MIN": "-9223372036854775808",
    "FLOAT_MAX": "Float::MAX", "FLOAT_EPSILON": "Float::EPSILON", "NAN": "Float::NAN",
    "INF": "Float::INFINITY", "NEG_INF": "-Float::INFINITY", "NEG_ZERO": "-0.0",
    "EMPTY_STR": '""', "HUGE_STR": '("A" * 65536)', "NULL": "nil", "TRUE": "true",
    "FALSE": "false", "EMPTY_ARRAY": "[]",
}
ESCAPES = {"\\": "\\\\", '"': '\\"', "#": "\\#", "\n": "\\n", "\r": "\\r", "\t": "\\t",
           "\x1b": "\\e", "\x00": "\\x00"}

EXCEPTIONS = frozenset(
    "ArgumentError ClosedQueueError EncodingError EOFError Exception FiberError FloatDomainError "
    "FrozenError IndexError Interrupt IOError KeyError LoadError LocalJumpError NameError "
    "NoMatchingPatternError NoMatchingPatternKeyError NoMemoryError NoMethodError "
    "NotImplementedError RangeError RegexpError RuntimeError ScriptError SecurityError "
    "SignalException StandardError StopIteration SyntaxError SystemCallError SystemExit "
    "SystemStackError ThreadError TypeError UncaughtThrowError ZeroDivisionError".split())
CORE_CLASSES = EXCEPTIONS | frozenset(
    "Array BasicObject Comparable Hash IO Module Object Proc Range Regexp String Struct "
    "Thread".split())
FOREIGN_CLASSES = {
    "Error": "StandardError", "Exception": "StandardError", "Throwable": "StandardError",
    "ErrorException": "StandardError", "ReferenceError": "NameError",
    "ValueError": "ArgumentError", "ArgumentCountError": "ArgumentError",
    "InvalidArgumentException": "ArgumentError", "RuntimeException": "RuntimeError",
    "LogicException": "StandardError", "OutOfBoundsException": "IndexError",
    "OutOfRangeException": "IndexError", "DivisionByZeroError": "ZeroDivisionError",
    "Map": "Hash", "WeakMap": "ObjectSpace::WeakMap", "stdClass": "Object",
    "ArrayObject": "Array", "ArrayIterator": "Array",
}
FOREIGN_CONSTANTS = {
    "PHP_EOL": '"\\n"', "PHP_INT_MAX": "9223372036854775807",
    "PHP_INT_MIN": "(-9223372036854775808)", "PHP_INT_SIZE": "8", "PHP_FLOAT_MAX": "Float::MAX",
    "PHP_FLOAT_EPSILON": "Float::EPSILON", "M_PI": "Math::PI", "M_E": "Math::E",
    "NAN": "Float::NAN", "NaN": "Float::NAN", "INF": "Float::INFINITY",
    "Infinity": "Float::INFINITY", "undefined": "nil",
}
FOREIGN_METHODS = {"__toString": "to_s", "toString": "to_s", "__invoke": "call"}
TOLERANT_OPS = frozenset(
    "add sub mul div mod pow lt le gt ge bit_and bit_or bit_xor shl shr".split())
CONTAINERS = {
    "ArrayLit": frozenset("clear filter find length map pop push reduce reverse shift size sort "
                          "unshift".split()),
    "MapLit": frozenset("clear keys length size values".split()),
    "StrInterp": frozenset("length reverse size".split()),
}
CALLBACK_METHODS = frozenset("filter find map reduce sort".split())
PRINTERS = frozenset(("p", "print", "puts"))
SAFE_LIBRARIES = frozenset("bigdecimal date digest json securerandom set stringio time".split())
SHARED_METHODS = frozenset(
    "Array Complex Float Hash Integer Rational String abort at_exit autoload autoload_relative "
    "binding block_given? caller caller_locations catch class clone define_singleton_method "
    "display dup enum_for eql? equal? eval exec exit exit! extend fail fork format freeze "
    "frozen? gem gets global_variables hash inspect instance_eval instance_exec instance_of? "
    "instance_variable_defined? instance_variable_get instance_variable_set "
    "instance_variables is_a? itself kind_of? lambda load local_variables loop method "
    "methods nil? object_id open p pp print printf private_methods proc protected_methods "
    "public_method public_methods public_send putc puts raise rand readline readlines "
    "remove_instance_variable require require_relative respond_to? select send "
    "set_trace_func singleton_class singleton_method singleton_methods sleep spawn sprintf "
    "srand syscall system tap test then throw to_enum to_s trace_var trap untrace_var warn "
    "yield_self".split())
UNSAFE_ACCESSORS = frozenset(
    "class dup freeze hash initialize inspect instance_variable_defined instance_variable_get "
    "instance_variable_set method object_id public_send respond_to send singleton_class "
    "to_s".split())

CALLABLES = frozenset(("Func", "Closure", "Block"))
LOOPS = frozenset(base.LOOPS)
FRAMES = frozenset(base.FRAMES)
TARGETS = LOOPS | {"Switch"}
DEPTH = 40


def quote(text):
    found = []
    for char in text:
        code = ord(char)
        if char in ESCAPES:
            found.append(ESCAPES[char])
        elif 32 <= code < 127:
            found.append(char)
        elif code < 128:
            found.append(f"\\x{code:02X}")
        elif 0xD800 <= code <= 0xDFFF:
            found.extend(f"\\x{byte:02X}" for byte in char.encode("utf-8", "surrogatepass"))
        else:
            found.append(f"\\u{{{code:x}}}")
    return f'"{"".join(found)}"'


def quote_bytes(text):
    return '"' + "".join(
        ESCAPES[c] if c in ESCAPES else c if 32 <= ord(c) < 127 else f"\\x{ord(c):02X}"
        for c in text) + '".b'


def symbol(name):
    if METHOD.fullmatch(name) or SETTER.fullmatch(name):
        return f":{name}"
    return f":{quote(name)}"


def clean(name):
    text = re.sub(r"[^A-Za-z0-9_]", "_", name)
    return f"_{text}" if not text or text[0].isdigit() else text


def legal_constant(name):
    return bool(CONSTANT.fullmatch(name)) and not RESERVED & set(name.split("::"))


def legal_method(name):
    return bool(METHOD.fullmatch(name)) and not RESERVED_METHOD.fullmatch(name)


def prelude_parts():
    parts = {}
    for text in re.split(r"\n(?=(?:def|class|SEQ_\w+) )", PRELUDE):
        name = re.match(r"(?:def |class )?(\w+)", text).group(1)
        parts[name] = (text, set(HELPER.findall(text)) - {name})
    return parts


PARTS = prelude_parts()


def needed_prelude(names):
    pending = [name for name in names if name in PARTS]
    reached = set()
    while pending:
        name = pending.pop()
        if name not in reached:
            reached.add(name)
            pending.extend(n for n in PARTS[name][1] if n in PARTS)
    return "\n".join(text for name, (text, _) in PARTS.items() if name in reached)


def recorded(method):
    @functools.wraps(method)
    def wrapper(self, node, ctx):
        used = self.shape(ctx).used
        text = method(self, node, ctx)
        used.update(HELPER.findall(text))
        return text
    return wrapper


def constant_name(name):
    text = clean(name)
    if text[0] == "_" or text in RESERVED:
        return f"C{text[0].upper()}{text[1:]}"
    return text[0].upper() + text[1:]


def keyword_name(name):
    text = clean(name)
    text = text[0].lower() + text[1:]
    return f"{text}_kw" if OWN_LOCAL.fullmatch(text) else text


def function_name(name):
    for mark in "?!":
        if mark in name:
            return name.replace(mark, "") + mark
    return name


def readable_local(name):
    return bool(LOCAL.fullmatch(name)) and name not in RESERVED \
        and not OWN_LOCAL.fullmatch(name)


class Shape:
    def __init__(self, program):
        self.program = program
        self.bodies = {}
        self.owner = {}
        self.headers = {}
        self.continued = set()
        self.methods = set()
        self.accessors = set()
        self.after = {}
        self.tests = {}
        self.plans = {}
        self.unsettled = set()
        self.yielding = set()
        self.used = set()
        self.retries = {}
        self.spelled = set()
        for seq in [program.root] + program.library:
            self.visit(seq, [], (), None)
        for node in program.nodes.values():
            if node.KIND == "Method":
                self.methods.add(node.attrs["name"])
                if node.attrs["role"] in ("getter", "setter"):
                    self.accessors.add(node.attrs["name"])

    def visit(self, seq, targets, headers, rescue):
        node = self.program.nodes.get(seq.head)
        if node is not None and seq.role == "body":
            self.bodies[node.nid] = seq
            if node.KIND in FRAMES or node.KIND == "Class":
                targets, headers, rescue = [], (), None
            elif node.KIND in TARGETS:
                targets = targets + [node]
            elif node.KIND == "Catch":
                rescue = (node.nid, len(targets))
        for item in seq.items:
            if not isinstance(item, Seq):
                self.jump(self.program.nodes[item], targets, headers, rescue)
                continue
            if item.role == "body":
                self.owner[item.head] = seq.head
            inner = headers
            if item.head == seq.head and item.role in ("cond", "step"):
                inner = headers + (seq.head,)
            self.visit(item, targets, inner, rescue)

    def jump(self, node, targets, headers, rescue):
        if node.CATEGORY != "jump":
            return
        self.headers[node.nid] = headers
        if node.KIND == "Retry" and rescue is not None:
            self.retries[node.nid] = (rescue[0], {t.nid for t in targets[rescue[1]:]})
        if node.KIND == "Break":
            level = node.attrs["level"]
            for depth, target in enumerate(reversed(targets), 1):
                if level >= depth and target.KIND == "Switch":
                    self.unsettled.add((target.nid, node.nid))
        elif node.KIND in ("Continue", "Redo"):
            loops = 0
            for target in reversed(targets):
                if target.KIND not in LOOPS:
                    continue
                if (loops == 0 or node.attrs.get("level", 1) > 1) and target.nid not in headers:
                    self.continued.add(target.nid)
                loops += 1

    def wrapped(self, node):
        if node.nid not in self.continued:
            return False
        if node.KIND == "DoWhile":
            return True
        step = self.bodies[node.nid].header("step") if node.KIND == "For" else None
        return step is not None and bool(step.items)

    def cases(self, nid):
        found = []
        default = False
        for item in self.bodies[nid].items:
            if not isinstance(item, Seq) or item.role != "body":
                continue
            kind = self.program.nodes[item.head].KIND
            if kind not in base.CASES or (kind == "Default" and default):
                continue
            default = default or kind == "Default"
            found.append(item)
        return found

    def plan(self, nid):
        if nid not in self.plans:
            cases = self.cases(nid)
            self.plans[nid] = ([c.head for c in cases], self.tidy(nid, cases))
        return self.plans[nid]

    def tidy(self, nid, cases):
        nodes = self.program.nodes
        tails = set()
        printed = False
        for position, case in enumerate(cases):
            last = position == len(cases) - 1
            kind = nodes[case.head].KIND
            if kind == "Default" and not last:
                return False
            printed = printed or (kind == "Case" and (last or bool(case.items)))
            if not case.items:
                continue
            tail = case.items[-1]
            closing = not isinstance(tail, Seq) and nodes[tail].KIND in ("Break", "Return", "Throw")
            if not closing and not last:
                return False
            if closing and nodes[tail].KIND == "Break":
                tails.add(tail)
        return printed and all(jump in tails for switch, jump in self.unsettled if switch == nid)


class Emitter(base.Emitter):
    language = "ruby"
    toplevel_return = True
    inline_literals = True
    isolated_kinds = frozenset(("Method", "Class"))
    toplevel_kinds = frozenset(("Class",))

    def __init__(self):
        self._shape = None

    def shape(self, ctx):
        if self._shape is None or self._shape.program is not ctx.program:
            self._shape = Shape(ctx.program)
            self._shape.spelled = {self.method_name(n) for n in ctx.program.nodes.values()
                                   if n.KIND == "Method"}
        return self._shape

    def prelude(self):
        used = self._shape.used if self._shape is not None else ()
        self._shape = None
        return needed_prelude(used)

    def var_name(self, var):
        return f"v{var}"

    def spell_op(self, op):
        return OPERATORS[op]

    def spell_special(self, token):
        return SPECIALS[token]

    def assign(self, name, expr, first):
        return f"{name} = {expr}"

    def assign_expr(self, name, expr):
        return f"({name} = {expr})"

    def func_ref(self, name):
        return f"method(:{function_name(name)})"

    def member_name(self, name):
        if legal_method(name) or SETTER.fullmatch(name) or name in OPERATOR_METHODS:
            return name
        text = clean(name)
        return f"{text}_m" if RESERVED_METHOD.fullmatch(text) else text

    def def_name(self, node):
        name = node.attrs["name"]
        native = node.origin == self.language
        if node.KIND == "Class":
            name = constant_name(name)
        elif not native:
            name = clean(name)
            name = name[0].lower() + name[1:]
        elif not legal_method(name) or name in RESERVED:
            name = f"{clean(name)}_fn"
        return name if native else f"{name}_{node.nid}"

    def is_foreign(self, node):
        return node.origin != self.language

    def is_boolean(self, node, depth=0):
        if node is None or depth > DEPTH:
            return False
        if node.KIND == "Literal":
            return node.attrs["value"] in ("TRUE", "FALSE") and node.attrs["type"] == "special"
        if node.KIND == "BinaryOp":
            return node.attrs["op"] in BOOLEAN_OPS
        if node.KIND == "UnaryOp":
            return node.attrs["op"] == "not"
        if node.KIND == "Convert":
            return node.attrs["to"] == "bool"
        return False

    def is_text(self, ctx, node, depth=0):
        if node is None or depth > DEPTH:
            return False
        if node.KIND == "Literal":
            return node.attrs["type"] == "str" or node.attrs["value"] in ("EMPTY_STR", "HUGE_STR")
        if node.KIND == "StrInterp":
            return True
        if node.KIND == "Convert":
            return node.attrs["to"] == "str"
        if node.KIND in ("BinaryOp", "Assign") and node.attrs["op"] in ("add", "concat"):
            return node.attrs["op"] == "concat" or any(
                self.is_text(ctx, ctx.program.nodes[ctx.program.slots[s]], depth + 1)
                for s in node.operands)
        return False

    def truth(self, text, user, value):
        if value is not None and value.KIND in ("Range", "RegexLit"):
            text = f"{text}.itself"
        if user.origin == self.language or self.is_boolean(value):
            return text
        return f"__{user.origin}_true({text})"

    def condition(self, node, ctx):
        return self.truth(ctx.cond().expr, node, ctx.operand("cond"))

    def binary(self, op, left, right, node, ctx, operands=(None, None)):
        foreign = self.is_foreign(node)
        if op == "concat" or (op == "add" and node.origin == "js"
                              and any(self.is_text(ctx, o) for o in operands)):
            return f"({left}.to_s + {right}.to_s)"
        if op in ("strict_eq", "strict_ne"):
            if node.origin == "js":
                return f"({left} {'==' if op == 'strict_eq' else '!='} {right})"
            return f"({'!' if op == 'strict_ne' else ''}{left}.eql?({right}))"
        if op == "xor":
            return f"(!!{self.truth(left, node, operands[0])} ^ " \
                   f"!!{self.truth(right, node, operands[1])})"
        if op == "ushr":
            return f"__ushr({left}, {right})"
        if op == "coalesce":
            if PLAIN_VARIABLE.fullmatch(left):
                return f"({left}.nil? ? {right} : {left})"
            return f"__coalesce({left}, {right})"
        if op in ("and", "or") and foreign and not self.is_boolean(operands[0]):
            if node.origin == "js":
                return f"__js_{op}({left}, {right})"
            left = self.truth(left, node, operands[0])
            right = self.truth(right, node, operands[1])
        spelled = self.spell_op(op)
        if not foreign or op not in TOLERANT_OPS or (
                NUMBER.fullmatch(left) and NUMBER.fullmatch(right) and op not in ("div", "mod")):
            return f"({left} {spelled} {right})"
        fallback = f"__{node.origin}_op(:{spelled}, {left}, {right})"
        if REPEATABLE.fullmatch(left) and REPEATABLE.fullmatch(right):
            return f"({left} {spelled} {right} rescue {fallback})"
        return f"__{node.origin}_try(:{spelled}, {left}, {right})"

    def compounds(self, node):
        return node.attrs["op"] not in SPECIAL_CALLS and not self.is_foreign(node)

    def updater(self, node, ctx):
        text = self.binary(node.attrs["op"], "old", ctx.arg("value"), node, ctx,
                           (None, ctx.operand("value")))
        return f"{{ |old| {text} }}"

    def signature(self, params, origin=None, yields=None):
        lax = origin in ("js", "php")
        lead = []
        fixed = []
        rest = None
        after = []
        keywords = []
        keyword_rest = None
        block = None
        last_use = {p.name: i for i, p in enumerate(params)}
        keys = set()
        for index, param in enumerate(params):
            name = param.name if last_use[param.name] == index else f"dup_{param.node.nid}"
            if param.role == "rest":
                if rest is None:
                    rest = f"*{name}"
                else:
                    lead.append(f"{name} = []")
            elif param.role == "keyword":
                key = keyword_name(param.key)
                if key in keys:
                    lead.append(f"{name} = nil")
                    continue
                keys.add(key)
                default = param.default
                if default is None and lax:
                    default = "nil"
                keywords.append(f"{key}:" if default is None else f"{key}: {default}")
                value = f"binding.local_variable_get(:{key})" if key in RESERVED else key
                lead.append(f"{name} = {value}")
            elif param.role == "keyword_rest":
                if keyword_rest is None:
                    keyword_rest = f"**{name}"
                else:
                    lead.append(f"{name} = {{}}")
            elif param.role == "block":
                if block is None:
                    block = f"&{name}"
                else:
                    lead.append(f"{name} = nil")
            elif rest is None:
                default = param.default
                if default is None and lax:
                    default = "nil"
                fixed.append((name, default))
            else:
                after.append(name)
        if rest is None and lax:
            rest = "*"
        shape = "".join("r" if d is None else "o" for _, d in fixed)
        pattern = "r*o*" if rest is not None else "r*o*r*"
        if not re.fullmatch(pattern, shape):
            first = shape.index("o")
            fixed = [(n, "nil" if d is None and i > first else d)
                     for i, (n, d) in enumerate(fixed)]
        if yields is not None:
            if block is None:
                block = f"&{yields}"
            else:
                lead.append(f"{yields} = {block[1:]}")
        texts = [n if d is None else f"{n} = {d}" for n, d in fixed]
        texts += [t for t in [rest] + after + keywords + [keyword_rest, block] if t is not None]
        return ", ".join(texts), lead

    def headed(self, head, lead, ctx):
        return "\n".join([head] + [ctx.indent(line) for line in lead])

    def arguments(self, node, ctx, raw_keys=True):
        texts = ctx.args()
        block = ctx.block()
        passed = None
        if node.attrs["block"] and block is None and texts:
            passed = texts.pop().removeprefix("*")
            source = ctx.program.nodes[ctx.program.slots[node.operands[-1]]]
            if self.is_foreign(node) and source.KIND not in CALLABLES:
                passed = f"__block({passed})"
        names = node.attrs["arg_names"]
        keys = self.keyword_targets(node, ctx)
        positional = []
        named = {}
        for index, text in enumerate(texts):
            name = names[index] if index < len(names) else None
            if name is not None and (keys is None or keyword_name(name) in keys):
                text = text.removeprefix("*")
                if not raw_keys:
                    name = keyword_name(name)
                label = name if IDENTIFIER.fullmatch(name) else quote(name)
                named[label] = f"{label}: {text}"
            else:
                positional.append(text)
        shown = positional + list(named.values())
        if passed is not None:
            shown.append(f"&{passed}")
        text = f"({', '.join(shown)})"
        if block is not None:
            text += self.block_text(block, ctx)
        return text

    def block_text(self, block, ctx):
        params, lead = self.signature(block.params)
        lines = [f" do |{params}|" if params else " do"]
        lines += [ctx.indent(line) for line in lead]
        if block.body:
            lines.append(ctx.indent(block.body))
        return "\n".join(lines + ["end"])

    def keyword_targets(self, node, ctx):
        if node.KIND != "Call" or not node.structural or not node.attrs["arg_names"]:
            return None
        body = self.shape(ctx).bodies[node.structural[0]]
        params = [ctx.program.nodes[i] for i in body.items if not isinstance(i, Seq)]
        params = [p for p in params if p.KIND == "Param"]
        if any(p.attrs["role"] == "keyword_rest" for p in params):
            return None
        return {keyword_name(p.attrs["name"]) for p in params if p.attrs["role"] == "keyword"}

    def leading(self, first, arguments):
        return f"({first}" + (")" + arguments[2:] if arguments.startswith("()")
                              else ", " + arguments[1:])

    def expr_Literal(self, node, ctx):
        kind = node.attrs["type"]
        value = node.attrs["value"]
        if kind == "special":
            text = self.spell_special(value)
        elif kind == "str":
            return quote(value)
        elif kind == "bytes":
            return quote_bytes(value)
        elif kind == "float":
            text = repr(value) if math.isfinite(value) else "Float::NAN" if value != value \
                else "Float::INFINITY" if value > 0 else "-Float::INFINITY"
        else:
            text = str(value) if value.bit_length() < 4096 else hex(value)
        return f"({text})" if text.startswith("-") else text

    def expr_ArrayLit(self, node, ctx):
        return f"[{', '.join(ctx.args('items'))}]"

    def expr_MapLit(self, node, ctx):
        entries = ctx.args("entries")
        pairs = ", ".join(f"{k} => {v}" for k, v in zip(entries[::2], entries[1::2]))
        return f"{{ {pairs} }}" if pairs else "{}"

    def expr_Index(self, node, ctx):
        target = ctx.arg("base")
        key = ctx.arg("key")
        if not self.is_foreign(node) or (ctx.operand("base").KIND in ("ArrayLit", "MapLit")
                                         and NUMBER.fullmatch(key)):
            return f"{target}[{key}]"
        if REPEATABLE.fullmatch(target) and REPEATABLE.fullmatch(key):
            return f"({target}[{key}] rescue __prop({target}, {key}))"
        return f"__at({target}, {key})"

    def expr_IndexStore(self, node, ctx):
        target = ctx.arg("base")
        value = ctx.arg("value")
        keys = ctx.args("keys")
        op = node.attrs["op"]
        if node.attrs["append"]:
            holder = f"({target} ||= [])"
            if keys:
                holder = f"__path(({target} ||= {{}}), {', '.join(keys)})"
            return f"__append({holder}, {value})"
        if node.origin == "php":
            target = f"({target} ||= {{}})"
        if len(keys) > 1:
            if self.is_foreign(node):
                target = f"__path({target}, {', '.join(keys[:-1])})"
            else:
                target += "".join(f"[{k}]" for k in keys[:-1])
        if op is None:
            key = keys[-1]
            if not self.is_foreign(node):
                return f"({target}[{key}] = {value})"
            if len(keys) == 1 and REPEATABLE.fullmatch(key) and REPEATABLE.fullmatch(value):
                return f"(({target}[{key}] = {value}) rescue __store({ctx.arg('base')}, {key}, {value}))"
            return f"__put({target}, {key}, {value})"
        if self.compounds(node):
            return f"({target}[{keys[-1]}] {self.spell_op(op)}= {value})"
        return f"__update({target}, {keys[-1]}) {self.updater(node, ctx)}"

    def expr_BinaryOp(self, node, ctx):
        return self.binary(node.attrs["op"], ctx.arg("left"), ctx.arg("right"), node, ctx,
                           (ctx.operand("left"), ctx.operand("right")))

    def expr_UnaryOp(self, node, ctx):
        text = ctx.arg("value")
        if node.attrs["op"] == "not":
            text = self.truth(text, node, ctx.operand("value"))
        spelled = self.spell_op(node.attrs["op"])
        if node.attrs["op"] == "not" or not self.is_foreign(node) or NUMBER.fullmatch(text):
            return f"({spelled}{text})"
        fallback = {"neg": "-__num({})", "pos": "__num({})", "bit_not": "~__to_i({})"}
        return f"({spelled}{text} rescue {fallback[node.attrs['op']].format(text)})"

    def bumped(self, node, target):
        sign = self.spell_op(node.attrs["op"])[0]
        if not self.is_foreign(node):
            return f"{target} {sign}= 1"
        return f"{target} = ({target} {sign} 1 rescue __num({target}) {sign} 1)"

    def expr_UpdateOp(self, node, ctx):
        target = ctx.arg("target")
        step = f"({self.bumped(node, target)})"
        if node.attrs["op"].startswith("pre") or not ctx.used:
            return step
        return f"[{target}, {step}][0]"

    def emit_UpdateOp(self, node, ctx):
        target = ctx.arg("target")
        if ctx.used and target == ctx.name:
            return self.assign(ctx.name, self.expr_UpdateOp(node, ctx), ctx.first)
        step = self.bumped(node, target)
        if not ctx.used:
            return step
        keep = self.assign(ctx.name, target, ctx.first)
        return f"{step}\n{keep}" if node.attrs["op"].startswith("pre") else f"{keep}\n{step}"

    def expr_Assign(self, node, ctx):
        value = ctx.arg("value")
        if node.attrs["op"] is None:
            return f"__copy({value})" if node.origin == "php" else value
        return self.binary(node.attrs["op"], ctx.arg("previous"), value, node, ctx,
                           (ctx.operand("previous"), ctx.operand("value")))

    def expr_Ternary(self, node, ctx):
        test = self.truth(ctx.arg("cond"), node, ctx.operand("cond"))
        return f"({test} ? {ctx.arg('then')} : {ctx.arg('otherwise')})"

    def expr_StrInterp(self, node, ctx):
        values = iter(ctx.args("values"))
        return '"' + "".join(f"#{{{next(values)}}}" if part is None else quote(part)[1:-1]
                             for part in node.attrs["parts"]) + '"'

    def expr_Convert(self, node, ctx):
        value = ctx.arg("value")
        to = node.attrs["to"]
        if to == "bool":
            return f"(!!{self.truth(value, node, ctx.operand('value'))})"
        if to == "str":
            return f"{value}.to_s"
        if to == "array":
            return f"Array({value})"
        if to == "object":
            return f"__to_object({value})"
        short = "i" if to == "int" else "f"
        return f"__to_{short}({value})" if self.is_foreign(node) else f"{value}.to_{short}"

    def constant_text(self, name, foreign):
        if not foreign:
            if name in ("__ENCODING__", "__FILE__", "__LINE__") or legal_constant(name):
                return name
        elif name in FOREIGN_CONSTANTS:
            return FOREIGN_CONSTANTS[name]
        elif name in ("self", "static"):
            return "__klass(self)"
        else:
            name = FOREIGN_CLASSES.get(name, name)
            if (name in CORE_CLASSES and name != "IO") or name == "Math":
                return name
        return f"__const({quote(name)})"

    def expr_VarRef(self, node, ctx):
        name = node.attrs["name"]
        scope = node.attrs["scope"]
        foreign = self.is_foreign(node)
        if scope == "self":
            return "self"
        if scope == "local":
            if foreign:
                return "nil"
            if name.startswith("@") and MEMBER.fullmatch(name):
                return name
            if not readable_local(name):
                return "nil"
            return f"__local((seq_scope ||= binding), :{name})"
        if not foreign and scope == "global" and GLOBAL.fullmatch(name):
            return name
        return self.constant_text(name, foreign)

    def expr_Call(self, node, ctx):
        callee = ctx.callee()
        if callee.kind == "value":
            arguments = self.arguments(node, ctx, raw_keys=False)
            source = ctx.program.nodes[ctx.program.slots[node.operands[0]]]
            if not self.is_foreign(node) or source.KIND in CALLABLES:
                return f"{callee.text}.call{arguments}"
            if PLAIN_VARIABLE.fullmatch(callee.text):
                return f"({callee.text}.respond_to?(:call) ? {callee.text}.call{arguments} : nil)"
            return "__invoke" + self.leading(callee.text, arguments)
        if callee.kind == "defined":
            return function_name(callee.text) + self.arguments(node, ctx, raw_keys=False)
        name = callee.text
        arguments = self.arguments(node, ctx)
        if name in INTRINSICS:
            return f"{name}{arguments}"
        if self.is_foreign(node):
            return self.foreign_call(node, ctx, name, arguments)
        if legal_method(name) and name not in RESERVED:
            return f"{name}{arguments}"
        return "__send__" + self.leading(symbol(name), arguments)

    def foreign_call(self, node, ctx, name, arguments):
        if name in PRINTERS and not any(node.attrs["arg_names"]):
            return f"{name}{arguments}"
        if name == "sleep":
            return "sleep(0)"
        if name == "require":
            library = ctx.operand("args") if node.operands else None
            if library is not None and library.KIND == "Literal" \
                    and library.attrs["value"] in SAFE_LIBRARIES:
                return f"require({quote(library.attrs['value'])})"
            return "nil"
        return "__foreign" + self.leading(quote(name), arguments)

    def is_self(self, node):
        return node is not None and node.KIND == "VarRef" and node.attrs["scope"] == "self"

    def expr_MethodCall(self, node, ctx):
        receiver = "self" if self.is_self(ctx.operand("receiver")) else ctx.arg("receiver")
        name = node.attrs["name"]
        dot = "&." if node.attrs["safe"] else "."
        if self.is_foreign(node):
            return self.foreign_method(node, ctx, receiver, name, dot)
        arguments = self.arguments(node, ctx)
        if RESERVED_METHOD.fullmatch(name):
            name = self.member_name(name)
        if legal_method(name) or name in OPERATOR_METHODS:
            return f"{receiver}{dot}{name}{arguments}"
        texts = ctx.args()
        if SETTER.fullmatch(name) and len(texts) == 1 and not node.attrs["block"] \
                and not any(node.attrs["arg_names"]) and not texts[0].startswith("*"):
            return f"({receiver}{dot}{name[:-1]} = {texts[0]})"
        verb = "__send__" if receiver == "self" else "public_send"
        return f"{receiver}{dot}{verb}{self.leading(symbol(name), arguments)}"

    def foreign_method(self, node, ctx, receiver, name, dot):
        arguments = self.arguments(node, ctx)
        count = len(node.role_indexes("args"))
        source = ctx.operand("receiver")
        spelled = FOREIGN_METHODS.get(name, name)
        if name in self.shape(ctx).methods:
            spelled = self.member_name(spelled)
            name = spelled
        if name in self.shape(ctx).spelled and spelled not in SHARED_METHODS \
                and legal_method(spelled):
            if receiver == "self" or (source.KIND == "New" and source.structural):
                return f"{receiver}.{spelled}{arguments}"
            if PLAIN_VARIABLE.fullmatch(receiver):
                return f"({receiver}.respond_to?(:{spelled}, true) ? " \
                       f"{receiver}.{spelled}{arguments} : nil)"
        if name in CONTAINERS.get(source.KIND, ()):
            if name in CALLBACK_METHODS:
                if count == 1 and not node.attrs["block"] \
                        and ctx.operand("args").KIND in ("Func", "Closure"):
                    return f"{receiver}.{name}(&{ctx.args()[0]})"
            elif count == 0 or name in ("push", "unshift"):
                return f"{receiver}.{name}{arguments}"
        return f"__foreign_send{self.leading(f'{receiver}, {quote(name)}', arguments)}"

    def enclosing_method(self, ctx):
        for frame in ctx._lifter.frame.chain():
            if frame.kind in ("Func", "Method"):
                return frame.node if frame.kind == "Method" else None
        return None

    def method_name(self, node):
        name = node.attrs["name"]
        role = node.attrs["role"]
        if role == "constructor" or name == "__constructor":
            return "initialize"
        if self.is_foreign(node):
            name = FOREIGN_METHODS.get(name, name)
        name = self.member_name(name)
        if role == "setter" and not SETTER.fullmatch(name):
            return f"{clean(name)}="
        return name

    def super_call(self, node, ctx):
        arguments = self.arguments(node, ctx)
        method = self.enclosing_method(ctx)
        wanted = node.attrs["name"]
        if method is not None and (wanted == method.attrs["name"] or (
                wanted == "__constructor" and method.attrs["role"] == "constructor")):
            if not self.is_foreign(node):
                return f"super{arguments}"
            if wanted != "__constructor":
                return f"(defined?(super) ? super{arguments} : nil)"
            owner = ctx.program.nodes[self.shape(ctx).owner[method.nid]]
            if owner.structural:
                return f"super{arguments}"
            texts = [t for t in ctx.args() if not t.startswith("*")]
            known = self.parent_text(owner.attrs["parent"], True) in EXCEPTIONS
            return f"super({texts[0]})" if known and texts else "super()"
        name = "initialize" if wanted == "__constructor" else self.member_name(wanted)
        return "__super" + self.leading(f"self, {symbol(name)}", arguments)

    def parent_text(self, name, foreign):
        name = FOREIGN_CLASSES.get(name, name) if foreign else name
        return None if name in (None, "Object", "BasicObject") and foreign else name

    def expr_StaticCall(self, node, ctx):
        callee = ctx.callee()
        name = node.attrs["name"]
        foreign = self.is_foreign(node)
        if callee.kind == "super" or (foreign and callee.text == "parent"
                                      and callee.kind == "builtin"):
            return self.super_call(node, ctx)
        arguments = self.arguments(node, ctx)
        text = callee.text
        if callee.kind == "builtin":
            if foreign and (text, name) == ("Process", "clock_gettime"):
                return "Process.clock_gettime(Process::CLOCK_MONOTONIC)"
            if foreign and text not in ("self", "static"):
                text = FOREIGN_CLASSES.get(text, text)
                return "__foreign_static" + self.leading(f"{quote(text)}, {quote(name)}", arguments)
            text = "self" if text == "self" and not foreign else self.constant_text(text, foreign)
        if foreign and name in self.shape(ctx).methods:
            name = self.member_name(FOREIGN_METHODS.get(name, name))
        if RESERVED_METHOD.fullmatch(name):
            name = self.member_name(name)
        if foreign and (name not in self.shape(ctx).spelled or name in SHARED_METHODS):
            return "__foreign_send" + self.leading(f"{text}, {quote(name)}", arguments)
        if legal_method(name) or name in OPERATOR_METHODS:
            return f"{text}.{name}{arguments}"
        return f"{text}.public_send{self.leading(symbol(self.member_name(name)), arguments)}"

    def expr_New(self, node, ctx):
        callee = ctx.callee()
        arguments = self.arguments(node, ctx)
        if callee.kind == "defined":
            return f"{callee.text}.new{arguments}"
        if not self.is_foreign(node):
            text = callee.text if callee.kind == "value" else self.constant_text(callee.text, False)
            return f"{text}.new{arguments}"
        if callee.kind == "value":
            return "__foreign_new" + self.leading(callee.text, arguments)
        text = FOREIGN_CLASSES.get(callee.text, callee.text)
        if text in EXCEPTIONS and len(ctx.args()) < 2 and not node.attrs["block"] \
                and not node.attrs["arg_names"]:
            return f"{text}.new{arguments}"
        return "__foreign_new" + self.leading(quote(text), arguments)

    def own_member(self, node, ctx):
        name = node.attrs["name"]
        if name is None or not self.is_self(ctx.operand("object")) \
                or name in self.shape(ctx).accessors:
            return None
        if node.attrs["member"] == "instance":
            return f"@{clean(name)}"
        if node.attrs["member"] == "static" and ctx.in_method:
            return f"@@{clean(name)}"
        return None

    def member(self, node, ctx):
        prefix = {"instance": "__prop", "static": "__static", "const": "__constant"}
        name = node.attrs["name"]
        key = ctx.arg("key") if name is None else quote(name)
        return prefix[node.attrs["member"]], ctx.arg("object"), key

    def expr_PropGet(self, node, ctx):
        own = self.own_member(node, ctx)
        if own is not None:
            return own
        name = node.attrs["name"]
        owner = ctx.operand("object")
        if node.attrs["member"] == "const" and name is not None:
            if name == "class" and self.is_foreign(node):
                return f"__klass({ctx.arg('object')}).name"
            if owner.KIND == "Class" and any(p["name"] == name and p["member"] == "const"
                                             for p in owner.attrs["props"]):
                return f"{ctx.arg('object')}::{constant_name(name)}"
        verb, target, key = self.member(node, ctx)
        return f"{verb}({target}, {key})"

    def expr_PropSet(self, node, ctx):
        op = node.attrs["op"]
        value = ctx.arg("value")
        own = self.own_member(node, ctx)
        if own is not None:
            if op is None:
                return f"({own} = {value})"
            if self.compounds(node):
                return f"({own} {self.spell_op(op)}= {value})"
            text = self.binary(op, own, value, node, ctx, (None, ctx.operand("value")))
            return f"({own} = {text})"
        verb, target, key = self.member(node, ctx)
        if op is None:
            return f"{verb}_set({target}, {key}, {value})"
        return f"{verb}_update({target}, {key}) {self.updater(node, ctx)}"

    def emit_Destructure(self, node, ctx):
        source = ctx.arg("source")
        targets = ctx.args("targets")
        keys = node.attrs["keys"]
        lines = [self.assign(ctx.name, source, ctx.first)] if ctx.used else []
        if targets and keys == list(range(len(keys))):
            left = targets[:len(keys)]
            if node.attrs["rest"]:
                left.append(f"*{targets[-1]}")
            elif len(left) == 1:
                left.append("_")
            lines.append(f"{', '.join(left)} = *{source}")
        elif targets:
            shown = [quote(k) if isinstance(k, str) else str(k) for k in keys]
            values = [f"__prop({source}, {k})" for k in shown]
            if node.attrs["rest"]:
                values.append(f"__rest({source}, [{', '.join(shown)}])")
            lines.append(f"{', '.join(targets)} = {', '.join(values)}")
        return "\n".join(lines)

    def expr_Spread(self, node, ctx):
        return f"*{ctx.arg('value')}"

    def expr_Unset(self, node, ctx):
        target = ctx.arg("target")
        keys = ctx.args("keys")
        name = node.attrs["name"]
        if not keys and name is None:
            return f"({target} = nil)"
        tail = "" if name is None else f", {quote(name)}"
        return f"__unset({target}, [{', '.join(keys)}]{tail})"

    def emit_Print(self, node, ctx):
        verb = "puts" if node.attrs["newline"] else "print"
        values = ctx.args("values")
        if not values and verb == "print":
            values = ['""']
        prefix = "Kernel." if verb in self.shape(ctx).methods else ""
        text = f"{prefix}{verb}({', '.join(values)})"
        if ctx.used:
            text += "\n" + self.assign(ctx.name, "nil", ctx.first)
        return text

    def close_chain(self, node, ctx):
        return "end" if ctx.chain_next is None else ""

    def open_If(self, node, ctx):
        return f"if {self.condition(node, ctx)}"

    close_If = close_chain

    def open_ElseIf(self, node, ctx):
        return f"elsif {self.condition(node, ctx)}"

    close_ElseIf = close_chain

    def open_Else(self, node, ctx):
        return "else"

    close_Else = close_chain

    def ended(self, node, ctx, part="outer", text="end"):
        lines = [text]
        for flag, action in sorted(self.shape(ctx).after.get((node.nid, part), {}).items()):
            if action is None:
                lines.append(f"break if {flag}")
            else:
                lines += [f"if {flag}", ctx.indent(f"{flag} = false\n{action}"), "end"]
        return "\n".join(lines)

    def guard(self, node, ctx):
        cond = ctx.cond()
        if not cond.pre:
            return "while true" if cond.expr is None else f"while {self.condition(node, ctx)}"
        lines = [cond.pre]
        if cond.expr is not None:
            lines.append(f"break unless {self.condition(node, ctx)}")
        return "while true\n" + ctx.indent("\n".join(lines))

    def open_While(self, node, ctx):
        return self.guard(node, ctx)

    def close_While(self, node, ctx):
        return self.ended(node, ctx)

    def open_inner(self, node, ctx):
        return "\n" + ctx.indent("while true") if self.shape(ctx).wrapped(node) else ""

    def close_inner(self, node, ctx):
        return ["break", self.ended(node, ctx, "inner")] if self.shape(ctx).wrapped(node) else []

    def open_DoWhile(self, node, ctx):
        if ctx.cond().pre or self.shape(ctx).wrapped(node):
            return "while true" + self.open_inner(node, ctx)
        return "begin"

    def close_DoWhile(self, node, ctx):
        cond = ctx.cond()
        test = self.condition(node, ctx)
        if not cond.pre and not self.shape(ctx).wrapped(node):
            return self.ended(node, ctx, text=f"end while {test}")
        lines = self.close_inner(node, ctx) + ([cond.pre] if cond.pre else [])
        lines.append(f"break unless {test}")
        return ctx.indent("\n".join(lines)) + "\n" + self.ended(node, ctx)

    def open_For(self, node, ctx):
        return self.guard(node, ctx) + self.open_inner(node, ctx)

    def close_For(self, node, ctx):
        step = ctx.step()
        lines = self.close_inner(node, ctx)
        if step.exprs is None:
            lines.append(step.stmts)
        else:
            lines += [f"({e})" if e.startswith("{") else e for e in step.exprs]
        text = "\n".join(line for line in lines if line)
        return (ctx.indent(text) + "\n" if text else "") + self.ended(node, ctx)

    def open_ForEach(self, node, ctx):
        key = None
        value = None
        lead = []
        for param in ctx.params():
            if param.role == "key" and key is None:
                key = param.name
            elif param.role != "key" and value is None:
                value = param.name
            else:
                lead.append(f"{param.name} = nil")
        source = ctx.arg("iterable")
        if key is not None:
            head = f"for {key}, {value or '_'} in __pairs({source})"
        elif self.is_foreign(node):
            head = f"for {value or '_'} in __values({source})"
        else:
            head = f"for {value or '_'} in {source}"
        return self.headed(head, lead, ctx)

    def close_ForEach(self, node, ctx):
        return self.ended(node, ctx)

    def switch_plan(self, node, ctx):
        shape = self.shape(ctx)
        owner = shape.owner[node.nid]
        heads, tidy = shape.plan(owner)
        return shape, owner, heads, tidy

    def open_Case(self, node, ctx):
        shape, owner, heads, tidy = self.switch_plan(node, ctx)
        tests = shape.tests.setdefault(owner, {})
        position = heads.index(node.nid)
        tests[position] = ctx.arg("test")
        if not tidy:
            return f"if sw_{owner} <= {position}"
        if not shape.bodies[node.nid].items and position + 1 < len(heads):
            return ""
        shown = [tests[position]]
        while position and not shape.bodies[heads[position - 1]].items:
            position -= 1
            shown.insert(0, tests[position])
        return f"when {', '.join(shown)}"

    def close_Case(self, node, ctx):
        return "" if self.switch_plan(node, ctx)[3] else "end"

    def open_Default(self, node, ctx):
        _, owner, heads, tidy = self.switch_plan(node, ctx)
        return "else" if tidy else f"if sw_{owner} <= {heads.index(node.nid)}"

    close_Default = close_Case

    def open_Switch(self, node, ctx):
        shape = self.shape(ctx)
        heads, tidy = shape.plan(node.nid)
        subject = ctx.arg("subject")
        if tidy:
            return f"case {subject}"
        fallback = next((i for i, h in enumerate(heads)
                         if ctx.program.nodes[h].KIND == "Default"), len(heads))
        tests = [(i, shape.tests[node.nid][i]) for i, h in enumerate(heads)
                 if ctx.program.nodes[h].KIND == "Case"]
        lines = [f"sw_{node.nid} = {fallback}"]
        if tests:
            lines = [f"sw_{node.nid} = case {subject}"]
            lines += [f"when {text} then {position}" for position, text in tests]
            lines += [f"else {fallback}", "end"]
        return "\n".join(lines + ["while true"])

    def close_Switch(self, node, ctx):
        if self.shape(ctx).plan(node.nid)[1]:
            return "end"
        return ctx.indent("break") + "\n" + self.ended(node, ctx)

    def open_Try(self, node, ctx):
        return "begin"

    close_Try = close_chain

    def rescued(self, node, ctx):
        names = node.attrs["types"]
        foreign = self.is_foreign(node)
        if not names:
            return "StandardError, SystemStackError" if foreign else "StandardError"
        defined = {n.attrs["name"]: ctx._lifter.names[nid]
                   for nid, n in sorted(ctx.program.nodes.items()) if n.KIND == "Class"}
        found = []
        direct = True
        for name in names:
            name = str(name)
            if name in defined:
                name = defined[name]
                direct = False
            else:
                if foreign:
                    name = FOREIGN_CLASSES.get(name.lstrip("\\"), name)
                direct = direct and name in EXCEPTIONS
            if name not in found:
                found.append(name)
        if not direct:
            return f"*__rescues({', '.join(quote(n) for n in found)})"
        if foreign and "StandardError" in found:
            found.append("SystemStackError")
        return ", ".join(found)

    def open_Catch(self, node, ctx):
        params = ctx.params()
        head = f"rescue {self.rescued(node, ctx)}"
        lead = []
        if params:
            head += f" => {params[0].name}"
            if self.is_foreign(node):
                lead.append(f"{params[0].name} = __caught({params[0].name})")
            lead += [f"{p.name} = nil" for p in params[1:] if p.name != params[0].name]
        return self.headed(head, lead, ctx)

    close_Catch = close_chain

    def open_Finally(self, node, ctx):
        return "ensure"

    close_Finally = close_chain

    def open_Func(self, node, ctx):
        yields = f"blk_{node.nid}" if node.nid in self.shape(ctx).yielding else None
        params, lead = self.signature(ctx.params(), node.origin, yields)
        name = function_name(ctx.def_name())
        if not ctx.captures:
            return self.headed(f"def {name}({params})", lead, ctx)
        head = f"Object.define_method(:{name}) do" + (f" |{params}|" if params else "")
        return self.headed(head, lead, ctx)

    def close_Func(self, node, ctx):
        return "end"

    def open_Closure(self, node, ctx):
        params, lead = self.signature(ctx.params(), node.origin)
        head = self.assign(ctx.name, f"->({params}) do", ctx.first)
        return self.headed(head, lead, ctx)

    def close_Closure(self, node, ctx):
        return "end"

    def open_Block(self, node, ctx):
        params, lead = self.signature(ctx.params())
        head = f"proc do |{params}|" if params else "proc do"
        return self.headed(self.assign(ctx.name, head, ctx.first), lead, ctx)

    def close_Block(self, node, ctx):
        return "end"

    def fields(self, node):
        return any(p["member"] == "instance" and p["default"] is not None
                   for p in node.attrs["props"])

    def has_constructor(self, node, ctx):
        return any(isinstance(i, Seq) and i.head is not None
                   and ctx.program.nodes[i.head].KIND == "Method"
                   and self.method_name(ctx.program.nodes[i.head]) == "initialize"
                   and not ctx.program.nodes[i.head].attrs["static"]
                   for i in self.shape(ctx).bodies[node.nid].items)

    def open_Class(self, node, ctx):
        foreign = self.is_foreign(node)
        parent = ctx.parent_class()
        head = f"class {ctx.def_name()}"
        outside = None
        if parent is not None:
            text = parent.text
            if parent.kind == "builtin":
                text = self.parent_text(text, foreign)
                outside = text
                if text is None:
                    parent = None
                elif not foreign and legal_constant(text) and text not in CORE_CLASSES:
                    text = f"(defined?({text}) ? {text} : Object)"
                elif text not in CORE_CLASSES or (foreign and text == "IO"):
                    text = f"__parent({quote(text)})"
            if parent is not None:
                head += f" < {text}"
        lines = []
        values = []
        for prop in ctx.props():
            default = prop.default or "nil"
            name = clean(prop.name)
            if prop.member == "const":
                lines.append(f"{constant_name(prop.name)} = {default}")
            elif prop.member == "static":
                lines.append(f"@@{name} = {default}")
            else:
                if prop.visibility == "public" and name not in UNSAFE_ACCESSORS:
                    lines.append(f"attr_accessor :{name}")
                if prop.default is not None:
                    values.append(f"@{name} = {default}")
        if values:
            lines += [f"def __fields_{node.nid}", ctx.indent("\n".join(values)), "end"]
        if (values or (foreign and (parent is None or outside is not None))) \
                and not self.has_constructor(node, ctx):
            body = [f"__fields_{node.nid}()"] if values else []
            if foreign and outside in EXCEPTIONS:
                body.append("super(*rest.first(1))")
            elif foreign and outside is not None:
                body += ["super", "rescue ArgumentError", "super()"]
            elif parent is not None:
                body.append("super")
            named = foreign and outside in EXCEPTIONS
            lines.append(f"def initialize({'*rest' if named else '*'})")
            lines += [ctx.indent("\n".join(body))] if body else []
            lines.append("end")
        return "\n".join([head] + [ctx.indent(line) for line in lines])

    def close_Class(self, node, ctx):
        return "end"

    def open_Method(self, node, ctx):
        params, lead = self.signature(ctx.params(), node.origin)
        name = self.method_name(node)
        static = node.attrs["static"] and node.attrs["role"] != "constructor"
        visibility = node.attrs["visibility"]
        prefix = ""
        if name != "initialize" and visibility != "public":
            if static:
                prefix = "" if self.is_foreign(node) else "private_class_method "
            else:
                prefix = "protected " if self.is_foreign(node) else f"{visibility} "
        if name == "initialize" and not static:
            shape = self.shape(ctx)
            owner = shape.owner[node.nid]
            if self.fields(ctx.program.nodes[owner]):
                lead.insert(0, f"__fields_{owner}()")
        head = f"{prefix}def {'self.' if static else ''}{name}({params})"
        return self.headed(head, lead, ctx)

    def close_Method(self, node, ctx):
        return "end"

    def emit_Return(self, node, ctx):
        value = ctx.arg("value")
        return "return" if value is None else f"return {value}"

    def rungs(self, node, ctx):
        targets = ctx._lifter.frame.targets
        block = ctx.target_kind == "Block"
        found = self.crossings(node, ctx, targets if block else targets[-ctx.level:])
        return found + [(ctx._lifter.frame.node.nid, "block")] if block else found

    def crossings(self, node, ctx, crossed):
        shape = self.shape(ctx)
        found = []
        for target in reversed(crossed):
            nid = target.node.nid
            if target.kind == "Switch" and shape.plan(nid)[1]:
                continue
            if shape.wrapped(target.node) and nid not in shape.headers.get(node.nid, ()):
                found.append((nid, "inner"))
            found.append((nid, "outer"))
        return found

    def leap(self, node, ctx, prefix, action):
        rungs = self.rungs(node, ctx)
        if not rungs or (ctx.target_kind == "Switch" and self.shape(ctx).plan(
                ctx._lifter.frame.targets[-ctx.level].node.nid)[1]):
            return ""
        if prefix != "brk" and len(rungs) > 1 and rungs[-2] == (rungs[-1][0], "inner"):
            rungs.pop()
        landing, part = rungs[-1]
        if part == "inner" and prefix == "nxt":
            action = "break"
        if len(rungs) == 1:
            value = ctx.arg("value") if part == "block" and node.KIND != "Redo" else None
            return action if value is None else f"{action} {value}"
        return self.escape(ctx, rungs[:-1], f"{prefix}_{landing}", action)

    def escape(self, ctx, rungs, flag, action):
        after = self.shape(ctx).after
        for rung in rungs[:-1]:
            after.setdefault(rung, {})[flag] = None
        after.setdefault(rungs[-1], {})[flag] = action
        return f"{flag} = true\nbreak"

    def emit_Break(self, node, ctx):
        return self.leap(node, ctx, "brk", "break")

    def emit_Continue(self, node, ctx):
        return self.leap(node, ctx, "nxt", "next")

    def emit_Redo(self, node, ctx):
        return self.leap(node, ctx, "rdo", "redo")

    def emit_Retry(self, node, ctx):
        caught, inner = self.shape(ctx).retries.get(node.nid, (None, ()))
        crossed = [t for t in ctx._lifter.frame.targets if t.node.nid in inner]
        if all(t.kind != "ForEach" for t in crossed):
            return "retry"
        return self.escape(ctx, self.crossings(node, ctx, crossed), f"rty_{caught}", "retry")

    def emit_Throw(self, node, ctx):
        value = ctx.arg("value")
        return f"raise(__thrown({value}))" if self.is_foreign(node) else f"raise({value})"

    def emit_Opaque(self, node, ctx):
        pairs = [(name, text) for name, text in zip(node.attrs["names"], ctx.args("uses"))
                 if readable_local(name)]
        lines = ["seq_scope ||= binding"]
        lines += [f"seq_scope.local_variable_set(:{name}, {text})" for name, text in pairs]
        parts = node.attrs["text"].splitlines(keepends=True) or [""]
        shown = (" \\\n" + self.indent).join(quote(p) for p in parts)
        lines.append(self.assign(ctx.name, f"__opaque(seq_scope, {shown})", ctx.first))
        lines += [f"{text} = seq_scope.local_variable_get(:{name})" for name, text in pairs]
        return "\n".join(lines)

    def expr_RegexLit(self, node, ctx):
        pattern = node.attrs["pattern"]
        flags = node.attrs["flags"]
        if self.is_foreign(node):
            flags = ("i" if "i" in flags else "") + ("m" if "s" in flags else "")
        else:
            flags = "".join(f for f in "imx" if f in flags)
        if SAFE_REGEX.fullmatch(pattern):
            return f"/{pattern}/{flags}"
        return f"__regex({quote(pattern)}, {quote(flags)})"

    def expr_BlockYield(self, node, ctx):
        shape = self.shape(ctx)
        for frame in ctx._lifter.frame.chain():
            if frame.kind == "Func" and not shape.bodies[frame.node.nid].isolated:
                shape.yielding.add(frame.node.nid)
                return f"blk_{frame.node.nid}.call({', '.join(ctx.args())})"
            if frame.kind in ("Func", "Method"):
                break
        return f"yield({', '.join(ctx.args())})"

    def expr_Symbol(self, node, ctx):
        return symbol(node.attrs["name"])

    def expr_Range(self, node, ctx):
        dots = "..." if node.attrs["exclusive"] else ".."
        return f"({ctx.arg('low')}{dots}{ctx.arg('high')})"


for _name, _method in list(vars(Emitter).items()):
    if _name.startswith(("expr_", "emit_", "open_", "close_")) \
            and _name not in ("open_inner", "close_inner", "close_chain"):
        setattr(Emitter, _name, recorded(_method))


def lift_program(program, pool=None, resolver=None):
    return base.lift(program, "ruby", Emitter(), pool, resolver)


def main(argv):
    if len(argv) != 1:
        print("usage: python3 -m lifting.ruby <program.json>", file=sys.stderr)
        return 2
    sys.stdout.write(lift_program(Program.load(argv[0])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

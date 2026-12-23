CORE_CONSTANTS = (Object.constants + [:Set]).to_h { [_1, true] }

require "prism"
require "json"
require "yaml"

module Ast
  def self.each(node, &block)
    stack = [node]
    until stack.empty?
      current = stack.pop
      yield current
      stack.concat(current.compact_child_nodes.reverse)
    end
  end

  def self.literal(node)
    case node
    when Prism::StringNode then node.unescaped
    when Prism::SymbolNode then node.unescaped
    when Prism::InterpolatedStringNode
      parts = node.parts.map { literal(_1) }
      parts.all? ? parts.map { _1.dup.force_encoding(Encoding::BINARY) }.join.force_encoding(node.parts.first.unescaped.encoding) : nil
    end
  end

  def self.arguments(call)
    call.arguments ? call.arguments.arguments : []
  end
end

module Extractor
  SNIPPET_ARGUMENT = {
    assert_equal: 1,
    assert_match: 1,
    assert_not_match: 1,
    assert_finish: 1,
    assert_normal_exit: 0,
    assert_valid_syntax: 0
  }.freeze

  KERNEL_NAMES = (
    Object.new.singleton_class.private_instance_methods +
    Object.instance_methods +
    Module.private_instance_methods +
    Module.instance_methods +
    %i[using include public private]
  ).to_h { [_1, true] }

  HARNESS_NAMES = %i[
    flunk pass omit pend skip should should_not raise_error be_nil be_true be_false
    be_kind_of be_an_instance_of equal eql be_close be_nan be_positive_infinity
    be_negative_infinity be_empty be_frozen be_computed_by complain
    have_instance_method have_method
  ].to_h { [_1, true] }

  SUBPROCESS_HELPERS = %i[
    assert_in_out_err assert_separately assert_ruby_status assert_ractor
    assert_no_memory_leak assert_linear_performance assert_normal_exit
  ].to_h { [_1, true] }

  REFLECTIVE = %i[send __send__ public_send method define_method instance_method respond_to?].to_h { [_1, true] }

  module_function

  def run(root, files)
    files.each do |path, kind|
      source = File.binread(File.join(root, path)).force_encoding(Encoding::UTF_8)
      send(kind, path, source)
    end
  end

  def emit(path, extraction, code, rejection = nil)
    record = { path: path, extraction: extraction }
    record[:code] = [code].pack("m0") if code
    record[:rejection] = rejection if rejection
    $stdout.puts(JSON.generate(record))
  end

  def whole_file(path, source)
    emit(path, "whole_file", source)
  end

  def benchmark_file(path, source)
    emit(path, "benchmark", source)
  end

  def bootstraptest(path, source)
    Ast.each(Prism.parse(source).value) do |node|
      next unless node.is_a?(Prism::CallNode) && node.receiver.nil?
      index = SNIPPET_ARGUMENT[node.name]
      next unless index
      argument = Ast.arguments(node)[index]
      next unless argument
      code = Ast.literal(argument)
      emit(path, "bootstraptest_snippet", code, code ? nil : "non_literal")
    end
  end

  def benchmark_yaml(path, source)
    document = YAML.unsafe_load(source)
    return unless document.is_a?(Hash)
    entries = document["benchmark"]
    entries = [entries] if entries.is_a?(String)
    entries = entries.map { |name, script| script.is_a?(Hash) ? script : { "name" => name, "script" => script || name } } if entries.is_a?(Hash)
    Array(entries).each do |entry|
      entry = { "script" => entry } if entry.is_a?(String)
      next unless entry.is_a?(Hash)
      body = entry["script"] || entry["name"]
      next unless body.is_a?(String)
      preludes = [document["prelude"], entry["prelude"]].grep(String)
      emit(path, "benchmark", [*preludes, body].map { _1.end_with?("\n") ? _1 : "#{_1}\n" }.join)
    end
  end

  def test_ruby(path, source)
    tree = Prism.parse(source).value
    defined = method_names(tree)
    Ast.each(tree) do |node|
      next unless node.is_a?(Prism::DefNode) && node.name.start_with?("test_") && node.receiver.nil?
      next if node.parameters || node.body.nil?
      consider(path, "test_method_body", body_source(source, node, node.def_keyword_loc, node.end_keyword_loc), defined)
    end
  end

  def spec(path, source)
    tree = Prism.parse(source).value
    defined = method_names(tree)
    Ast.each(tree) do |node|
      next unless node.is_a?(Prism::CallNode) && node.name == :it && node.receiver.nil?
      block = node.block
      next unless block.is_a?(Prism::BlockNode) && block.body && !block.parameters
      consider(path, "spec_body", body_source(source, block, block.opening_loc, block.closing_loc), defined)
    end
  end

  def method_names(tree)
    names = {}
    Ast.each(tree) do |node|
      case node
      when Prism::DefNode then names[node.name] = true
      when Prism::AliasMethodNode then names[node.new_name.unescaped.to_sym] = true if node.new_name.is_a?(Prism::SymbolNode)
      when Prism::CallNode
        next unless %i[define_method attr_reader attr_accessor alias_method].include?(node.name)
        Ast.arguments(node).grep(Prism::SymbolNode) { names[_1.unescaped.to_sym] = true }
      end
    end
    names
  end

  def body_source(source, owner, opening, closing)
    body = owner.body
    return body.slice unless closing && opening.start_line < closing.start_line
    lines = source.lines[opening.start_line...(closing.start_line - 1)]
    return body.slice if lines.empty?
    text = lines.join
    body.is_a?(Prism::BeginNode) && body.begin_keyword_loc.nil? ? "begin\n#{text}end\n" : text
  end

  def consider(path, extraction, code, defined_elsewhere)
    emit(path, extraction, code, standalone?(code, defined_elsewhere) ? nil : "not_standalone")
  end

  def standalone?(code, defined_elsewhere)
    parsed = Prism.parse(code)
    return true unless parsed.success?
    local_methods = method_names(parsed.value)
    local_constants = {}
    Ast.each(parsed.value) do |node|
      case node
      when Prism::ConstantWriteNode, Prism::ConstantOrWriteNode, Prism::ConstantTargetNode
        local_constants[node.name] = true
      when Prism::ClassNode, Prism::ModuleNode
        local_constants[node.name] = true
      end
    end
    Ast.each(parsed.value) do |node|
      case node
      when Prism::ConstantReadNode
        return false unless CORE_CONSTANTS[node.name] || local_constants[node.name]
      when Prism::CallNode
        return false unless call_allowed?(node, local_methods, defined_elsewhere)
      else
        return false if node.type.start_with?("instance_variable", "class_variable")
      end
    end
    true
  end

  def call_allowed?(node, local_methods, defined_elsewhere)
    name = node.name
    return false if SUBPROCESS_HELPERS[name]
    if REFLECTIVE[name]
      target = Ast.arguments(node).first
      if target.is_a?(Prism::SymbolNode)
        symbol = target.unescaped.to_sym
        return false if defined_elsewhere[symbol] && !local_methods[symbol]
      end
    end
    return true unless node.receiver.nil? || node.receiver.is_a?(Prism::SelfNode)
    return true if local_methods[name]
    return false if defined_elsewhere[name]
    KERNEL_NAMES[name] || HARNESS_NAMES[name] || name.start_with?("assert", "refute")
  end
end

module Checker
  ALLOWED_FEATURES = %w[
    set json bigdecimal securerandom objspace weakref delegate forwardable ostruct
    stringio strscan rbconfig timeout date time
  ].to_h { [_1, true] }

  NETWORK_CONSTANTS = %i[Socket BasicSocket IPSocket TCPServer TCPSocket UDPSocket UNIXServer UNIXSocket Addrinfo Net].to_h { [_1, true] }

  FILE_MUTATORS = %i[
    delete unlink rename chmod lchmod chown lchown write binwrite truncate symlink link mkfifo utime lutime
  ].to_h { [_1, true] }

  DIRECTORY_MUTATORS = %i[rmdir mkdir chdir delete unlink chroot mktmpdir].to_h { [_1, true] }

  REFLECTIVE_TARGETS = {
    system: "command", exec: "command", spawn: "command", fork: "command", "`": "command", syscall: "command",
    exit!: "exit_bang", trap: "signal", gets: "stdin", load: "load", require: "require",
    require_relative: "load", sleep: "sleep", open: "popen"
  }.freeze

  EVALUATORS = %i[eval instance_eval class_eval module_eval class_exec].to_h { [_1, true] }

  module_function

  def verdict(source, path)
    return "syntax" unless compiles?(source, path)
    unsafe(Prism.parse(source).value, 0)
  end

  def compiles?(source, path)
    return false unless Prism.parse(source).success?
    RubyVM::InstructionSequence.compile(source, path)
    true
  rescue SyntaxError, StandardError
    false
  end

  def unsafe(tree, depth)
    Ast.each(tree) do |node|
      rule = rule_for(node, depth)
      return rule if rule
    end
    nil
  end

  def constant_name(node)
    case node
    when Prism::ConstantReadNode then node.name
    when Prism::ConstantPathNode then node.parent.nil? ? node.name : nil
    end
  end

  def rule_for(node, depth)
    case node
    when Prism::XStringNode, Prism::InterpolatedXStringNode then "command"
    when Prism::ConstantReadNode then constant_rule(node.name)
    when Prism::ConstantPathNode then node.parent.nil? ? constant_rule(node.name) : nil
    when Prism::GlobalVariableReadNode then %i[$stdin $< $*].include?(node.name) ? "stdin" : nil
    when Prism::CallNode then call_rule(node, depth)
    end
  end

  def constant_rule(name)
    return "process" if name == :Process
    return "file_write" if name == :FileUtils || name == :Tempfile
    return "network" if NETWORK_CONSTANTS[name]
    "stdin" if %i[STDIN ARGV ARGF].include?(name)
  end

  def call_rule(node, depth)
    name = node.name
    receiver = node.receiver && constant_name(node.receiver)
    arguments = Ast.arguments(node)
    kernel = node.receiver.nil? || receiver == :Kernel || node.receiver.is_a?(Prism::SelfNode)
    return "exit_bang" if name == :exit!
    return "popen" if name == :popen
    return "signal" if name == :trap && (kernel || receiver == :Signal)
    return "file_write" if (receiver == :File || receiver == :IO) && (FILE_MUTATORS[name] || (%i[open new].include?(name) && writes?(arguments)))
    return "file_write" if receiver == :Dir && DIRECTORY_MUTATORS[name]
    return "popen" if (receiver == :File || receiver == :IO) && piped?(arguments.first)
    return "file_relative" if name == :__dir__ || file_relative?(node)
    if EVALUATORS[name]
      found = evaluated_rule(arguments, depth)
      return found if found
    end
    if %i[send __send__ public_send method].include?(name) && arguments.first.is_a?(Prism::SymbolNode)
      found = REFLECTIVE_TARGETS[arguments.first.unescaped.to_sym]
      return found if found
    end
    return "require" if name == :autoload && !allowed_feature?(arguments.last)
    return unless kernel
    case name
    when :system, :exec, :spawn, :fork, :"`", :syscall then "command"
    when :gets, :readline, :readlines then "stdin"
    when :load, :require_relative then "load"
    when :require then allowed_feature?(arguments.first) ? nil : "require"
    when :sleep then short_sleep?(arguments) ? nil : "sleep"
    when :open then open_rule(arguments)
    end
  end

  def allowed_feature?(node)
    node.is_a?(Prism::StringNode) && ALLOWED_FEATURES[node.unescaped.delete_suffix(".rb")]
  end

  def short_sleep?(arguments)
    return false unless arguments.size == 1
    case (argument = arguments.first)
    when Prism::IntegerNode, Prism::FloatNode, Prism::RationalNode then argument.value <= 1
    else false
    end
  end

  def writes?(arguments)
    mode = arguments[1]
    keywords = arguments.grep(Prism::KeywordHashNode).first
    return true if keywords && keywords.slice.match?(/mode|flags/)
    return false if mode.nil? || mode.is_a?(Prism::KeywordHashNode)
    return true unless mode.is_a?(Prism::StringNode)
    mode.unescaped.split(":").first.to_s.match?(/[wa+]/)
  end

  def piped?(node)
    node.is_a?(Prism::StringNode) && node.unescaped.start_with?("|")
  end

  def open_rule(arguments)
    target = arguments.first
    return unless target
    return "popen" unless target.is_a?(Prism::StringNode)
    return "popen" if piped?(target)
    "file_write" if writes?(arguments)
  end

  def file_relative?(node)
    return false unless %i[dirname expand_path join realpath absolute_path].include?(node.name)
    Ast.arguments(node).any?(Prism::SourceFileNode)
  end

  def evaluated_rule(arguments, depth)
    return if depth > 3
    code = arguments.first && Ast.literal(arguments.first)
    return unless code && code.valid_encoding?
    unsafe(Prism.parse(code).value, depth + 1)
  end

  def run(paths)
    paths.each do |path|
      source = File.binread(path).force_encoding(Encoding::UTF_8)
      $stdout.puts(JSON.generate(path: path, rule: verdict(source, path)))
      $stdout.flush
    end
  end
end

$VERBOSE = nil
request = JSON.parse($stdin.read)
case ARGV.fetch(0)
when "extract" then Extractor.run(request.fetch("root"), request.fetch("files"))
when "check" then Checker.run(request.fetch("paths"))
end

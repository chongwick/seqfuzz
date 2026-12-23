require "json"
require "prism"

def encode_text(text)
  if text.encoding == Encoding::UTF_8 || text.encoding == Encoding::US_ASCII
    return text.dup.force_encoding(Encoding::UTF_8) if text.valid_encoding?
  elsif text.ascii_only?
    return text.dup.force_encoding(Encoding::UTF_8)
  end
  { "bytes" => text.b.unpack("C*").pack("U*") }
end

def encode_value(value)
  case value
  when Prism::Node then encode_node(value)
  when Prism::Location then [value.start_offset, value.end_offset]
  when Array then value.map { |item| encode_value(item) }
  when Symbol then encode_text(value.name)
  when String then encode_text(value)
  when Integer, Float, true, false, nil then value
  else value.to_s
  end
end

FIELDS = Hash.new do |cache, node_class|
  cache[node_class] = Prism::Reflection.fields_for(node_class)
end

def encode_node(node)
  result = { "type" => node.class.name.split("::").last }
  result["loc"] = [node.location.start_offset, node.location.end_offset]
  FIELDS[node.class].each do |field|
    if field.is_a?(Prism::Reflection::FlagsField)
      result["flags"] = field.flags.select { |flag| node.public_send(flag) }.map { |flag| flag.name.delete_suffix("?") }
    else
      result[field.name.name] = encode_value(node.public_send(field.name))
    end
  end
  result
end

parsed = Prism.parse_file(ARGV.fetch(0))
unless parsed.success?
  parsed.errors.each { |error| warn "#{error.location.start_line}: #{error.message}" }
  exit 1
end
puts JSON.generate(encode_node(parsed.value), max_nesting: 0, allow_nan: true)

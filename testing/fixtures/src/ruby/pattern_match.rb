data = { name: "x", list: [1, 2] }
case data
in { name: String => who, list: [first, *] }
  puts who, first
end
puts "after"

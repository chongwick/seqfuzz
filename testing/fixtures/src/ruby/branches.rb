x = 7
if x > 10
  puts "big"
elsif x > 5
  puts "medium"
else
  puts "small"
end
unless x == 7
  puts "other"
else
  puts "seven"
end
puts "odd" if x.odd?
puts "even" unless x.odd?
size = if x > 3 then "long" else "short" end
puts size

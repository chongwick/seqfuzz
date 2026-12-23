[1, 2, 3].each do |x|
  case x
  when 1 then puts "one"
  when 2 then break
  else puts "other"
  end
end
kept = [1, 2, 3].reject do |x|
  case x
  when 2 then true
  else false
  end
end
puts kept
found = for i in [1, 2]
  break
end
puts found.nil?

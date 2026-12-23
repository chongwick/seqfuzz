i = 0
while i < 6
  i += 1
  case i
  when 1 then next
  when 4 then break
  else puts i
  end
end
[1, 2, 3].each do |v|
  case v
  when 2 then break
  end
  puts v
end

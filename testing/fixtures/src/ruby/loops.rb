i = 0
while i < 5
  i += 1
  next if i == 2
  break if i == 4
end
until i == 0
  i -= 1
end
i += 1 while i < 3
begin
  i -= 1
end while i > 0
loop do
  i += 1
  break if i > 3
end
for item in [1, 2, 3]
  i += item
end
for key, val in { a: 1 }
  p key, val
end
found = while true do break 42 end
p i, found

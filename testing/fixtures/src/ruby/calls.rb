def area(w, h: 2, **rest)
  w * h
end
value = area(3, h: 4)
text = "abc".upcase
missing = nil
p value, text, missing&.length, missing&.sub("a") { |m| m * 2 }
helper(1, *[2, 3])
puts [1, 2].first(1).inspect

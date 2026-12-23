def kind(v)
  case v
  when Integer, Float then "number"
  when "a".."f" then "letter"
  when /z+/
    "zed"
  when nil
    "nothing"
  else
    "unknown"
  end
end
p kind(1), kind("b"), kind("zz"), kind(nil), kind([])
n = 5
case
when n < 3 then puts "low"
when n < 9 then puts "mid"
end

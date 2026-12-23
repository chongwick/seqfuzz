def guarded(x)
  10 / x
rescue ZeroDivisionError
  0
ensure
  puts "checked"
end
p guarded(2), guarded(0)

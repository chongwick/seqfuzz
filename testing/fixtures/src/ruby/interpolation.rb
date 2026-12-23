name = "world"
text = "hello #{name} #{1 + 2}!"
symbol = :"key_#{name}"
pattern = /^#{name}$/i
puts text, symbol, pattern
puts <<~EOS
  first #{name}
  second
EOS

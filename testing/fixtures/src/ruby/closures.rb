add = ->(a, b = 1) { a + b }
fact = lambda { |n| n <= 1 ? 1 : n * fact.call(n - 1) }
shout = proc { |s| next "none" if s.nil?; s.upcase }
p add.(1, 2), add.call(4), fact.(5), shout["x"], shout.call(nil)
handle = method(:puts)
handle.call("hi")

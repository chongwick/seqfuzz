out = []
3.times { |i| out.push(i) }
1.upto(3) { |i| out.push(i) }
%w[a b].each_with_index { |s, i| out.push(s * i) }
squares = [1, 2, 3].map { |v| v * v }
names = [1, 2].map(&:to_s)
total = squares.inject(&:+)
p out, squares, names, total

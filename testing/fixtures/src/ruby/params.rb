def every(a, b = 2, c = a + b, *rest, last, key:, opt: 5, **extra, &blk)
  blk.call(a, b, c, rest, last, key, opt, extra)
end
every(1, 9, key: 3) { |*all| p all }
[[1, [2, 3]], [4, [5, 6]]].each { |a, (b, c)| p a + b + c }
p [1, 2].map { _1 * 2 }, [1, 2].map { it + 1 }

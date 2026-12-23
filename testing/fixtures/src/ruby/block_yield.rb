def twice(x)
  return nil unless block_given?
  yield x
  yield x + 1
end
def pass(&blk)
  twice(5, &blk)
end
r = twice(1) { |v| v * 10 }
s = pass { |v| v + 2 }
p r, s

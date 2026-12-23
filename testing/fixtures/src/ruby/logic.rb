def risky(n)
  raise ArgumentError, "low" if n < 0
  n
end
flag = true
other = false
both = flag && other
lazy = flag && risky(1)
either = other || risky(2)
pick = flag ? 1 : 2
deep = flag ? risky(3) : risky(-1)
flag and puts("yes")
other or puts("no")
p both, lazy, either, pick, deep, (not flag)

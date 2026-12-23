$counter = 0
$counter += 5
@total = 1
@total += 2
@memo ||= build(@total)
LIMIT = 10
def reads_limit
  LIMIT + 1
end
def writes_global
  $shared = 3
end
writes_global
p $counter, $shared, @total, LIMIT, Float::MAX, reads_limit

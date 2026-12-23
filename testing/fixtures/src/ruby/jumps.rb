def first_even(list)
  list.each do |v|
    next if v.odd?
    return v
  end
  nil
end
def pair
  return 1, 2
end
count = 0
3.times do
  count += 1
  redo if count == 2
end
p first_even([1, 3, 4]), pair, count

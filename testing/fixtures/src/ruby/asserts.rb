def boom
  raise TypeError, "bad"
end
assert_equal 4, 2 + 2
assert_equal([1], [1], "message")
assert 1 < 2
assert_nil nil
assert_raise(TypeError) { boom }
assert_same 1, 1

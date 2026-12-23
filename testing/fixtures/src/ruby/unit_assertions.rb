a = [1, 2]
assert_same(a, a)
assert_not_equal([1], a)
assert_kind_of(Array, a)
assert_instance_of(Array, a)
assert_include(a, 2)
assert_not_include(a, 5)
assert_match(/b/, "abc")
assert_respond_to(a, :each)
assert_in_delta(1.0, 1.0001, 0.01)
assert_empty([])
assert_predicate(a, :any?)
assert_operator(1, :<, 2)
assert_true(true)
refute_nil(a)
error = assert_raise(IndexError) { a.fetch(9) }
puts error.class
kept = assert_nothing_raised { a.size + 1 }
puts kept
assert_syntax_error("1 +", /unexpected/)
assert_valid_syntax("1 + 1", verbose: true)

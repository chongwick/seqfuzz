function f(x) { return x; }
assertEquals([1], f([1]));
assertSame(2, f(2));
shouldBe(f(3), 3);
assert.sameValue(f(4), 4);
assertTrue(f(true));
assertFalse(f(false));
assertNotEquals(1, f(2));
assertNull(f(null));
assertInstanceof(f([]), Array);
assertThrows(() => { throw new TypeError('x'); }, TypeError);
assertThrows("f(");
shouldThrow(f);
assert.throws(TypeError, function () { null.x; });
assertOptimized(f);
console.log('done', f(1));

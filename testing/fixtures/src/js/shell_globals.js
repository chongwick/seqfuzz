function hot(a) { return a | 0; }
noInline(hot);
noDFG(hot);
for (let i = 0; i < testLoopCount; i++) hot(i);
optimizeNextInvocation(hot);
gc();
fullGC();
$vm.toCacheableDictionary({a: hot(3)});
noInline(hot(4));
let error = new Test262Error('boom');
if (!(error instanceof Test262Error)) throw Test262Error('wrong');
class Custom extends Test262Error {}
assert.equals(fiatInt52(5), 5);
assertEqualsDelta(1.5, 1.5, 0.1);
assertMatches(/a/, 'cat');
verifyProperty(error, 'message', {value: hot(1)});
while (!isFinalTier()) { hot(1); }
if (hot(0)) assertUnreachable();
[1].forEach(print);
$262.evalScript('1');
assertPromiseResult(Promise.resolve(1), print);
assertOptimized(hot);

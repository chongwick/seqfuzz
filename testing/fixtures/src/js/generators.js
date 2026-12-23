function* count(n) {
  for (let i = 0; i < n; i++) { const back = yield i; if (back) return back; }
  yield* [7, 8];
  yield;
}
const g = function* () { yield 1; };
for (const v of count(2)) print(v);
print([...g()]);

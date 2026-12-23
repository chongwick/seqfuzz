class Counter {
  step = 2;
  static made = 0;
  start = Math.max(1, 0);
  constructor(n) { this.n = n; Counter.made++; }
  bump(by) { this.n += by * this.step; return this; }
  get twice() { return this.n * 2; }
  set twice(v) { this.n = v / 2; }
  static of(n) { return new Counter(n); }
}
const c = new Counter(3);
c.bump(2).bump(1);
c.twice = 40;
print(c.n, c.twice, Counter.of(1).n, Counter.made);

function kind(n) {
  if (n < 0) { return 'neg'; } else if (n === 0) { return 'zero'; } else if (n < 10) return 'small';
  else { return 'big'; }
}
let m;
if ((m = kind(3)) === 'x') print(1); else if ((m = kind(20)) === 'big') print(m); else print(2);

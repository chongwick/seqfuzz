var log = [];
function t(n) { log.push(n); return n; }
var x = 1;
print(x + (x = 5), x);
print(t(1) + (x = t(2)));
var r = t(0) ? t(3) : t(4);
r = t(0) && t(5) || t(6);
r = [x, x++, x];
var o = {v: 1};
var old = o.v++;
log[t(0)] = t(9);
log[x + 1] = x++;
t(7) && t(8);
x ? t(10) : t(11);
print(log, r, old, o.v);

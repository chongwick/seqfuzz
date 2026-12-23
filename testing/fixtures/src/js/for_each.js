var last;
for (const v of [1, 2, 3]) { if (v === 2) continue; last = v; }
for (var key in {a: 1, b: 2}) print(key);
var o = {};
for (o.p of [4, 5]) print(o.p);
for (last of 'xy') print(last);
print(last, key);

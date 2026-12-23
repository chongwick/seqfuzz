var i = 0;
while (i < 5) { i++; if (i === 2) continue; if (i === 4) break; }
do { i -= 1; } while (i > 0);
var re = /a/g, m;
while ((m = re.exec('banana')) !== null) print(m.index);
for (;;) { break; }
for (var j = 0, k = 9; j < k; j++, k--) {}
print(i, j, k);

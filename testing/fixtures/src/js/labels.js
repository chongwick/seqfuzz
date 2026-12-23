outer: for (var i = 0; i < 4; i++) {
  for (var j = 0; j < 4; j++) {
    if (j === 2) continue outer;
    if (i === 3) break outer;
  }
}
done: { if (i > 1) break done; print('not here'); }
print(i, j);

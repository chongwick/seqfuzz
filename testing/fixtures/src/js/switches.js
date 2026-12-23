function pick(v) {
  let out = '';
  for (let i = 0; i < 3; i++) {
    switch (v + i) {
      case 1: out += 'one';
      case 2: out += 'two'; break;
      case 3: continue;
      default: { out += 'other'; }
    }
    out += ';';
  }
  return out;
}
print(pick(1));

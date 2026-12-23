function risky(n) {
  try {
    if (n) throw new Error('boom' + n);
    return 'fine';
  } catch (e) {
    return e.message;
  } finally {
    print('finally');
  }
}
try { risky.missing(); } catch { print('caught'); }
print(risky(0), risky(1));

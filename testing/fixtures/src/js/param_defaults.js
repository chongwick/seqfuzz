function f(a, b = 2, c = a + b, d = [1, {k: 'v'}], ...more) { return a + b + c + d.length + more.length; }
print(f(1), f(1, 1, 1, [], 5, 6));

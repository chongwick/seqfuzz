var a = 7, b = 3;
print(a + b, a - b, a * b, a / b, a % b, a ** b, a & b, a | b, a ^ b, a << b, a >> b, a >>> b);
print(a == b, a != b, a === b, a !== b, a < b, a <= b, a > b, a >= b);
print(!a, ~a, -a, +a, a && b, a || b, a ?? b, void 0, typeof a, 'n' in {n: 1}, [] instanceof Array);
print(a++, ++a, a--, --a, 'v=' + a);
a += 1; a -= 2; a *= 3; a /= 2; a %= 5; a **= 2; a &= 7; a |= 1; a ^= 3; a <<= 2; a >>= 1; a >>>= 0;
a &&= 4; a ||= 5; a ??= 6;
a &&= Math.abs(-3);
print(a, a ? 'yes' : 'no');

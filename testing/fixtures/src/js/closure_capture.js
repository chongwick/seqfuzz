let count = 0;
const bump = (by = 1) => { count += by; return count; };
bump();
bump(4);
var fact = function self(n) { return n < 2 ? 1 : n * self(n - 1); };
print(count, fact(5));
var stubborn = function me() { me = 1; return typeof me; };
print(stubborn());

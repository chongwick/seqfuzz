const [a, , b = f(), ...c] = [1, 2, undefined, 4, 5];
const {x, y: {z}, w = 3, ...others} = {x: 1, y: {z: 2}, q: 9};
let p = 1, q = 2;
[p, q] = [q, p];
const o = {};
[o.first, o['second']] = [1, 2];
({['x']: p} = {x: 7});
function f({n = 1, m} = {}, [h] = [4]) { return n + h; }
for (const [key, value] of Object.entries({a: 1})) print(key, value);
try { throw {message: 'm'}; } catch ({message}) { print(message); }
print(a, b, c, x, z, w, others, p, q, o.first, f());
const field = 'x';
const {[field]: picked = 5} = {x: 1};
print(picked);
const {...copy} = {left: 1};
function* counted() { print('started'); yield 1; }
const [, ] = counted();
print(copy);

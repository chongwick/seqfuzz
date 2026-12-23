const m = new Map([[1, 'a']]);
print(m.get(1), Math.PI, JSON.stringify({a: 1}), Object.keys({z: 1}), parseInt('12', 10));
const d = new Date(0);
const C = Array;
print(new C(3).length, d.getTime(), String(5), Number('6'), [3, 1].map((v) => v * 2));
(function () { print(this === undefined, arguments.length); })(1, 2);
eval('1 + 1');

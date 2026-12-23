const table = {add: (a, b) => a + b, ['s' + 1]: function () { return this.add(1, 2); }};
const name = 'add';
print(table[name](1, 2), table['s1'](), ((x) => x)(3));
const args = [1, 2];
print(table.add(...args), Math['max'](1, 2));
function apply(fn, ...rest) { return fn(...rest); }
print(apply(table.add, 4, 5), apply(apply, table.add, 6, 7));

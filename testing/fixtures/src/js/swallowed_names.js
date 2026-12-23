var i = 'outer';
function first() { for (var i = 0; i < 2; i++) {} return i; }
function second() { i = 'changed'; return i; }
print(first(), i, second(), i);

let x = 1;
{
  let x = 2;
  x = x + 1;
  print(x);
}
for (let x = 5; x < 6; x++) print(x);
function f(x) { var y = x; { let y = 9; x = y; } return y + x; }
print(x, f(3));

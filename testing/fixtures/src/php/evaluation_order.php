<?php
function f(...$a) { return $a; }
$x = 1;
f($x, $x = 2, $x++);
$a[$x++] = $x;
$a = [f(1), $x ? f(2) : f(3), $y = 4];
if ($x > 5) echo 1;
elseif (($z = f($x)) && count($z)) echo 2;
elseif ($x == 2) echo 3;
else echo 4;

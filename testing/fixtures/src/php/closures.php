<?php
$x = 1;
$total = 0;
$add = function ($n) use ($x, &$total) {
    $x += $n;
    $total += $x;
    return $x;
};
var_dump($add(2), $x, $total);
$fact = function ($n) use (&$fact) { return $n <= 1 ? 1 : $n * $fact($n - 1); };
var_dump($fact(5));
$fn = fn($y) => $x + $y;
var_dump($fn(3), array_map(fn($v) => $v * 2, [1, 2]));

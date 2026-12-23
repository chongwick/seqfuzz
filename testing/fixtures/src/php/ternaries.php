<?php
function f($v) { return $v; }
$a = 5;
$plain = $a > 3 ? "big" : "small";
$lazy = $a > 3 ? f(1) : f(2);
$short = $a ?: f(3);
$both = $a && f(4);
$either = $a || f(5);
$chain = $a === null ? f(1) : ($a ? f(2) : f(3));
$null = $a ?? f(6);
$x = $a xor $plain;
$a or die("no");
var_dump($plain, $lazy, $short, $both, $either, $chain, $null, $x);

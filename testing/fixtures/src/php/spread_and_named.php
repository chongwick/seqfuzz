<?php
function sum($a, $b = 2, ...$rest) { return $a + $b + array_sum($rest); }
function area(int $w, int $h = 3, int $d = 4) { return $w * $h * $d; }
$args = [1, 2, 3];
var_dump(sum(...$args), sum(1, ...[2, 3]), area(d: 5, w: 1));
var_dump(str_pad(string: "x", length: 5));
var_dump([0, ...$args, 4], ['a' => 1, ...$args, 'b' => 2, 9], [3 => 'x', 'y', 'k' => 1, 'z']);

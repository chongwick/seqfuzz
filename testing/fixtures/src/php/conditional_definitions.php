<?php
if (!function_exists('maybe')) {
    function maybe($a = [1, 'k' => PHP_INT_MAX], $b = null) { return inner(); }
}
function outer() { function inner() { return 1; } return inner(); }
echo outer(), maybe();
class Late extends Early { const B = self::A . "b"; }
class Early { const A = "a"; }
echo Late::B;

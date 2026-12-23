<?php
$config = [1, 2];
function counter() {
    global $config, $later;
    static $n = 0, $seen = [];
    $n++;
    $seen[] = $n;
    return $n + count($config) + count($seen);
}
class K {
    function hit() { static $h = 10; $h += 1; $f = function () use ($h) { return $h; }; return $f(); }
}
$later = 3;
var_dump(counter(), counter(), (new K)->hit());

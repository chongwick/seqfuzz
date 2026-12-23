<?php
function gen($n) {
    for ($i = 0; $i < $n; $i++) {
        $got = yield $i => $i * 2;
        if ($got) { echo $got; }
    }
    yield;
    yield from [1, 2];
    return 3;
}
foreach (gen(3) as $k => $v) { echo $k, $v; }
$g = (function () { yield 1; })();
$g->send("x");

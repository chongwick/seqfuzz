<?php
const LIMIT = 10;
define('OTHER', 5);
var_dump((int) "12", (float) "1.5", (string) 7, (bool) 0, (array) 1, (object) ['a' => 1]);
var_dump(PHP_INT_MAX, PHP_INT_MIN, NAN, -INF, -0.0, -5, 1e1000, 0x7FFFFFFFFFFFFFFF);
var_dump(LIMIT, OTHER, PHP_EOL, M_PI, true, FALSE, null);
var_dump(~5, !true, +"3", -LIMIT, "\xff\x00", 'caf\u{e9}');

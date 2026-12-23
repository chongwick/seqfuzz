<?php
$a = 1;
$b = $c = $a + 2;
$b += 3;
$b .= "x";
$c **= 2;
$d = $undefined ?? "default";
$d ??= strlen("abc");
$list[] = 5;
$list['k']['j'] = 6;
$list[][1] = 7;
$list['k']['j']++;
--$a;
var_dump($a, $b, $c, $d, $list);

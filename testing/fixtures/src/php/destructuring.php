<?php
[$a, $b] = [1, 2];
[$a, $b] = [$b, $a];
list(, $c, list($d)) = [1, 2, [3]];
['x' => $x, 'y' => ['z' => $z]] = ['x' => 1, 'y' => ['z' => 2]];
$k = 'x';
[$k => $dyn] = ['x' => 9];
$o = new stdClass;
[$o->p, $arr['q']] = [5, 6];
var_dump($a, $b, $c, $d, $x, $z, $dyn, $o, $arr);

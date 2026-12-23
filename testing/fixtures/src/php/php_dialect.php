<?php
$name = 'dyn';
$$name = 5;
$arr = ['k' => 1];
$ref = &$arr;
$ref['k'] = 2;
var_dump($$name, @$arr['zz'], isset($arr['k'], $ref), isset($arr['a']['b']), empty($arr));
var_dump(__LINE__, __FILE__, $_SERVER['argc'], $GLOBALS['name']);
unset($arr['k'], $name);

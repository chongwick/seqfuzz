<?php
$rows = ['a' => [1, 2], 'b' => [3, 4]];
foreach ($rows as $key => $row) { echo $key, count($row); }
foreach ($rows as $key => &$ref) { $ref[] = 5; }
unset($ref);
foreach ($rows as [$first, $second]) { echo $first + $second; }
foreach ($rows as ['0' => $zero]) { echo $zero; }
$o = new stdClass;
$o->list = [1, 2];
foreach ($o->list as &$v) { $v *= 2; }
foreach ([7, 8] as $o->current) { echo $o->current; }
var_dump($rows, $o);

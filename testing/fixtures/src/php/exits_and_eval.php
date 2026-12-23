<?php
$code = "return 1 + 1;";
var_dump(eval($code));
echo `echo hi`;
$y = include "nothing.php";
extract(['q' => 1]);
var_dump(compact('code', 'y'));
usort($data, 'cmp');
function cmp($a, $b) { return $a <=> $b; }
if ($y) exit(3);
exit;
echo "unreachable";

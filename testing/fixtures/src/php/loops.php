<?php
$sum = 0;
for ($i = 0, $j = 10; $i < $j; $i++, $j--) {
    if ($i == 2) continue;
    $sum += $i * $j;
}
for (;;) { break; }
while ($sum > 0) { $sum = $sum - 7; }
do { $sum++; } while ($sum < 3);
$queue = [1, 2, 3];
while (($item = array_shift($queue)) !== null) { echo $item; }
while (true) { while (true) { break 2; } }
var_dump($sum, $i, $j);

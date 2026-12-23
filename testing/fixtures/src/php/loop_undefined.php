<?php
for ($i = 0; $i < 3; $i++) {
    if (isset($seen)) echo $seen;
    $seen = $i;
}
function late() {
    while (true) {
        if (!empty($done)) return $done;
        $done = 5;
    }
}
echo late();

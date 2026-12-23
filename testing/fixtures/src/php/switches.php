<?php
function pick($v) {
    switch ($v) {
        case 1:
        case 2:
            return "low";
        case "x": echo "x"; break;
        default: echo "default";
    }
    return "end";
}
for ($i = 0; $i < 4; $i++) {
    switch ($i) {
        case 1: continue 2;
        case 2: continue;
        case 3: break 2;
    }
    echo pick($i);
}

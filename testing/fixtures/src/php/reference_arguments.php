<?php
class Bag {
    public $items = [3, 1, 2];
    static $seen = [];
    function tidy() { sort($this->items); return array_pop($this->items); }
}
function grow(array &$list, $by) { $list[] = $by; }
$b = new Bag;
$b->tidy();
grow($b->items, 9);
array_push(Bag::$seen, 1, 2);
preg_match('/a(b)/', 'ab', $m);
grow($nested['deep'], 4);
var_dump($b, Bag::$seen, $m, $nested);

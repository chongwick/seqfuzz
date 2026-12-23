<?php
class A {
    public static $v = 1;
    public $items = [];
    public static function make(...$args) { return new static; }
    public function run($x) { return $x; }
}
$c = 'A';
$m = 'run';
$p = 'items';
$o = new $c;
$o->$p[] = 1;
$o->items[] = 2;
$o->items['x']['y'] = 3;
$o->{'odd name'} = 4;
$c::$v = 5;
A::$v .= "z";
var_dump($o->$m(1), $c::make(1), A::$m(2), $c::$v, [$o, 'run'](3), (new A)->run(4));
$f = strlen(...);
$g = $o->run(...);
var_dump($f("abc"), $g(5));

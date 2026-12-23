<?php
class N { public $next = null; public $v = 1; function get() { return $this->next; } }
$n = new N;
var_dump($n?->v, $n?->get()?->v, $n->next?->get()->next->v);

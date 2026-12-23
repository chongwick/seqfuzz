<?php
$o = new class(5) extends ArrayObject {
    public function __construct(public int $v) { parent::__construct([1]); }
    public function get() { return $this->v; }
};
echo $o->get(), count($o);

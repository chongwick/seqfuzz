<?php
interface Named { const X = 1; function name(); }
trait Hello {
    private $count = 0;
    public function hi() { $this->count++; return $this->name(); }
    abstract function name();
}
class Person implements Named { use Hello; function name() { return "p"; } }
enum Suit: string { case Hearts = 'h'; case Spades = 's'; }
$p = new Person;
echo $p->hi(), Suit::Hearts->value;
goto done;
echo "skipped";
done:
$list = [1, &$p];
echo "end";

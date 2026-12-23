<?php
abstract class Shape {
    const SIDES = 0;
    protected static $made = 0;
    public $label = "shape" . self::SIDES;
    private ?int $size;
    public function __construct($size, public string $color = "red") {
        $this->size = $size;
        self::$made++;
        static::$made += 1;
    }
    abstract public function area();
    public static function made() { return self::$made; }
    protected function size(): ?int { return $this->size; }
}
final class Square extends Shape {
    const SIDES = 4;
    public function __construct($size) {
        parent::__construct($size, color: "blue");
    }
    public function area() { return $this->size() ** 2; }
    public function __toString() { return static::class . " " . self::class; }
}
$s = new Square(3);
echo $s->area(), $s->label, $s->color, Square::SIDES, Shape::made(), "\n";
echo $s;
var_dump($s instanceof Shape, $s instanceof Countable, clone $s, Square::class);

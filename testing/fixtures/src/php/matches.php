<?php
$v = 3;
$r = match (true) {
    $v < 2 => "small",
    $v < 5, $v === 9 => strtoupper("mid"),
    default => throw new RuntimeException("big"),
};
try {
    echo match ($r) { "a" => 1, "b" => 2 };
} catch (\UnhandledMatchError $e) {
    echo get_class($e);
}

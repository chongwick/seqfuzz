<?php
declare(strict_types=1);
namespace App\Models;
use InvalidArgumentException as Bad;
use function strlen;
function helper(User $u) { return $u; }
class User { function __construct(private int $id = 0) {} function id() { return $this->id; } }
$u = new \App\Models\User(4);
try { echo helper($u)->id(), \strlen("abc"); throw new Bad("x"); } catch (Bad $e) { echo $e::class; }

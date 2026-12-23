print(early(2), typeof later);
var later = 5;
function early(x) { return inner(x) + (shared || 0); function inner(y) { return y * 2; } }
var shared = 10;
function twice() { return 1; }
function twice() { return 2; }
function swapped() { return 'a'; }
swapped = function () { return 'b'; };
{ function leaked() { return 3; } }
print(early(1), twice(), swapped(), leaked());
function setsGlobal() { implicit = 4; }
setsGlobal();
print(implicit);
if (implicit) function guarded() { return 6; }
print(guarded());

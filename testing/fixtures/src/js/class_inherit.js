class A { constructor(a) { this.a = a; } hi(x) { return 'A' + x; } }
class B extends A {
  items = [this.a, compute()];
  constructor(a) { super(a); this.b = 1; }
  hi(...xs) { return super.hi(...xs) + 'B'; }
}
class C extends B { late = compute(); }
class MyArray extends Array {}
function compute() { return 7; }
const D = class extends A {};
print(new C(1).hi(2), new B(2) instanceof A, new MyArray(3).length, new D(1).a);

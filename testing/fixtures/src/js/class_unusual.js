let made = 0;
class Vault {
  #code = 1;
  static #count = 0;
  static total = this.name.length;
  [`dyn${1}`] = made + 5;
  static { Vault.#count = 7; made = this.total; }
  constructor(code) { this.#code = code; }
  #next() { return this.#code + 1; }
  get #double() { return this.#code * 2; }
  static count() { return Vault.#count; }
  *[Symbol.iterator]() { yield this.#next(); yield this.#double; }
  get ['com' + 'puted']() { return this.dyn1; }
  static ['make' + 1](code) { return new Vault(code); }
  owns(other) { return #code in other; }
}
const v = Vault.make1(4);
print([...v], v.computed, Vault.count(), made, v.owns(v), v.owns({}));
function Old(name) { this.name = name; }
Old.prototype.hello = function () { return 'hello ' + this.name; };
class Young extends Old {
  age = this.name + '!';
  constructor(name) { const build = () => super(name); build(); }
  hello() { return super.hello() + this.age; }
}
class Mixed extends ((base) => class extends base { extra() { return 'extra'; } })(Young) {}
class Bare extends null { static only() { return 'only'; } }
print(new Young('a').hello(), new Mixed('b').extra(), new Mixed('c').hello(), Bare.only());
print(Object.getPrototypeOf(Bare.prototype));

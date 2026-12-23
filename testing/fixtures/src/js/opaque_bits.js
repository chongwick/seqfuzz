var obj = {x: 1};
with (obj) { x = 2; }
class Secret { #p = 1; read() { return this.#p; } }
print(new Secret().read(), String.raw`a\n${obj.x}`);
function F() { return new.target; }
new F();
print(obj.x);

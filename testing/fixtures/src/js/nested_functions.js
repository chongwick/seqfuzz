function make() {
  var items = [];
  for (let i = 0; i < 3; i++) items.push(function () { return i + offset; });
  var offset = 100;
  return { run: () => items.map((f) => f()), items };
}
print(make().run());

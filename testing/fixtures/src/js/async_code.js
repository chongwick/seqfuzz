const later = (v) => Promise.resolve(v);
async function run(n) {
  const got = await later(n);
  const more = [await later(1), await later(2)];
  return got + more.length;
}
run(3).then((v) => print(v));
(async () => { print(await run(1)); })();

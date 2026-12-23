const o = {a: {b: () => ({c: 1})}, n: null};
print(o?.a, o.n?.x, o.a?.b(), o.n?.[0], o.a.b?.().c, o.zz?.yy.xx, o.n?.x.y.z());
print(o['a'].b(), o[Symbol.iterator]?.());

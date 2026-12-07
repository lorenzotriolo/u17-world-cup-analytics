// Loads site/data/*.json (written by `u17 export-site`). Missing files raise NoData so a page can say so.
export class NoData extends Error {}

const cache = new Map();

export async function load(...names) {
  const out = {};
  await Promise.all(names.map(async (n) => {
    if (!cache.has(n)) {
      cache.set(n, fetch(`data/${n}.json`, { cache: "no-cache" }).then((r) => {
        if (!r.ok) throw new NoData(n);
        return r.json();
      }));
    }
    try {
      out[n] = await cache.get(n);
    } catch (e) {
      cache.delete(n);
      throw e instanceof NoData ? e : new NoData(n);
    }
  }));
  return out;
}

export async function optional(name, fallback = []) {
  try {
    return (await load(name))[name];
  } catch {
    return fallback;
  }
}

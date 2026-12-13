// Pure layout helpers for charts (no imports, so node can test them in tests/js).

/**
 * Vertical pixel positions for end-of-line labels, top to bottom (input sorted by position, top first):
 * push colliding labels down by `gap`, then, if the pile runs past `bottom`, lift it only as far as needed.
 */
export function stackLabels(pys, gap, bottom) {
  const out = [...pys];
  for (let i = 1; i < out.length; i++) out[i] = Math.max(out[i], out[i - 1] + gap);
  for (let i = out.length - 1; i >= 0; i--) out[i] = Math.min(out[i], i === out.length - 1 ? bottom : out[i + 1] - gap);
  return out;
}

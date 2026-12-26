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

/** Where to write a line's label: at its end, or at its peak when it ends at zero (many lines end there together). */
export function labelPoint(points) {
  const last = points[points.length - 1];
  const peak = points.reduce((a, b) => (b.y > a.y ? b : a), points[0]);
  return last.y > 0 || peak.y === 0 ? { ...last, end: true } : { ...peak, end: false };
}

const COUNTED = new Set(["shots", "box_shot_share", "crosses", "long_ball_share"]);

/** String key for "more / fewer / less <style feature>": English says fewer shots but less possession. */
export const moreLessKey = (feature, v) => (v > 0 ? "stili.more" : COUNTED.has(feature) ? "stili.fewer" : "stili.less");

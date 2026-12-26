// Chart kit on Observable Plot (global `Plot`, loaded as a classic script with d3).
// Rules: ≤ 3 hues per chart, one axis, thin marks, tooltips on hover, redraw on resize, numbers in the page language.
import { labelPoint, stackLabels } from "./layout.js";
import { locale } from "./i18n/index.js";
import { esc } from "./ui.js";

const P = () => window.Plot;

export function colors() {
  const cs = getComputedStyle(document.documentElement);
  const v = (n) => cs.getPropertyValue(n).trim();
  return { s1: v("--s1"), s2: v("--s2"), s3: v("--s3"), context: v("--context"), ink: v("--ink"), ink2: v("--ink-2"),
           ink3: v("--ink-3"), rule: v("--rule"), paper: v("--paper"), gold: v("--gold"), maroon: v("--maroon") };
}

const itNum = (d = 1) => (x) => new Intl.NumberFormat(locale(), { maximumFractionDigits: d }).format(x);

/** Render `build(width)` into `el` now and whenever its width changes. */
export function mount(el, build) {
  let last = 0;
  const draw = () => {
    const w = Math.round(el.clientWidth);
    if (!w || w === last) return;
    last = w;
    el.replaceChildren(build(w));
  };
  new ResizeObserver(draw).observe(el);
  document.addEventListener("themechange", () => { last = 0; draw(); });
  draw();
}

function base(width, height, extra = {}) {
  const c = colors();
  return {
    width, height, style: { background: "transparent", color: c.ink2, fontSize: "13px", overflow: "visible" },
    ...extra,
  };
}

const labelMargin = (labels, max = 230) => Math.min(max, 12 + 7.2 * Math.max(0, ...labels.map((l) => String(l).length)));

/** Ranked dots with an interval. rows: {label, value, lo, hi, emph, tip}; fmt formats the x ticks. */
export function intervalDots(rows, { xLabel = "", zero = true, ref = null, fmt = itNum(1) } = {}) {
  return (width) => {
    const c = colors();
    const labels = rows.map((r) => r.label);
    const ml = width < 520 ? Math.min(150, labelMargin(labels, 150)) : labelMargin(labels);
    const fill = (d) => (d.emph ? c.gold : c.s1);
    return P().plot(base(width, 26 * rows.length + 46, {
      marginLeft: ml, marginRight: 16,
      x: { label: xLabel || null, grid: true, tickFormat: fmt },
      y: { domain: labels, label: null, tickSize: 0, tickFormat: (d) => (width < 520 && d.length > 22 ? d.slice(0, 21) + "…" : d) },
      marks: [
        ref != null ? P().ruleX([ref], { stroke: c.ink3, strokeDasharray: "4 3" }) : zero ? P().ruleX([0], { stroke: c.ink3 }) : null,
        P().ruleY(rows, { y: "label", x1: "lo", x2: "hi", stroke: (d) => (d.emph ? c.gold : c.context), strokeWidth: 2.5 }),
        P().dot(rows, { y: "label", x: "value", r: 5, fill, stroke: c.paper, strokeWidth: 1.5 }),
        P().tip(rows, P().pointerY({ y: "label", x: "value", title: (d) => d.tip })),
      ],
    }));
  };
}

/** Pick labels right-to-left that do not overlap (fractions of the plotted range). */
export function pickLabels(points, k = 8, dx = 0.18, dy = 0.06) {
  const xs = points.map((p) => p.x), ys = points.map((p) => p.y);
  const xr = Math.max(...xs) - Math.min(...xs) || 1, yr = Math.max(...ys) - Math.min(...ys) || 1;
  const out = [];
  for (const p of [...points].sort((a, b) => b.x + b.y - (a.x + a.y))) {
    if (out.length >= k) break;
    if (out.every((q) => Math.abs(p.x - q.x) / xr >= dx || Math.abs(p.y - q.y) / yr >= dy)) out.push(p);
  }
  return out;
}

/** Context in gray, emphasised subset in one hue, threshold lines, a few direct labels. */
export function emphasisScatter(points, { xLabel, yLabel, vline, hline, emphColor = "gold", height = 440 } = {}) {
  return (width) => {
    const c = colors();
    const rest = points.filter((p) => !p.emph), emph = points.filter((p) => p.emph);
    const labels = width < 520 ? pickLabels(emph, 3, 0.3, 0.15) : pickLabels(emph, 9);
    return P().plot(base(width, width < 520 ? 360 : height, {
      marginLeft: 46, marginRight: 24, marginBottom: 44,
      x: { label: xLabel || null, grid: true, tickFormat: itNum(1), domain: [0, 1] },
      y: { label: yLabel, grid: true, tickFormat: (d) => `${Math.round(d * 100)}%`, domain: [0, 1] },
      marks: [
        vline != null ? P().ruleX([vline], { stroke: c.ink3, strokeDasharray: "4 3" }) : null,
        hline != null ? P().ruleY([hline], { stroke: c.ink3, strokeDasharray: "4 3" }) : null,
        P().dot(rest, { x: "x", y: "y", r: 3, fill: c.context, fillOpacity: 0.8 }),
        P().dot(emph, { x: "x", y: "y", r: 5.5, fill: c[emphColor] ?? emphColor, stroke: c.paper, strokeWidth: 1.5 }),
        P().text(labels.filter((d) => d.x <= 0.7), { x: "x", y: "y", text: "label", dx: 8, textAnchor: "start", fill: c.ink, fontSize: 12 }),
        P().text(labels.filter((d) => d.x > 0.7), { x: "x", y: "y", text: "label", dx: -8, textAnchor: "end", fill: c.ink, fontSize: 12, stroke: c.paper, strokeWidth: 3, paintOrder: "stroke" }),
        P().tip(points, P().pointer({ x: "x", y: "y", title: (d) => d.tip })),
      ],
    }));
  };
}

/** Horizontal stacked bars, two parts: rows {label, a, b, tip}. */
export function splitBars(rows, { aLabel, bLabel, xLabel = "" } = {}) {
  return (width) => {
    const c = colors();
    const long = rows.flatMap((r) => [{ label: r.label, part: aLabel, n: r.a, r }, { label: r.label, part: bLabel, n: r.b, r }]);
    const labels = rows.map((r) => r.label);
    return P().plot(base(width, 24 * rows.length + 40, {
      marginLeft: labelMargin(labels, 170), marginRight: 34,
      x: { label: xLabel || null, grid: true, tickFormat: itNum(0) },
      y: { domain: labels, label: null, tickSize: 0 },
      color: { domain: [aLabel, bLabel], range: [c.s1, c.s2] },
      marks: [
        P().barX(long, P().stackX({ y: "label", x: "n", fill: "part", inset: 1, order: [aLabel, bLabel] })),
        P().text(rows, { y: "label", x: (r) => r.a + r.b, text: (r) => String(r.a + r.b), dx: 6, textAnchor: "start", fill: c.ink, fontWeight: 600 }),
        P().tip(rows, P().pointerY({ y: "label", x: (r) => r.a + r.b, title: (r) => r.tip })),
      ],
    }));
  };
}

/** Diverging bars around 0: rows {label, z, tip}. */
export function divergingBars(rows, { xLabel = "" } = {}) {
  return (width) => {
    const c = colors();
    const labels = rows.map((r) => r.label);
    const m = Math.max(1.5, ...rows.map((r) => Math.abs(r.z)));
    return P().plot(base(width, 30 * rows.length + 40, {
      marginLeft: labelMargin(labels, 210), marginRight: 20,
      x: { label: xLabel || null, domain: [-m, m], grid: true, tickFormat: itNum(1) },
      y: { domain: labels, label: null, tickSize: 0 },
      marks: [
        P().barX(rows, { y: "label", x: "z", fill: (d) => (d.z >= 0 ? c.s1 : c.s2), insetTop: 5, insetBottom: 5 }),
        P().ruleX([0], { stroke: c.ink }),
        P().tip(rows, P().pointerY({ y: "label", x: "z", title: (d) => d.tip })),
      ],
    }));
  };
}

/** Cleveland dots: rows {label, group, value}; groups ≤ 3; reference line at `ref`. */
export function dotCompare(rows, groups, { ref = 100, xLabel = "" } = {}) {
  return (width) => {
    const c = colors();
    const labels = [...new Set(rows.map((r) => r.label))];
    const range = [c.s1, c.s2, c.s3].slice(0, groups.length);
    const span = labels.map((l) => {
      const v = rows.filter((r) => r.label === l).map((r) => r.value);
      return { label: l, lo: Math.min(...v), hi: Math.max(...v) };
    });
    return P().plot(base(width, 34 * labels.length + 50, {
      marginLeft: labelMargin(labels, 210), marginRight: 20,
      x: { label: xLabel || null, grid: true, tickFormat: itNum(0) },
      y: { domain: labels, label: null, tickSize: 0 },
      color: { domain: groups, range, legend: false },
      marks: [
        P().ruleX([ref], { stroke: c.ink3, strokeDasharray: "4 3" }),
        P().ruleY(span, { y: "label", x1: "lo", x2: "hi", stroke: c.rule, strokeWidth: 2 }),
        P().dot(rows, { y: "label", x: "value", fill: "group", r: 6, stroke: c.paper, strokeWidth: 1.5 }),
        P().tip(rows, P().pointer({ y: "label", x: "value", title: (d) => `${d.group}: ${itNum(0)(d.value)}` })),
      ],
    }));
  };
}

/** One small-multiple panel: all teams gray, the family in s1, shared domain. */
export function stylePanel(points, mine, domain, { labelsK = 5 } = {}) {
  return (width) => {
    const c = colors();
    const sel = points.filter((p) => mine(p)), rest = points.filter((p) => !mine(p));
    return P().plot(base(width, Math.max(220, Math.min(300, width * 0.8)), {
      margin: 10, x: { domain: domain.x, axis: null }, y: { domain: domain.y, axis: null },
      marks: [
        P().ruleX([0], { stroke: c.rule }), P().ruleY([0], { stroke: c.rule }),
        P().dot(rest, { x: "x", y: "y", r: 3, fill: c.context }),
        P().dot(sel, { x: "x", y: "y", r: 5, fill: c.s1, stroke: c.paper, strokeWidth: 1.5 }),
        P().text(pickLabels(sel, labelsK, 0.3, 0.09), { x: "x", y: "y", text: "label", dy: -10, fill: c.ink, fontSize: 11 }),
        P().tip(sel, P().pointer({ x: "x", y: "y", title: "label" })),
      ],
    }));
  };
}

/** Simple ranked horizontal bars: rows {label, value, tip, hl}. */
export function rankedBars(rows, { xLabel = "", fmt = itNum(1) } = {}) {
  return (width) => {
    const c = colors();
    const labels = rows.map((r) => r.label);
    return P().plot(base(width, 26 * rows.length + 40, {
      marginLeft: labelMargin(labels, 170), marginRight: 40,
      x: { label: xLabel || null, grid: true, tickFormat: fmt },
      y: { domain: labels, label: null, tickSize: 0 },
      marks: [
        P().barX(rows, { y: "label", x: "value", fill: (d) => (d.hl ? c.maroon : c.s1), insetTop: 3, insetBottom: 3 }),
        P().text(rows, { y: "label", x: "value", text: (d) => fmt(d.value), dx: 5, textAnchor: "start", fill: c.ink }),
        P().tip(rows, P().pointerY({ y: "label", x: "value", title: (d) => d.tip ?? `${d.label}: ${fmt(d.value)}` })),
      ],
    }));
  };
}

/** Split a label into at most two lines near its middle. */
function twoLines(s, max = 14) {
  if (s.length <= max) return [s];
  const words = s.split(" ");
  let best = [s], gap = Infinity;
  for (let i = 1; i < words.length; i++) {
    const a = words.slice(0, i).join(" "), b = words.slice(i).join(" ");
    const g = Math.abs(a.length - b.length);
    if (g < gap) { gap = g; best = [a, b]; }
  }
  return best;
}

/**
 * Pizza plot: one slice per metric, slice length = percentile (0–100, linear), median ring at 50.
 * slices: [{key, label, group: 0|1|2, pct, value, tip}]; compare: same keys, drawn as an outline.
 * groups: legend names for groups 0..2; median: label of the 50 ring; aria: accessible summary.
 */
export function pizza(slices, { compare = null, groups = [], median = "50", aria = "", maxSize = 520 } = {}) {
  return (width) => {
    const d3 = window.d3;
    const c = colors();
    const hue = [c.s1, c.s2, c.s3];
    const size = Math.min(width, maxSize);
    const padH = size < 420 ? 60 : 88, padV = size < 420 ? 40 : 46;
    const R = size / 2 - padH;
    const H = 2 * (R + padV);
    const n = slices.length;
    const step = (2 * Math.PI) / n;
    const cmp = new Map((compare || []).map((s) => [s.key, s]));
    const wrap = document.createElement("div");
    wrap.className = "pizza";
    const used = [...new Set(slices.map((s) => s.group))].sort();
    wrap.insertAdjacentHTML("beforeend", `<div class="legend">${used.length > 1 ? used.map((g) =>
      `<span><i style="background:${hue[g]}"></i>${esc(groups[g] ?? "")}</span>`).join("") : ""}<span><i class="ring"></i>${esc(median)}</span>${
      compare ? `<span><i class="outline"></i>${esc(compare.name ?? "")}</span>` : ""}</div>`);
    const svg = d3.create("svg").attr("viewBox", [-size / 2, -H / 2, size, H]).attr("width", size).attr("height", H)
      .attr("role", "group").attr("aria-label", aria);
    const arc = (r0, r1, i) => d3.arc()({ innerRadius: r0, outerRadius: Math.max(r1, r0 + 0.5), startAngle: i * step, endAngle: (i + 1) * step });
    // track: the full slice, faint, so the length reads against 100
    svg.append("g").selectAll("path").data(slices).join("path")
      .attr("d", (_, i) => arc(0, R, i)).attr("fill", c.rule).attr("fill-opacity", 0.35).attr("stroke", c.paper).attr("stroke-width", 2);
    svg.append("g").selectAll("path").data(slices).join("path")
      .attr("d", (s, i) => arc(0, (R * s.pct) / 100, i)).attr("fill", (s) => hue[s.group] ?? c.s1)
      .attr("stroke", c.paper).attr("stroke-width", 2);
    for (const q of [25, 75]) {
      svg.append("circle").attr("r", (R * q) / 100).attr("fill", "none").attr("stroke", c.paper).attr("stroke-width", 1).attr("stroke-opacity", 0.7);
    }
    svg.append("circle").attr("r", R / 2).attr("fill", "none").attr("stroke", c.ink3).attr("stroke-width", 1.25).attr("stroke-dasharray", "4 3");
    if (compare) {
      svg.append("g").selectAll("path").data(slices.filter((s) => cmp.has(s.key))).join("path")
        .attr("d", (s) => { const i = slices.indexOf(s); const r = (R * cmp.get(s.key).pct) / 100;
          return d3.arc()({ innerRadius: r, outerRadius: r, startAngle: i * step + 0.04, endAngle: (i + 1) * step - 0.04 }); })
        .attr("fill", "none").attr("stroke", c.ink).attr("stroke-width", 2.5).attr("stroke-linecap", "round");
    }
    const mid = (i) => (i + 0.5) * step;
    const pos = (i, r) => [Math.sin(mid(i)) * r, -Math.cos(mid(i)) * r];
    // values: just beyond the slice end, or inside it when the slice is long
    svg.append("g").selectAll("text").data(slices).join("text")
      .attr("transform", (s, i) => { const r = (R * s.pct) / 100; const [x, y] = pos(i, r > R - 18 ? r - 11 : r + 11); return `translate(${x},${y})`; })
      .attr("text-anchor", "middle").attr("dominant-baseline", "middle").attr("font-size", size < 420 ? 11 : 12).attr("font-weight", 600)
      .attr("fill", c.ink).attr("paint-order", "stroke").attr("stroke", c.paper).attr("stroke-width", 3).text((s) => s.value);
    // labels outside the circle
    const lab = svg.append("g").selectAll("text").data(slices).join("text")
      .attr("font-size", size < 420 ? 11 : 12.5).attr("fill", c.ink2)
      .attr("text-anchor", (_, i) => { const x = Math.sin(mid(i)); return x > 0.2 ? "start" : x < -0.2 ? "end" : "middle"; })
      .attr("transform", (_, i) => { const [x, y] = pos(i, R + 10); return `translate(${x},${y})`; });
    lab.each(function (s, i) {
      const lines = twoLines(s.label, size < 420 ? 12 : 16);
      const y0 = Math.cos(mid(i)) > 0.3 ? -(lines.length - 1) * 1.1 : Math.cos(mid(i)) < -0.3 ? 0.8 : -(lines.length - 1) * 0.55 + 0.35;
      lines.forEach((l, k) => d3.select(this).append("tspan").attr("x", 0).attr("dy", k === 0 ? `${y0}em` : "1.1em").text(l));
    });
    // hover/focus targets: the whole slice, bigger than the mark
    const tip = document.createElement("div");
    tip.className = "tip";
    tip.setAttribute("role", "status");
    const show = (s, i) => {
      tip.innerHTML = s.tip;
      const [x, y] = pos(i, R * 0.6);
      tip.style.left = `${(wrap.clientWidth - size) / 2 + size / 2 + x}px`;
      tip.style.top = `${(wrap.querySelector(".legend")?.offsetHeight ?? 0) + H / 2 + y}px`;
      tip.style.opacity = 1;
    };
    const hide = () => { tip.style.opacity = 0; };
    svg.append("g").selectAll("path").data(slices).join("path")
      .attr("d", (_, i) => arc(0, R + 6, i)).attr("fill", "transparent").attr("tabindex", 0)
      .attr("aria-label", (s) => s.tip.replace(/<[^>]+>/g, ""))
      .attr("class", "hit")
      .on("pointerenter focus", (e, s) => show(s, slices.indexOf(s))).on("pointerleave blur", hide);
    wrap.append(svg.node(), tip);
    return wrap;
  };
}

/**
 * Title race: p_win (0–1) over checkpoints. series: [{id, label, tier: 0|1|2 (top 3) | "hl" (next) | "ctx", points: [{x, y}]}]
 * xLabels: checkpoint labels in order. Top three in s1/s2/s3, highlighted in ink-3, the rest as grey context.
 */
export function raceLines(series, xLabels, { fmt = (v) => `${Math.round(100 * v)}%` } = {}) {
  return (width) => {
    const c = colors();
    const stroke = (s) => (s.tier === "ctx" ? c.context : s.tier === "hl" ? c.ink3 : [c.s1, c.s2, c.s3][s.tier]);
    const rows = series.flatMap((s) => s.points.map((p) => ({ ...p, label: s.label })));
    const narrow = width < 560, tight = narrow || width / xLabels.length < 90;  // tight: tick labels would touch
    const H = narrow ? 340 : 380, mt = 20, mb = tight ? 78 : 40, ymax = Math.max(0.05, ...rows.map((r) => r.y)) * 1.05;
    // direct labels at the line ends, pushed apart so they never overlap (computed in pixels, drawn in data units);
    // teams already out all end at zero: those that got to 10% are named at their peak (on a phone only the top three), the others by the tooltip
    const h = H - mt - mb, gap = narrow ? 13 : 15;
    const toPx = (v) => mt + h * (1 - v / ymax), toV = (px) => ymax * (1 - (px - mt) / h);
    const named = series.filter((s) => s.tier !== "ctx" && s.points.length)
      .map((s) => ({ ...labelPoint(s.points), s, label: s.label }));
    const peaks = named.filter((e) => !e.end && e.y >= 0.1 && (!narrow || e.s.tier !== "hl"));
    const ends = named.filter((e) => e.end)
      .sort((a, b) => b.y - a.y).map((e) => ({ ...e, py: toPx(e.y) }));
    stackLabels(ends.map((e) => e.py), gap, mt + h).forEach((py, i) => { ends[i].py = py; });
    const order = [...series].sort((a, b) => (b.tier === "ctx") - (a.tier === "ctx"));  // context first, underneath
    return P().plot(base(width, H, {
      marginTop: mt, marginLeft: narrow ? 64 : 44, marginRight: narrow ? 96 : 128, marginBottom: mb,
      x: { domain: xLabels, label: null, tickRotate: tight ? -45 : 0, padding: 0.1 },
      y: { label: null, grid: true, tickFormat: fmt, domain: [0, ymax] },
      marks: [
        ...order.map((s) => P().line(s.points, { x: "x", y: "y", stroke: stroke(s), strokeWidth: s.tier === "ctx" ? 1.2 : 2.2,
          curve: "monotone-x" })),
        P().dot(ends, { x: "x", y: "y", r: 4, fill: (d) => stroke(d.s), stroke: c.paper, strokeWidth: 1.5 }),
        P().text(ends, { x: "x", y: (d) => toV(d.py), text: (d) => `${d.label} ${fmt(d.y)}`, textAnchor: "start", dx: 9,
          fill: c.ink, fontSize: narrow ? 11 : 12 }),
        P().dot(peaks, { x: "x", y: "y", r: 4, fill: (d) => stroke(d.s), stroke: c.paper, strokeWidth: 1.5 }),
        P().text(peaks, { x: "x", y: "y", text: (d) => `${d.label} ${fmt(d.y)}`, textAnchor: "end", dx: -7, dy: -8,
          fill: c.ink, stroke: c.paper, strokeWidth: 4, fontSize: narrow ? 11 : 12 }),
        P().tip(rows, P().pointer({ x: "x", y: "y", title: (d) => `${d.label}
${d.x}: ${fmt(d.y)}` })),
      ],
    }));
  };
}

/**
 * Expected vs reached stage. rows: {label, expected, reached, alive, kind: "up"|"down", tip}; ticks: stage names 0..6.
 * Expected = hollow ring, reached = filled dot (s1 surprises, s2 disappointments); alive teams get an open dashed end.
 */
export function dumbbell(rows, ticks) {
  return (width) => {
    const c = colors();
    const labels = rows.map((r) => r.label);
    const col = (d) => (d.kind === "up" ? c.s1 : c.s2);
    const tilt = width < 640;
    return P().plot(base(width, 28 * rows.length + (tilt ? 84 : 50), {
      marginLeft: Math.min(labelMargin(labels, 150), width < 520 ? 110 : 150), marginRight: 18, marginBottom: tilt ? 70 : 30,
      x: { domain: [0, 6], ticks: [0, 1, 2, 3, 4, 5, 6], tickFormat: (v) => ticks[v], tickRotate: tilt ? -40 : 0, label: null, grid: true },
      y: { domain: labels, label: null, tickSize: 0 },
      marks: [
        P().ruleY(rows, { y: "label", x1: "expected", x2: "reached", stroke: col, strokeWidth: 2.5 }),
        P().ruleY(rows.filter((r) => r.alive), { y: "label", x1: "reached", x2: (d) => Math.min(6, d.reached + 0.6), stroke: col,
          strokeWidth: 2, strokeDasharray: "3 3" }),
        P().dot(rows, { y: "label", x: "expected", r: 5, fill: c.paper, stroke: c.ink3, strokeWidth: 2 }),
        P().dot(rows, { y: "label", x: "reached", r: 5.5, fill: col, stroke: c.paper, strokeWidth: 1.5 }),
        P().tip(rows, P().pointerY({ y: "label", x: "reached", title: (d) => d.tip })),
      ],
    }));
  };
}

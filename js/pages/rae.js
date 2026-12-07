// Relative age section (Talents page). Age is counted from the start of the age band (1 January of
// `eligible_from_year`), never inside the calendar year: March 2010 is a year younger than March 2009.
// Numbers from data/rae.json (src/u17/models/rae.py).
import { t } from "../i18n/index.js";
import { block, dataTable, esc, num, pct, signed, stats, table, teamLabel } from "../ui.js";
import { ROLE_ORDER, familyNames } from "../model.js";
import { intervalDots, mount } from "../charts.js";

const Q = [1, 2, 3, 4];
const qName = (q) => t(`rae.q${q}`);
const band = (lo, hi, f) => (lo == null ? "" : ` <span class="note">(${f(lo)} – ${f(hi)})</span>`);
const pValue = (p) => (p < 0.001 ? t("rae.p_tiny") : `${num(100 * p, 1)}%`);
const sc = (x) => signed(x, 2);
const mo = (x) => num(x, 1);

/** HTML for the section; call `draw(root)` after inserting it to mount the charts. */
export function raeSection(r, { people, teams, teamStyle = [], styleMap = [] }) {
  const o = r.overall, y0 = r.eligible_from_year;
  const byId = new Map(people.map((p) => [p.player_id, p]));
  const code = (p) => teams.get(p.team_id)?.code;
  const aqName = (aq) => `${qName(((aq - 1) % 4) + 1)} ${y0 + Math.floor((aq - 1) / 4)}`;
  const bandName = (b) => (b >= 4 ? String(y0 + 2) : `${t(b % 2 ? "rae.h2_short" : "rae.h1_short")} ${y0 + Math.floor(b / 2)}`);
  const firstYear = r.by_year.find((x) => x.year === y0);
  const born0 = o.counts.slice(0, 4).reduce((a, b) => a + b, 0) / o.n;

  // 1. how the squads spread over the age band
  const head = block(t("rae.h2"), t("rae.lede", { n: num(o.n), y: y0 }),
    stats([[pct(born0), t("rae.stat_first_year", { y: y0 }), "concept.rae"], [pct(o.share[0]), t("rae.stat_oldest", { y: y0 })],
      ...(firstYear ? [[firstYear.q1_q4_ratio == null ? "–" : num(firstYear.q1_q4_ratio, 1), t("rae.stat_ratio", { y: y0 })],
        [pValue(firstYear.p_value), t("rae.stat_p", { y: y0 }), "concept.p_value"]] : [])]) +
    `<p class="lede">${esc(t("rae.dist_note", { y: y0 }))}</p><div class="chart" id="c-rae-q"></div>`, "concept.rae");

  // 2. the quarter test inside each birth year, where 25% per quarter is the fair baseline
  const yearCols = [{ label: t("rae.year"), align: "l" }, { label: t("rae.players") }, ...Q.map((q) => ({ label: qName(q) })),
    { label: t("rae.ratio_col") }, { label: t("rae.p_col"), g: "concept.p_value" }];
  const yearRows = r.by_year.map((x) => [String(x.year), num(x.n), ...Q.map((q, i) => `${pct(x.share[i])} <span class="note">(${x.counts[i]})</span>`),
    x.q1_q4_ratio == null ? "–" : num(x.q1_q4_ratio, 1), pValue(x.p_value)]);
  const years = r.by_year.length ? block(t("rae.within"), t("rae.within_note"), table(yearCols, yearRows)) : "";

  // 3. confederations and teams: mean relative age in months after 1 January
  const teamCols = [{ label: t("common.team"), align: "l" }, { label: t("rae.players") },
    ...[0, 1, 2].map((k) => ({ label: k === 2 ? t("rae.year_plus", { y: y0 + 2 }) : String(y0 + k) })), { label: t("rae.months_col") }];
  const teamRows = [...r.by_team].sort((a, b) => a.months - b.months).map((g) =>
    [teamLabel(g.group), num(g.n), ...g.years.map((c) => num(c)), `${mo(g.months)}${band(g.months_lo, g.months_hi, mo)}`]);
  const conf = block(t("rae.by_conf"), t("rae.by_conf_note", { y: y0 }), `<div class="chart" id="c-rae-conf"></div>` + dataTable(teamCols, teamRows));

  // 4. does relative age show in the score?
  const perf = r.performance, slope = perf.slope_per_year, gap = perf.younger_minus_2009;
  const verdict = slope.lo == null ? "" : slope.hi < 0 ? t("rae.perf_lower") : slope.lo > 0 ? t("rae.perf_higher") : t("rae.perf_none");
  const bands = perf.by_band.map((x) => x.band);
  const roleCols = [{ label: t("common.role"), align: "l" }, ...bands.map((b) => ({ label: bandName(b) }))];
  const roleRows = ROLE_ORDER.filter((role) => perf.by_role.some((x) => x.role === role)).map((role) => [esc(t(`role.${role}`)),
    ...bands.map((b) => { const x = perf.by_role.find((z) => z.role === role && z.band === b); return x ? `${sc(x.mean)} <span class="note">(${x.n})</span>` : "–"; })]);
  const perfBlock = block(t("rae.perf"),
    t("rae.perf_note", { m: r.min_minutes, s: sc(slope.value), lo: sc(slope.lo), hi: sc(slope.hi), y: y0, d: sc(gap.diff) }),
    `<div class="chart" id="c-rae-perf"></div><p class="note">${esc(verdict)}</p>` +
    `<details class="data"><summary>${esc(t("rae.by_role"))}</summary>${table(roleCols, roleRows)}</details>`, "index.score");

  // 5. a year younger and already at the top
  const share = pct(r.top_share);
  const young = r.young_stars.map((x) => ({ ...x, p: byId.get(x.player_id) })).filter((x) => x.p);
  const link = (p) => `<a href="giocatori.html?p=${encodeURIComponent(p.player_id)}">${esc(p.name)}</a>${p.gem ? ` <span class="gemtag">${esc(t("common.gem"))}</span>` : ""}`;
  const youngCols = [{ label: t("talenti.rank") }, { label: t("common.player"), align: "l" }, { label: t("common.team"), align: "l" },
    { label: t("common.role"), align: "l" }, { label: t("rae.born") }, { label: t("common.minutes") }, { label: t("common.score"), g: "index.score" },
    { label: t("rae.pct_rank"), g: "index.percentile" }];
  const youngRows = young.map((x) => [x.rank, link(x.p), teamLabel(code(x.p)), esc(t(`role.${x.role}`)), esc(aqName(x.aq)), num(x.minutes),
    `${sc(x.score)}${band(x.lo, x.hi, sc)}`, `${Math.floor(100 * x.pct_rank)}%`]);  // floor: "better than 100%" is never true
  const youngBlock = block(t("rae.young"),
    young.length ? t("rae.young_note", { s: share, n: num(perf.n), m: r.min_minutes, y: y0 + 1 }) : t("rae.young_none", { s: share, y: y0 + 1 }),
    young.length ? table(youngCols, youngRows) : "", "index.young_stars");

  // 6. style families
  let famBlock = "";
  if (r.families.length && teamStyle.length) {
    const { names } = familyNames(teamStyle, styleMap);
    const famCols = [{ label: t("rae.family"), align: "l", g: "concept.family" }, { label: t("rae.teams") }, { label: t("rae.players") },
      { label: t("rae.height") }, { label: t("rae.share_first_year", { y: y0 }) }, { label: t("rae.months_col") }];
    const famRows = r.families.map((f) => [esc(names.get(f.cluster) ?? `#${f.cluster + 1}`), num(f.teams), num(f.players),
      `${num(f.avg_height, 1)}${band(f.height_lo, f.height_hi, (x) => num(x, 1))}`,
      `${pct(f.share_2009)}${band(f.share_2009_lo, f.share_2009_hi, pct)}`, `${mo(f.months)}${band(f.months_lo, f.months_hi, mo)}`]);
    famBlock = block(t("rae.styles"), t("rae.styles_note", { y: y0 }), table(famCols, famRows));
  }

  const html = head + years + conf + perfBlock + youngBlock + famBlock;
  const draw = (root) => {
    const pc = (x) => `${num(x, 0)}%`;
    mount(root.querySelector("#c-rae-q"), intervalDots(o.counts.map((c, i) => ({
      label: aqName(i + 1), value: 100 * o.share[i], lo: 100 * o.lo[i], hi: 100 * o.hi[i], emph: i % 4 === 0,
      tip: `${aqName(i + 1)}: ${num(c)} (${pct(o.share[i])})` })), { xLabel: t("rae.share_x"), fmt: pc }));
    mount(root.querySelector("#c-rae-conf"), intervalDots(r.by_confederation.map((g) => ({
      label: `${g.group} (${g.n})`, value: g.months, lo: g.months_lo ?? g.months, hi: g.months_hi ?? g.months,
      tip: `${g.group}: ${mo(g.months)} (${mo(g.months_lo)} – ${mo(g.months_hi)})\n${g.years.map((c, k) => `${y0 + k}${k === 2 ? "+" : ""}: ${c}`).join(", ")}` })),
    { xLabel: t("rae.months_x", { y: y0 }), fmt: mo }));
    mount(root.querySelector("#c-rae-perf"), intervalDots(perf.by_band.filter((x) => x.n).map((x) => ({
      label: `${bandName(x.band)} (${x.n})`, value: x.mean, lo: x.lo ?? x.mean, hi: x.hi ?? x.mean,
      tip: `${bandName(x.band)}: ${sc(x.mean)} (${sc(x.lo)} / ${sc(x.hi)}), ${x.n} ${t("rae.players").toLowerCase()}` })),
    { xLabel: t("common.score"), fmt: (x) => num(x, 2) }));
  };
  return { html, draw };
}

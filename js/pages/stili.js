import { page } from "../shell.js";
import { load } from "../data.js";
import { lang, t } from "../i18n/index.js";
import { block, esc, gTitle, num, pageHead } from "../ui.js";
import { moreLessKey } from "../layout.js";
import { familyNames, teamIndex } from "../model.js";
import { divergingBars, dotCompare, mount, stylePanel } from "../charts.js";

/** Pearson correlation of two equal-length arrays. */
function corr(a, b) {
  const n = a.length, ma = a.reduce((s, x) => s + x, 0) / n, mb = b.reduce((s, x) => s + x, 0) / n;
  let num_ = 0, da = 0, db = 0;
  for (let i = 0; i < n; i++) { num_ += (a[i] - ma) * (b[i] - mb); da += (a[i] - ma) ** 2; db += (b[i] - mb) ** 2; }
  return da && db ? num_ / Math.sqrt(da * db) : 0;
}

page("stili", async (root) => {
  const d = await load("teams", "squads", "team_style", "team_style_map", "style_trends");
  const teams = teamIndex(d.teams, d.squads);
  const features = [...new Set(d.team_style.map((r) => r.feature))];
  const short = (f) => t(`feature_short.${f}`);
  const long = (f) => gTitle(`feature.${f}`, short(f));

  // ---- plain-language axes: which features move with each map direction
  const z = new Map(d.team_style.map((r) => [`${r.team_id}|${r.feature}`, r.z]));
  const ids = d.team_style_map.map((r) => r.team_id);
  const axis = (pc) => {
    const scores = d.team_style_map.map((r) => r[pc]);
    const top = features.map((f) => [f, corr(scores, ids.map((id) => z.get(`${id}|${f}`) ?? 0))])
      .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, 2);
    return top.map(([f, c]) => t(moreLessKey(f, c), { f: short(f) })).join(` ${t("stili.and")} `);
  };

  // ---- family panels
  const { names, profiles } = familyNames(d.team_style, d.team_style_map);
  const pts = d.team_style_map.map((r) => ({ x: r.pc1, y: r.pc2, label: teams.get(r.team_id)?.nm ?? "", c: r.cluster }));
  const pad = 0.4;
  const dom = { x: [Math.min(...pts.map((p) => p.x)) - pad, Math.max(...pts.map((p) => p.x)) + pad],
                y: [Math.min(...pts.map((p) => p.y)) - pad, Math.max(...pts.map((p) => p.y)) + pad] };
  const clusters = [...profiles.keys()].sort((a, b) => a - b);
  const members = (c) => pts.filter((p) => p.c === c).map((p) => p.label).sort((a, b) => a.localeCompare(b, lang()));
  const panels = clusters.map((c) => `<figure class="chart"><h3>${esc(names.get(c))}</h3><div id="p-${c}"></div>
    <figcaption class="cap">${esc(members(c).join(", "))}</figcaption></figure>`).join("");
  const famBars = clusters.map((c) => `<div><h3>${esc(names.get(c))}</h3><div class="chart" id="f-${c}"></div></div>`).join("");

  // ---- trends: index 100 = tournament mean
  const overall = Object.fromEntries(features.map((f) => {
    const v = d.team_style.filter((r) => r.feature === f).map((r) => r.value);
    return [f, v.reduce((s, x) => s + x, 0) / v.length];
  }));
  const trend = (dim, groupLabel) => {
    const rows = d.style_trends.filter((r) => r.dimension === dim && overall[r.feature])
      .map((r) => ({ label: long(r.feature), group: groupLabel(r.group_value), value: (100 * r.mean) / overall[r.feature] }));
    return { rows, groups: [...new Set(rows.map((r) => r.group))] };
  };
  const tStage = trend("stage", (g) => t(`stili.${g}`));
  const tAdv = trend("advanced", (g) => t(`stili.${g}`));
  const confs = [...new Set(d.style_trends.filter((r) => r.dimension === "confederation").map((r) => r.group_value))];
  const legend = (groups) => `<div class="legend">${groups.map((g, i) => `<span><i style="background:var(--s${i + 1})"></i>${esc(g)}</span>`).join("")}</div>`;

  // confederations: > 3 groups, so one small table instead of a crowded chart
  const confRows = features.map((f) => `<tr><td class="l">${esc(long(f))}</td>${confs.map((c) => {
    const r = d.style_trends.find((x) => x.dimension === "confederation" && x.group_value === c && x.feature === f);
    return `<td>${r && overall[f] ? num((100 * r.mean) / overall[f]) : "–"}</td>`;
  }).join("")}</tr>`).join("");

  root.insertAdjacentHTML("beforeend", pageHead(t("stili.h1"), t("stili.dek")) +
    block(t("stili.axes"), "", `<p class="lede">${esc(t("stili.axis_x", { d: axis("pc1") }))}<br>${esc(t("stili.axis_y", { d: axis("pc2") }))}</p>`, "concept.map") +
    block(t("stili.map"), t("stili.map_note"), `<div class="panels">${panels}</div>`, "concept.family") +
    block(t("stili.families"), t("stili.families_note"), `<div class="grid">${famBars}</div>`) +
    block(t("stili.trends"), t("stili.trends_note"), `
      <h3>${esc(t("stili.stage"))}</h3>${legend(tStage.groups)}<div class="chart" id="t-stage"></div>
      <h3>${esc(t(tAdv.rows.some((r) => r.group === t("stili.semifinalists")) ? "stili.advanced_over" : "stili.advanced"))}</h3>${legend(tAdv.groups)}<div class="chart" id="t-adv"></div>
      <h3>${esc(t("stili.confed"))}</h3><div class="tbl"><table class="t wide"><thead><tr><th class="l">${esc(t("stili.feature"))}</th>
        ${confs.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${confRows}</tbody></table></div>`, "concept.index100"));

  for (const c of clusters) {
    mount(root.querySelector(`#p-${c}`), stylePanel(pts, (p) => p.c === c, dom, { labelsK: 4 }));
    const prof = profiles.get(c);
    mount(root.querySelector(`#f-${c}`), divergingBars(features.map((f) => ({ label: long(f), z: prof[f] ?? 0,
      tip: `${long(f)}: ${(prof[f] ?? 0) >= 0 ? t("stili.up") : t("stili.down")}` })).sort((a, b) => b.z - a.z)));
  }
  mount(root.querySelector("#t-stage"), dotCompare(tStage.rows, tStage.groups));
  mount(root.querySelector("#t-adv"), dotCompare(tAdv.rows, tAdv.groups));
});

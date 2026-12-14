// Pieces used by several pages.
import { t } from "../i18n/index.js";
import { dataTable, esc, flag, gTitle, num, pct, signed } from "../ui.js";
import { pizza } from "../charts.js";
import { FORMATIONS, bestEleven, formationLines } from "../outcome.js";

/** by: "score" (estimated level) or "rating" (tournament rating) for the big number. */
export function playerCard(p, teams, { by = "score" } = {}) {
  const tm = teams.get(p.team_id) || {};
  const club = p.club ? `${flag(p.club_country)} ${esc(p.club)}` : "";
  return `<a class="pcard${p.gem ? " gem" : ""}" href="giocatori.html?p=${encodeURIComponent(p.player_id)}">
    <div class="top">${flag(tm.code, "lg")}<div><div class="nm">${esc(p.name)}</div>
      <div class="meta">${esc(tm.nm ?? "")}, ${esc(t(`role.${p.role}`))}${p.birth_year ? `, ${p.birth_year}` : ""}</div></div></div>
    <div class="big">${signed(p[by], 2)}<small>${esc(t(by === "rating" ? "common.rating" : "common.score"))}</small></div>
    <div class="meta">${esc(t("common.p_top20"))} ${pct(p.p_top20)}, ${num(p.minutes)} ${esc(t("common.minutes").toLowerCase())}</div>
    ${club ? `<div class="meta">${club}</div>` : ""}
    ${p.gem ? `<span class="gemtag">${esc(t("gems.gem_label"))}</span>` : ""}
  </a>`;
}

// ---------- pizza plots ----------
const SHARE = new Set(["accurate_passes", "aerials_won", "dribbles_succeeded", "save_rate", "long_ball_share", "territory", "box_shot_share"]);

/** Format a pizza value for its metric. */
export function pizzaValue(key, v) {
  if (v == null) return "–";
  if (key === "shot_stopping") return `${signed(100 * v, 0)}%`;  // goals prevented: +20% = 4 conceded where 5 were expected
  if (SHARE.has(key)) return pct(v);
  if (key === "possession") return `${num(v, 0)}%`;
  if (key === "attack" || key === "defense") return signed(v, 2);
  return num(v, Math.abs(v) < 1 ? 2 : 1);
}

export function pizzaLabel(key) {
  if (key === "attack" || key === "defense") return t(`pizza.strength_${key}`);
  return gTitle(`metric.${key}`, null) ?? gTitle(`feature.${key}`, key);
}

/** Rows from model.playerPercentiles/teamPercentiles -> chart slices. */
export function toSlices(rows) {
  return rows.map((r) => {
    const label = pizzaLabel(r.key), value = pizzaValue(r.key, r.value), p = Math.round(r.pct);
    return { key: r.key, group: r.group, pct: r.pct, label, value, tip: t("pizza.tip", { label: esc(label), value: esc(value), pct: p }) };
  });
}

/** Pizza chart options with translated legend and accessible summary. */
export function pizzaOpts(slices, name, kind, extra = {}) {
  const groups = kind === "team" ? [t("pizza.g_attack"), t("pizza.g_poss"), t("pizza.g_defence")]
    : [t("pizza.g_attack"), t("pizza.g_build"), t("pizza.g_defence")];
  const list = slices.map((s) => `${s.label} ${Math.round(s.pct)}`).join(", ");
  return { groups, median: t("pizza.median"), aria: t("pizza.aria", { name, list }), ...extra };
}

/** "Show the numbers" table under a pizza. */
export function pizzaTable(slices, compare = null) {
  const cmp = new Map((compare?.slices || []).map((s) => [s.key, s]));
  const head = [{ label: t("giocatori.metric"), align: "l" }, { label: t("pizza.col_value") }, { label: t("pizza.col_pct"), g: "index.percentile" }];
  if (compare) head.push({ label: `${compare.name}: ${t("pizza.col_pct")}` });
  return dataTable(head, slices.map((s) => {
    const row = [esc(s.label), esc(s.value), num(s.pct, 0)];
    if (compare) row.push(cmp.has(s.key) ? num(cmp.get(s.key).pct, 0) : "–");
    return row;
  }));
}

/** One player on the drawn pitch: flag, surname, tournament rating; the full name is in the tooltip. */
export function xiSlot(p, teams) {
  const tm = teams.get(p.team_id) || {};
  const tip = t("home.xi_tip", { n: p.name, team: tm.nm ?? "", role: t(`role.${p.role}`), s: signed(p.rating, 2) });
  return `<a class="xi" href="giocatori.html?p=${encodeURIComponent(p.player_id)}" title="${esc(tip)}" aria-label="${esc(tip)}">
    ${flag(tm.code)}<span class="nm">${esc(p.name.split(" ").slice(1).join(" ") || p.name)}</span><span class="sc">${signed(p.rating, 2)}</span></a>`;
}

/** Team of the tournament with the rules chosen for the site: at most `cap` players per national team and at most
 * one per team in each group of the formation (the second rule is not stated on the page, user's choice; the report
 * explains it). */
export const XI_CAP = 3;
export function teamOfTournament(pool, teams, formation, label, { cap = XI_CAP, minMinutes } = {}) {
  return pitchHtml(bestEleven(pool, { formation, maxPerTeam: cap, onePerRole: true, minMinutes }), teams, label, formation);
}

/** Drop-down of the formations, for a team of the tournament. */
export function formationPicker(id, chosen) {
  return `<label>${esc(t("home.xi_form"))} <select id="${id}">${Object.keys(FORMATIONS).map((f) =>
    `<option value="${f}"${f === chosen ? " selected" : ""}>${f}</option>`).join("")}</select></label>`;
}

/** A bestEleven result drawn in its formation, attack at the top (lines from outcome.formationLines). */
export function pitchHtml(xi, teams, label, formation = "4-3-3") {
  const lines = formationLines(xi, formation);
  return `<div class="pitch" role="group" aria-label="${esc(label)}">${lines.map((l) =>
    `<div class="line">${l.filter(Boolean).map((p) => xiSlot(p, teams)).join("")}</div>`).join("")}</div>`;
}

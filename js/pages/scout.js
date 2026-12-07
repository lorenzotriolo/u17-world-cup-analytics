// Scouting blocks of the player page: who the numbers came against, the player's weight in his team, similar
// profiles, and a short deterministic summary. All inputs come from src/u17/models/scouting.py.
import { t } from "../i18n/index.js";
import { esc, flag, gTitle, gi, num, pct, stats, table } from "../ui.js";

const SHARE_SHOWN = ["total_shots", "chances_created", "touches_opp_box", "goals"];
const metricName = (m) => gTitle(`metric.${m}`, m);

/** Rows {metric, top, low, topMin, lowMin} for one player, in the role's weight order. */
export function splitRows(playerId, splits, roleMetrics) {
  const mine = splits.filter((r) => r.player_id === playerId);
  if (!mine.length) return [];
  const get = (tier, m) => mine.find((r) => r.tier === tier && r.metric === m);
  const mins = (tier) => mine.find((r) => r.tier === tier)?.minutes ?? 0;
  return roleMetrics.filter((m) => mine.some((r) => r.metric === m)).map((m) => ({
    metric: m, top: get("top", m)?.p90 ?? null, low: get("low", m)?.p90 ?? null, topMin: mins("top"), lowMin: mins("low"),
  }));
}

export function splitBlock(rows) {
  if (!rows.length) return "";
  const { topMin, lowMin } = rows[0];
  const cell = (v, minutes) => (minutes > 0 && v != null ? num(v, 2) : "–");
  return `<h3>${esc(t("scout.h_split"))}${gi("concept.split")}</h3>
    <p class="note">${esc(t("scout.split_note"))}</p>
    ${table([{ label: t("scout.col_metric"), align: "l" }, { label: t("scout.col_top", { m: num(topMin) }) },
      { label: t("scout.col_low", { m: num(lowMin) }) }],
    rows.map((r) => [esc(metricName(r.metric)), cell(r.top, r.topMin), cell(r.low, r.lowMin)]))}`;
}

export function shareMap(playerId, share) {
  return new Map(share.filter((r) => r.player_id === playerId).map((r) => [r.metric, r]));
}

export function shareBlock(sh) {
  const items = SHARE_SHOWN.filter((m) => sh.has(m)).map((m) => [pct(sh.get(m).share), t(`scout.share_${m}`)]);
  if (!items.length) return "";
  return `<h3>${esc(t("scout.h_share"))}${gi("concept.team_share")}</h3>${stats(items)}`;
}

export function similarBlock(playerId, similar, byId, teams) {
  const mine = similar.filter((r) => r.player_id === playerId).sort((a, b) => a.rank - b.rank);
  if (!mine.length) return "";
  const items = mine.map((r) => {
    const o = byId.get(r.other_id);
    if (!o) return "";
    const tm = teams.get(o.team_id) || {};
    return `<li><a href="?p=${encodeURIComponent(o.player_id)}">${esc(o.name)}</a> ${flag(tm.code)} <span class="muted">${esc(tm.nm ?? "")}${
      o.club ? `, ${esc(o.club)}` : ""}</span> <span class="sim">${esc(t("scout.similarity", { p: Math.round(100 * r.similarity) }))}</span>
      <button type="button" class="linkish" data-cmp="${esc(o.player_id)}">${esc(t("scout.compare"))}</button></li>`;
  }).join("");
  return `<h3>${esc(t("scout.h_similar"))}${gi("concept.similar")}</h3><p class="note">${esc(t("scout.similar_note"))}</p>
    <ol class="similar">${items}</ol>`;
}

/** Three or four plain sentences, each from a fixed rule, never invented. */
export function summary(p, slices, rows, sh) {
  const out = [];
  const best = [...slices].sort((a, b) => b.pct - a.pct)[0];
  if (best && best.pct >= 80) out.push(t("scout.b_top", { m: best.label.toLowerCase(), p: Math.round(best.pct) }));
  const key = rows[0];
  if (key && key.topMin > 0 && key.lowMin > 0) {
    const totTop = (key.top * key.topMin) / 90, totLow = (key.low * key.lowMin) / 90, tot = totTop + totLow;
    if (tot >= 2 && totLow / tot >= 0.7) out.push(t("scout.b_low_heavy", { m: metricName(key.metric).toLowerCase(), p: Math.round((100 * totLow) / tot) }));
    else if (key.low > 0 && key.top >= 0.8 * key.low) out.push(t("scout.b_steady", { m: metricName(key.metric).toLowerCase() }));
  } else if (key && key.lowMin > 0 && !key.topMin) out.push(t("scout.b_only_low"));
  const shots = sh.get("total_shots"), chances = sh.get("chances_created");
  const big = [shots && ["total_shots", shots.share], chances && ["chances_created", chances.share]].filter(Boolean).sort((a, b) => b[1] - a[1])[0];
  if (big && big[1] >= 0.2) out.push(t(`scout.b_share_${big[0]}`, { p: Math.round(100 * big[1]) }));
  if (p.minutes < 180) out.push(t("scout.b_few", { m: num(p.minutes) }));
  if (!out.length) return "";
  return `<h3>${esc(t("scout.h_summary"))}</h3><ul class="bullets">${out.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>`;
}

import { page } from "../shell.js";
import { load } from "../data.js";
import { t } from "../i18n/index.js";
import { block, esc, gTitle, num, pageHead, pct, stats } from "../ui.js";
import { playerIndex, teamIndex } from "../model.js";
import { emphasisScatter, mount } from "../charts.js";
import { playerCard } from "./common.js";

page("gems", async (root, meta) => {
  const d = await load("teams", "squads", "players", "player_performance", "hidden_gems", "player_obscurity");
  const rule = meta.gem_rule ?? { min_minutes: 90, min_p_top20: 0.5, min_obscurity: 0.6 };
  const teams = teamIndex(d.teams, d.squads);
  const people = playerIndex({ players: d.players, player_performance: d.player_performance, hidden_gems: d.hidden_gems, player_obscurity: d.player_obscurity });
  const pool = people.filter((p) => p.minutes >= rule.min_minutes && p.p_top20 != null && p.obscurity != null);
  const gems = people.filter((p) => p.gem).sort((a, b) => b.p_top20 - a.p_top20 || b.obscurity - a.obscurity);

  const why = (p) => {
    const m = p.reasons.filter((r) => r.kind === "metric").map((r) => gTitle(`metric.${r.metric}`, r.metric));
    const o = p.reasons.filter((r) => r.kind === "obscurity").map((r) => gTitle(`component.${r.component}`, r.component));
    return `<div class="meta"><strong>${esc(t("gems.why_metrics"))}:</strong> ${esc(m.join(", ") || "–")}</div>
      <div class="meta"><strong>${esc(t("gems.why_obsc"))}:</strong> ${esc(o.join(", ") || "–")}</div>
      ${p.minutes < 270 ? `<div class="meta note">${esc(t("gems.few_minutes"))}</div>` : ""}`;
  };
  const cards = gems.map((p) => playerCard(p, teams).replace(/<\/a>\s*$/, `${why(p)}</a>`)).join("");

  const points = pool.map((p) => ({ x: p.obscurity, y: p.p_top20, emph: p.gem, label: p.name,
    tip: `${p.name}, ${teams.get(p.team_id)?.nm ?? ""}\n${t("common.p_top20")} ${pct(p.p_top20)}\n${t("common.obscurity")} ${num(p.obscurity, 2)}` }));

  root.insertAdjacentHTML("beforeend", pageHead(t("gems.h1"), t("gems.dek")) +
    `<div class="wrap">${stats([[String(gems.length), t("gems.count"), "index.gem"]])}
      <p class="lede"><strong>${esc(t("gems.rule"))}:</strong> ${esc(t("gems.rule_v", { m: rule.min_minutes, p: pct(rule.min_p_top20), o: num(rule.min_obscurity, 1) }))}.</p></div>` +
    block(t("gems.map"), t("gems.map_note", { m: rule.min_minutes }), `<div class="chart" id="c-map"></div>
      <div class="legend"><span><i style="background:var(--gold)"></i>${esc(t("gems.gem_label"))}</span><span><i style="background:var(--context)"></i>${esc(t("gems.rest"))}</span></div>`, "index.obscurity") +
    block(t("gems.list"), "", `<div class="cards">${cards}</div>`, "index.gem"));

  mount(root.querySelector("#c-map"), emphasisScatter(points, { xLabel: t("gems.x"), yLabel: t("gems.y"), vline: rule.min_obscurity, hline: rule.min_p_top20 }));
});

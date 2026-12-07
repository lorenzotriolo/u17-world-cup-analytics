import { page } from "../shell.js";
import { load, optional } from "../data.js";
import { t } from "../i18n/index.js";
import { block, dataTable, esc, num, pageHead, pct, signed, table, teamLabel } from "../ui.js";
import { RANK_MIN_MINUTES, ROLE_ORDER, playerIndex, teamIndex } from "../model.js";
import { intervalDots, mount } from "../charts.js";
import { raeSection } from "./rae.js";

const MIN = RANK_MIN_MINUTES;

page("talenti", async (root) => {
  const d = await load("teams", "squads", "players", "player_performance");
  const [gems, obs, rae, style, styleMap] = await Promise.all([optional("hidden_gems"), optional("player_obscurity"),
    optional("rae", null), optional("team_style"), optional("team_style_map")]);
  const teams = teamIndex(d.teams, d.squads);
  const code = (p) => teams.get(p.team_id)?.code;
  const people = playerIndex({ players: d.players, player_performance: d.player_performance, hidden_gems: gems, player_obscurity: obs });
  const ranked = people
    .filter((p) => p.score != null && p.minutes >= MIN).sort((a, b) => b.score - a.score);
  const top = ranked.slice(0, 25);
  const label = (p) => `${p.name} (${code(p) ?? ""})`;
  const tip = (p) => `${p.name}, ${teams.get(p.team_id)?.nm ?? ""}\n${t(`role.${p.role}`)}, ${num(p.minutes)}'\n${t("common.score")} ${signed(p.score, 2)} (${signed(p.lo, 2)} / ${signed(p.hi, 2)})`;
  const link = (p) => `<a href="giocatori.html?p=${encodeURIComponent(p.player_id)}">${esc(p.name)}</a>${p.gem ? ` <span class="gemtag">${esc(t("common.gem"))}</span>` : ""}`;
  const cols = [{ label: t("talenti.rank") }, { label: t("common.player"), align: "l" }, { label: t("common.team"), align: "l" },
    { label: t("common.role"), align: "l" }, { label: t("common.minutes") }, { label: t("common.score"), g: "index.score" },
    { label: t("common.p_top20"), g: "index.p_top20" }];
  const row = (p, i) => [i + 1, link(p), teamLabel(code(p)), esc(t(`role.${p.role}`)), num(p.minutes), signed(p.score, 2), pct(p.p_top20)];

  const roles = ROLE_ORDER.map((r) => {
    const list = ranked.filter((p) => p.role === r).slice(0, 5);
    if (!list.length) return "";
    return `<div><h3>${esc(t(`role.${r}`))}</h3><ol class="results">${list.map((p) =>
      `<li>${link(p)} ${teamLabel(code(p), { link: false })} <b style="margin-left:auto">${signed(p.score, 2)}</b></li>`).join("")}</ol></div>`;
  }).join("");

  const ages = rae?.overall?.n ? raeSection(rae, { people, teams, teamStyle: style, styleMap }) : null;

  root.insertAdjacentHTML("beforeend", pageHead(t("talenti.h1"), t("talenti.dek")) +
    block(t("talenti.top"), t("talenti.top_note"), `<div class="chart" id="c-top"></div>` + dataTable(cols, top.map(row)), "index.score") +
    block(t("talenti.by_role"), "", `<div class="grid">${roles}</div>`) +
    (ages?.html ?? "") +
    block(t("talenti.all"), `${ranked.length} ${t("common.player").toLowerCase()}, ${MIN}+ ${t("common.minutes").toLowerCase()}`,
      table(cols, ranked.map(row), { wide: true, rowClass: (_, i) => (ranked[i].gem ? "gem" : "") })));

  ages?.draw(root);
  mount(root.querySelector("#c-top"), intervalDots(top.map((p) => ({ label: label(p), value: p.score, lo: p.lo, hi: p.hi, emph: p.gem, tip: tip(p) })),
    { xLabel: t("common.score") }));
});

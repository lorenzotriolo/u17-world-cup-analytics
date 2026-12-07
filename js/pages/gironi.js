import { page } from "../shell.js";
import { load } from "../data.js";
import { t } from "../i18n/index.js";
import { block, esc, pageHead, signed, table, teamLabel } from "../ui.js";
import { teamIndex, teamStatus } from "../model.js";

page("gironi", async (root) => {
  const d = await load("teams", "squads", "standings", "matches");
  const teams = teamIndex(d.teams, d.squads);
  const status = teamStatus(d.matches, d.teams);
  const code = (id) => teams.get(id)?.code;
  const qualified = (id) => status.get(id)?.reached !== "group";
  const head = [
    { label: t("common.team"), align: "l" }, { label: t("gironi.col_p") }, { label: t("gironi.col_w") },
    { label: t("gironi.col_d") }, { label: t("gironi.col_l") }, { label: t("gironi.col_goals") },
    { label: t("gironi.col_gd") }, { label: t("gironi.col_pts") },
  ];
  const row = (s) => [teamLabel(code(s.team_id)), s.played, s.w, s.d, s.l, `${s.gf}:${s.ga}`, signed(s.gd, 0), `<b>${s.pts}</b>`];

  const groups = [...new Set(d.standings.map((s) => s.grp))].sort();
  const cards = groups.map((g) => {
    const rows = d.standings.filter((s) => s.grp === g).sort((a, b) => a.rank - b.rank);
    const res = d.matches.filter((m) => m.stage === "group" && m.grp === g && m.status === "finished")
      .sort((a, b) => a.kickoff_utc.localeCompare(b.kickoff_utc))
      .map((m) => `<li>${teamLabel(code(m.home_id), { link: false })} <b>${m.home_goals}–${m.away_goals}</b> ${teamLabel(code(m.away_id), { link: false })}</li>`).join("");
    return `<div><h3>${esc(t("squadre.group", { g }))}</h3>
      ${table(head, rows.map(row), { rowClass: (_, i) => (qualified(rows[i].team_id) ? "q" : "") })}
      <details class="data"><summary>${esc(t("gironi.results"))}</summary><ul class="results">${res}</ul></details></div>`;
  }).join("");

  const thirds = d.standings.filter((s) => s.rank === 3).sort((a, b) => b.pts - a.pts || b.gd - a.gd || b.gf - a.gf);
  root.insertAdjacentHTML("beforeend", pageHead(t("gironi.h1"), t("gironi.dek")) +
    `<div class="wrap"><p class="note">${esc(t("gironi.qualified"))}</p><div class="grid">${cards}</div></div>` +
    block(t("gironi.thirds"), t("gironi.thirds_note"),
      table([{ label: t("common.team"), align: "l" }, { label: t("squadre.group", { g: "" }).trim() }, ...head.slice(1)],
        thirds.map((s) => [teamLabel(code(s.team_id)), s.grp, ...row(s).slice(1)]),
        { rowClass: (_, i) => (i < 8 ? "q" : "") })));
});

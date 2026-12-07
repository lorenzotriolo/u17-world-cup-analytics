import { page } from "../shell.js";
import { load, optional } from "../data.js";
import { locale, t } from "../i18n/index.js";
import { block, countryName, esc, flag, pageHead, teamLabel } from "../ui.js";
import { KO, teamIndex, winner } from "../model.js";

/** Order each round so a match sits next to the one its winner plays next (final backwards). */
function orderRounds(ko, bracketRows = []) {
  const draw = new Map(bracketRows.map((b) => [b.match_id, b.draw_order]));
  if (ko.length && ko.every((m) => draw.get(m.match_id) != null)) {
    return Object.fromEntries(KO.map((r) => [r, ko.filter((m) => m.stage === r).sort((a, b) => draw.get(a.match_id) - draw.get(b.match_id))]));
  }
  const by =Object.fromEntries(KO.map((r) => [r, ko.filter((m) => m.stage === r).sort((a, b) => a.match_id.localeCompare(b.match_id))]));
  const order = { final: by.final };
  for (let i = KO.length - 2; i >= 0; i--) {
    const parents = order[KO[i + 1]];
    const key = (m) => {
      for (const id of [winner(m), m.home_id, m.away_id].filter(Boolean)) {
        const pi = parents.findIndex((p) => p.home_id === id || p.away_id === id);
        if (pi >= 0) return pi * 2 + (parents[pi].home_id === id ? 0 : 1);
      }
      return 999;
    };
    order[KO[i]] = [...by[KO[i]]].sort((a, b) => key(a) - key(b) || a.match_id.localeCompare(b.match_id));
  }
  return order;
}

page("tabellone", async (root) => {
  const d = await load("teams", "squads", "matches");
  const teams = teamIndex(d.teams, d.squads);
  const code = (id) => teams.get(id)?.code;
  const ko = d.matches.filter((m) => KO.includes(m.stage));
  const order = orderRounds(ko, await optional("bracket", []));

  const box = (m) => {
    if (!m) return "";
    const w = winner(m);
    const side = (s) => {
      const id = m[`${s}_id`];
      const g = m.status === "finished" ? m[`${s}_goals`] + (m[`pens_${s}`] != null ? ` (${m[`pens_${s}`]})` : "") : "";
      const cls = w ? (id === w ? "w" : "l") : "";
      const name = id ? `${flag(code(id))}<span class="n">${esc(countryName(code(id)))}</span>` : `<span class="n">${esc(t("common.tbd"))}</span>`;
      return `<div class="row ${cls}">${name}<span class="g">${g}</span></div>`;
    };
    const pens = m.pens_home != null ? `<div class="pens">${esc(t("common.pens"))}</div>` : "";
    return `<div class="bm${m.stage === "final" ? " final" : ""}">${side("home")}${side("away")}${pens}</div>`;
  };

  const col = (title, ms) => `<div class="bcol"><h4>${esc(title)}</h4>${ms.map(box).join("")}</div>`;
  const half = (r) => { const ms = order[r]; const k = Math.max(1, ms.length / 2); return [ms.slice(0, k), ms.slice(k)]; };
  const [r32l, r32r] = half("r32"), [r16l, r16r] = half("r16"), [qfl, qfr] = half("qf"), [sfl, sfr] = half("sf");
  const third = d.matches.find((m) => m.stage === "third");
  const center = `<div class="bcol"><h4>${esc(t("stage.final"))}</h4>${box(order.final[0])}
    ${third ? `<h4 style="margin-top:18px">${esc(t("stage.third"))}</h4>${box(third)}` : ""}</div>`;
  const bracket = `<div class="bracket-scroll"><div class="bracket" role="img" aria-label="${esc(t("tabellone.h1"))}">
    ${col(t("stage.r32"), r32l)}${col(t("stage.r16"), r16l)}${col(t("stage.qf"), qfl)}${col(t("stage.sf"), sfl)}
    ${center}${col(t("stage.sf"), sfr)}${col(t("stage.qf"), qfr)}${col(t("stage.r16"), r16r)}${col(t("stage.r32"), r32r)}
  </div></div>`;

  const rounds = [...KO.slice(0, -1), "third", "final"].filter((r) => d.matches.some((m) => m.stage === r)).map((r) => {
    const items = d.matches.filter((m) => m.stage === r).sort((a, b) => a.kickoff_utc.localeCompare(b.kickoff_utc)).map((m) => {
      const score = m.status === "finished" ? `<b>${m.home_goals}–${m.away_goals}</b>${m.pens_home != null ? ` (${m.pens_home}–${m.pens_away} ${esc(t("common.pens"))})` : ""}` : esc(new Date(m.kickoff_utc + "Z").toLocaleString(locale(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }));
      return `<li>${teamLabel(code(m.home_id))} ${score} ${teamLabel(code(m.away_id))}</li>`;
    }).join("");
    return `<div><h3>${esc(t(`stage.${r}`))}</h3><ul class="results">${items}</ul></div>`;
  }).join("");

  root.insertAdjacentHTML("beforeend", pageHead(t("tabellone.h1"), t("tabellone.dek")) +
    `<div class="wrap">${bracket}</div>` + block(t("tabellone.rounds"), "", `<div class="grid">${rounds}</div>`));
});

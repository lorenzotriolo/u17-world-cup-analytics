import { page } from "../shell.js";
import { load, optional } from "../data.js";
import { t } from "../i18n/index.js";
import { block, dataTable, esc, num, pageHead, pct, signed, table, teamLabel } from "../ui.js";
import { RANK_MIN_MINUTES, ROLE_ORDER, playerIndex, teamIndex } from "../model.js";
import { mount, rankedBars } from "../charts.js";
import { TEAM_MIN_MINUTES, roleLeaders, topByTeam } from "../outcome.js";
import { XI_CAP, formationPicker, teamOfTournament } from "./common.js";
import { raeSection } from "./rae.js";

const MIN = RANK_MIN_MINUTES;

page("talenti", async (root) => {
  const d = await load("teams", "squads", "players", "player_performance");
  const [gems, obs, rae, style, styleMap] = await Promise.all([optional("hidden_gems"), optional("player_obscurity"),
    optional("rae", null), optional("team_style"), optional("team_style_map")]);
  const teams = teamIndex(d.teams, d.squads);
  const code = (p) => teams.get(p.team_id)?.code;
  const people = playerIndex({ players: d.players, player_performance: d.player_performance, hidden_gems: gems, player_obscurity: obs,
    player_rating: await optional("player_rating", []) });
  // rankings use the tournament rating, like the team of the tournament; the estimated level is shown alongside
  const ranked = people
    .filter((p) => p.rating != null && p.minutes >= MIN).sort((a, b) => b.rating - a.rating);
  const top = ranked.slice(0, 25);
  const label = (p) => `${p.name} (${code(p) ?? ""})`;
  const tip = (p) => `${p.name}, ${teams.get(p.team_id)?.nm ?? ""}\n${t(`role.${p.role}`)}, ${num(p.minutes)}'\n${t("common.rating")} ${signed(p.rating, 2)}, ${t("common.score").toLowerCase()} ${signed(p.score, 2)}`;
  const link = (p) => `<a href="giocatori.html?p=${encodeURIComponent(p.player_id)}">${esc(p.name)}</a>${p.gem ? ` <span class="gemtag">${esc(t("common.gem"))}</span>` : ""}`;
  const cols = [{ label: t("talenti.rank") }, { label: t("common.player"), align: "l" }, { label: t("common.team"), align: "l" },
    { label: t("common.role"), align: "l" }, { label: t("common.minutes") }, { label: t("common.rating"), g: "index.rating" },
    { label: t("common.score"), g: "index.score" },
    { label: t("common.p_top20"), g: "index.p_top20" }];
  const row = (p, i) => [i + 1, link(p), teamLabel(code(p)), esc(t(`role.${p.role}`)), num(p.minutes), p.rating != null ? signed(p.rating, 2) : "", signed(p.score, 2), pct(p.p_top20)];

  // best of each role by tournament rating, like the team of the tournament (outcome.roleLeaders)
  const leaders = roleLeaders(people, 5);
  const roles = ROLE_ORDER.map((r) => {
    const list = leaders.get(r) ?? [];
    if (!list.length) return "";
    return `<div><h3>${esc(t(`role.${r}`))}</h3><ol class="results">${list.map((p) =>
      `<li>${link(p)} ${teamLabel(code(p), { link: false })} <b style="margin-left:auto">${signed(p.rating, 2)}</b></li>`).join("")}</ol></div>`;
  }).join("");

  const best = topByTeam(people, 3, MIN);
  const nations = [...best.keys()].map((id) => teams.get(id)).filter(Boolean)
    .sort((a, b) => a.nm.localeCompare(b.nm)).map((tm) =>
      `<div><h3>${teamLabel(tm.code)}</h3><ul class="results">${best.get(tm.team_id).map((p) =>
        `<li><span class="who">${link(p)} <small>${esc(t(`role.${p.role}`))}</small></span><b>${signed(p.rating, 2)}</b></li>`).join("")}</ul></div>`).join("");

  // team of the tournament of each continent, in the formation picked (4-4-2 first), same rules as the overall one
  // (common.teamOfTournament); Oceania (three teams) goes with Asia
  const GROUPS = { CAF: ["CAF"], AFC_OFC: ["AFC", "OFC"], CONCACAF: ["CONCACAF"], CONMEBOL: ["CONMEBOL"], UEFA: ["UEFA"] };
  const inGroup = (c) => (p) => GROUPS[c].includes(teams.get(p.team_id)?.confederation);
  const confs = Object.keys(GROUPS).filter((c) => people.some(inGroup(c)));
  let conf = null, form = "4-4-2";
  const confXi = (c, f) => teamOfTournament(people.filter(inGroup(c)), teams, f, t("talenti.conf_aria", { c: t(`conf.${c}`), f }));
  const confBlock = confs.length ? block(t("talenti.conf_h"), t("talenti.conf_note", { m: TEAM_MIN_MINUTES, k: XI_CAP }),
    `<div class="controls"><span class="seg wrap-seg" role="group" aria-label="${esc(t("talenti.conf_pick"))}">${confs.map((c, i) =>
      `<button type="button" data-c="${c}" aria-pressed="${i === 0}">${esc(t(`conf.${c}`))}</button>`).join("")}</span>
       ${formationPicker("conf-form", form)}</div>
     <div id="conf-xi">${confXi((conf = confs[0]), form)}</div>`, "index.rating") : "";

  const ages = rae?.overall?.n ? raeSection(rae, { people, teams, teamStyle: style, styleMap }) : null;

  root.insertAdjacentHTML("beforeend", pageHead(t("talenti.h1"), t("talenti.dek")) +
    block(t("talenti.top"), t("talenti.top_note", { m: MIN }), `<div class="chart" id="c-top"></div>` + dataTable(cols, top.map(row)), "index.rating") +
    block(t("talenti.by_role"), t("talenti.by_role_note", { m: MIN }), `<div class="grid">${roles}</div>`, "index.rating") +
    `<div id="continenti">${confBlock}</div>` +
    `<div id="nazionali">${block(t("talenti.by_team"), t("talenti.by_team_note", { m: MIN }), `<div class="nations">${nations}</div>`)}</div>` +
    (ages?.html ?? "") +
    block(t("talenti.all"), `${ranked.length} ${t("common.player").toLowerCase()}, ${MIN}+ ${t("common.minutes").toLowerCase()}`,
      table(cols, ranked.map(row), { wide: true, rowClass: (_, i) => (ranked[i].gem ? "gem" : "") })));

  root.querySelectorAll(".wrap-seg button").forEach((b) => b.addEventListener("click", () => {
    root.querySelectorAll(".wrap-seg button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    root.querySelector("#conf-xi").innerHTML = confXi((conf = b.dataset.c), form);
  }));
  root.querySelector("#conf-form")?.addEventListener("change", (e) => {
    root.querySelector("#conf-xi").innerHTML = confXi(conf, (form = e.target.value));
  });
  ages?.draw(root);
  mount(root.querySelector("#c-top"), rankedBars(top.map((p) => ({ label: label(p), value: p.rating, hl: p.gem, tip: tip(p) })),
    { xLabel: t("common.rating"), fmt: (x) => num(x, 2) }));
  // the blocks did not exist when the page loaded, so the browser could not jump to the anchor
  const anchor = location.hash && root.querySelector(location.hash.replace(/[^#\w-]/g, ""));
  if (anchor) anchor.scrollIntoView();
});

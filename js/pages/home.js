import { page } from "../shell.js";
import { load, optional } from "../data.js";
import { lang, t } from "../i18n/index.js";
import { countryName, esc, flag, gi, num } from "../ui.js";
import { PIZZA_MIN_MINUTES, RANK_MIN_MINUTES, playerIndex, playerPercentiles, postIndex, teamIndex, teamStatus } from "../model.js";
import { mount, pizza, rankedBars, splitBars, stylePanel } from "../charts.js";
import { pizzaOpts, playerCard, toSlices } from "./common.js";

page("home", async (root) => {
  const d = await load("teams", "squads", "matches", "players", "player_performance", "hidden_gems",
    "player_obscurity", "clubs_by_country", "team_style_map");
  const teams = teamIndex(d.teams, d.squads);
  const status = teamStatus(d.matches, d.teams);
  const code = (id) => teams.get(id)?.code;
  const nPlayers = d.squads.reduce((s, x) => s + x.n, 0);
  const alive = [...status.values()].filter((s) => s.alive).length;

  // ---------- hero: wall of nations ----------
  const wall = [...d.squads].sort((a, b) => (teams.get(a.team_id)?.grp ?? "").localeCompare(teams.get(b.team_id)?.grp ?? "")
    || countryName(a.team_code).localeCompare(countryName(b.team_code), lang()));
  const done = d.matches.filter((m) => m.status === "finished");
  const goals = done.reduce((s, m) => s + m.home_goals + m.away_goals, 0);
  const next = d.matches.filter((m) => m.status !== "finished" && m.home_id && m.away_id)
    .sort((a, b) => a.kickoff_utc.localeCompare(b.kickoff_utc))[0];
  const nextTxt = next
    ? `${flag(code(next.home_id))} ${flag(code(next.away_id))}<br>${esc(countryName(code(next.home_id)))} ${esc(t("common.vs"))} ${esc(countryName(code(next.away_id)))}`
    : "–";

  root.insertAdjacentHTML("beforeend", `
    <section class="hero wrap">
      <h1>${esc(t("home.h1"))}</h1>
      <p class="dek">${esc(t("home.dek", { players: num(nPlayers), teams: d.squads.length }))}</p>
      <div class="wall" role="list">${wall.map((s) => {
        const st = status.get(s.team_id);
        return `<a role="listitem" class="${st?.alive ? "" : "out"}" href="squadra.html?t=${s.team_code}"
          aria-label="${esc(countryName(s.team_code))}, ${esc(st?.alive ? t("common.alive") : t("common.out"))}">
          <img src="vendor/flags/${s.iso2}.svg" alt=""><span class="nm">${esc(countryName(s.team_code))}</span></a>`;
      }).join("")}</div>
      <div class="wall-key"><span><b>${esc(t("home.wall_alive", { n: alive }))}</b></span>
        <span>${esc(t("home.wall_out", { n: d.squads.length - alive }))}</span><span>${esc(t("home.wall_hint"))}</span></div>
      <div class="stats">
        <div class="stat"><div class="v">${num(done.length)}</div><div class="l">${esc(t("home.stat_matches"))}</div></div>
        <div class="stat"><div class="v">${num(goals)}</div><div class="l">${esc(t("home.stat_goals"))}</div></div>
        <div class="stat"><div class="v">${num(goals / Math.max(done.length, 1), 2)}</div><div class="l">${esc(t("home.stat_avg"))}</div></div>
        <div class="stat"><div class="v txt">${nextTxt}</div><div class="l">${esc(t("home.stat_next"))}${next ? ", " + esc(t(`stage.${next.stage}`)) : ""}</div></div>
      </div>
    </section>`);

  // ---------- stories ----------
  const everyone = playerIndex(d);
  const ps = everyone.filter((p) => p.score != null && p.minutes >= RANK_MIN_MINUTES);
  const top = [...ps].sort((a, b) => b.score - a.score).slice(0, 6);
  const shown = new Set(top.map((p) => p.player_id));
  const gems = ps.filter((p) => p.gem && !shown.has(p.player_id)).sort((a, b) => b.score - a.score).slice(0, 4);

  const post = await optional("player_metric_post", []);
  const bestSlices = top.length ? toSlices(playerPercentiles(top[0], everyone, postIndex(post))) : [];
  root.insertAdjacentHTML("beforeend", `
    <section class="block wrap"><div class="story">
      <div class="txt"><h2>${esc(t("home.s_talent_h"))}</h2><p>${esc(t("home.s_talent_p"))}</p>
        <a class="go" href="talenti.html">${esc(t("home.s_talent_go"))}</a></div>
      <div class="cards">${top.map((p) => playerCard(p, teams)).join("")}</div>
    </div>
    ${bestSlices.length ? `<div class="story best-pizza"><div class="txt"><h3>${esc(t("pizza.home_h"))}${gi("concept.pizza")}</h3>
      <p><a href="giocatori.html?p=${encodeURIComponent(top[0].player_id)}">${esc(top[0].name)}</a>, ${esc(teams.get(top[0].team_id)?.nm ?? "")}, ${esc(t(`role.${top[0].role}`))}</p>
      <p class="note">${esc(t("pizza.note_player", { role: t(`role_pl.${top[0].role}`), m: PIZZA_MIN_MINUTES }))}</p></div>
      <div class="chart" id="best-pizza"></div></div>` : ""}</section>
    <div class="band"><section class="wrap"><div class="story">
      <div class="txt"><h2>${esc(t("home.s_gems_h"))}</h2><p>${esc(t("home.s_gems_p"))}</p>
        <a class="go" href="gems.html">${esc(t("home.s_gems_go"))}</a></div>
      <div class="cards">${gems.map((p) => playerCard(p, teams)).join("")}</div>
    </div></section></div>`);

  // ---------- simulation teaser ----------
  const odds = (await optional("sim_odds", [])).filter((o) => o.checkpoint === "today" && o.p_win > 0)
    .sort((a, b) => b.p_win - a.p_win).slice(0, 6);
  if (odds.length) root.insertAdjacentHTML("beforeend", `
    <section class="block wrap"><div class="story">
      <div class="txt"><h2>${esc(t("sim.home_h"))}</h2><p>${esc(t("sim.home_p"))}</p>
        <a class="go" href="simulazione.html">${esc(t("sim.home_go"))}</a></div>
      <figure class="chart"><div id="sim-odds"></div></figure>
    </div></section>`);

  const abroad = d.squads.reduce((s, x) => s + x.abroad, 0);
  const hosts = new Map();
  for (const r of d.clubs_by_country) {
    const h = hosts.get(r.club_country) || { home: 0, foreign: 0 };
    if (r.club_country === r.team_code) h.home += r.n; else h.foreign += r.n;
    hosts.set(r.club_country, h);
  }
  const hostRows = [...hosts].map(([c, v]) => ({ c, ...v })).filter((r) => r.foreign > 0)
    .sort((a, b) => b.foreign - a.foreign).slice(0, 8)
    .map((r) => ({ label: countryName(r.c), a: r.home, b: r.foreign,
      tip: t("dove.tip_host", { c: countryName(r.c), n: r.home + r.foreign, f: r.foreign }) }));

  root.insertAdjacentHTML("beforeend", `
    <section class="block wrap"><div class="story">
      <div class="txt"><h2>${esc(t("home.s_where_h"))}</h2>
        <p>${esc(t("home.s_where_p", { abroad: num(abroad), total: num(nPlayers) }))}</p>
        <a class="go" href="dove.html">${esc(t("home.s_where_go"))}</a></div>
      <figure class="chart"><div id="where"></div><div class="legend"><span><i style="background:var(--s1)"></i>${esc(t("dove.home"))}</span><span><i style="background:var(--s2)"></i>${esc(t("dove.foreign"))}</span></div></figure>
    </div></section>
    <section class="block wrap"><div class="story">
      <div class="txt"><h2>${esc(t("home.s_style_h"))}</h2><p>${esc(t("home.s_style_p"))}</p>
        <a class="go" href="stili.html">${esc(t("home.s_style_go"))}</a></div>
      <figure class="chart"><div id="styles"></div><figcaption class="cap">${esc(t("home.s_style_cap", { n: alive }))}</figcaption></figure>
    </div></section>`);

  if (bestSlices.length) mount(root.querySelector("#best-pizza"), pizza(bestSlices, pizzaOpts(bestSlices, top[0].name, "player", { maxSize: 460 })));
  if (odds.length) mount(root.querySelector("#sim-odds"), rankedBars(odds.map((o) => ({ label: countryName(code(o.team_id)),
    value: 100 * o.p_win, tip: t("sim.tip_odds", { c: countryName(code(o.team_id)), p: `${num(100 * o.p_win, o.p_win < 0.1 ? 1 : 0)}%` }) })),
  { fmt: (x) => `${num(x, x < 10 ? 1 : 0)}%` }));
  mount(root.querySelector("#where"), splitBars(hostRows, { aLabel: t("dove.home"), bLabel: t("dove.foreign") }));
  const pts = d.team_style_map.map((r) => ({ x: r.pc1, y: r.pc2, label: teams.get(r.team_id)?.nm ?? "", id: r.team_id }));
  const dom = { x: [Math.min(...pts.map((p) => p.x)) - 0.4, Math.max(...pts.map((p) => p.x)) + 0.4],
                y: [Math.min(...pts.map((p) => p.y)) - 0.4, Math.max(...pts.map((p) => p.y)) + 0.4] };
  mount(root.querySelector("#styles"), stylePanel(pts, (p) => status.get(p.id)?.alive, dom, { labelsK: 8 }));
});

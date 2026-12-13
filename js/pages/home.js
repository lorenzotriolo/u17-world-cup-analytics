import { page } from "../shell.js";
import { load, optional } from "../data.js";
import { lang, t } from "../i18n/index.js";
import { countryName, esc, flag, gi, num, signed } from "../ui.js";
import { PIZZA_MIN_MINUTES, RANK_MIN_MINUTES, playerIndex, playerPercentiles, postIndex, teamIndex, teamStatus } from "../model.js";
import { mount, pizza, rankedBars, splitBars, stylePanel } from "../charts.js";
import { pizzaOpts, playerCard, toSlices } from "./common.js";
import { TEAM_MIN_MINUTES, bestEleven, podium, topScorers } from "../outcome.js";

/** One player on the drawn pitch: flag, surname, score; the full name is in the tooltip. */
function xiSlot(p, teams) {
  const tm = teams.get(p.team_id) || {};
  const tip = t("home.xi_tip", { n: p.name, team: tm.nm ?? "", role: t(`role.${p.role}`), s: signed(p.score, 2) });
  return `<a class="xi" href="giocatori.html?p=${encodeURIComponent(p.player_id)}" title="${esc(tip)}" aria-label="${esc(tip)}">
    ${flag(tm.code)}<span class="nm">${esc(p.name.split(" ").slice(-1)[0])}</span><span class="sc">${signed(p.score, 2)}</span></a>`;
}

/** 4-3-3 from bestEleven, attack at the top; full-backs on the flanks of the back line. */
function pitchHtml(xi, teams) {
  const by = new Map(xi.map((r) => [r.role, r.players]));
  const [fb1, fb2] = by.get("FB"), [w1, w2] = by.get("AM_W");
  const lines = [[w1, ...by.get("ST"), w2], by.get("CM"), [fb1, ...by.get("CB"), fb2], by.get("GK")];
  return `<div class="pitch" role="group" aria-label="${esc(t("home.xi_aria"))}">${lines.map((l) =>
    `<div class="line">${l.filter(Boolean).map((p) => xiSlot(p, teams)).join("")}</div>`).join("")}</div>`;
}

page("home", async (root) => {
  const d = await load("teams", "squads", "matches", "players", "player_performance", "hidden_gems",
    "player_obscurity", "clubs_by_country", "team_style_map");
  const teams = teamIndex(d.teams, d.squads);
  const status = teamStatus(d.matches, d.teams);
  const code = (id) => teams.get(id)?.code;
  const nPlayers = d.squads.reduce((s, x) => s + x.n, 0);
  const alive = [...status.values()].filter((s) => s.alive).length;
  const pod = podium(d.matches);  // set once the final is played: the site then tells the outcome
  const everyone = playerIndex(d);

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

  // the tournament is over: champion, final score and podium instead of "next match"
  let champHtml = "", lastStat = `<div class="stat"><div class="v txt">${nextTxt}</div><div class="l">${esc(t("home.stat_next"))}${
    next ? ", " + esc(t(`stage.${next.stage}`)) : ""}</div></div>`;
  if (pod) {
    const f = pod.final, champHome = f.home_id === pod.champion;
    const [wg, lg] = champHome ? [f.home_goals, f.away_goals] : [f.away_goals, f.home_goals];
    const [wp, lp] = champHome ? [f.pens_home, f.pens_away] : [f.pens_away, f.pens_home];
    const score = `${wg}-${lg}` + (wp != null && lp != null ? ` (${t("common.pens")} ${wp}-${lp})` : "");
    const day = new Intl.DateTimeFormat(lang(), { day: "numeric", month: "long", timeZone: "UTC" }).format(new Date(`${f.kickoff_utc}Z`));
    const places = [pod.champion, pod.runnerUp, pod.third, pod.fourth];
    champHtml = `<div class="champ">${flag(code(pod.champion), "xl")}<div>
        <h1>${esc(t("home.champ_h", { c: countryName(code(pod.champion)) }))}</h1>
        <p class="champ-final">${esc(t("home.champ_final", { o: countryName(code(pod.runnerUp)), s: score, d: day }))}</p></div></div>
      <ol class="podium" aria-label="${esc(t("home.podium"))}">${places.map((id, i) => id ? `<li class="p${i + 1}">
        <a href="squadra.html?t=${code(id)}">${flag(code(id), "lg")}<span><b>${esc(countryName(code(id)))}</b>
        <small>${esc(t(`common.place_${i + 1}`))}</small></span></a></li>` : "").join("")}</ol>`;
    const scorers = topScorers(everyone);
    if (scorers.length) lastStat = `<div class="stat"><div class="v txt">${scorers.map((p) => `${flag(code(p.team_id))}
      <a href="giocatori.html?p=${encodeURIComponent(p.player_id)}">${esc(p.name)}</a>`).join("<br>")}</div>
      <div class="l">${esc(t("home.stat_scorer", { g: scorers[0].goals }))}</div></div>`;
  }

  root.insertAdjacentHTML("beforeend", `
    <section class="hero wrap${pod ? " over" : ""}">
      ${pod ? champHtml : `<h1>${esc(t("home.h1"))}</h1>`}
      <p class="dek">${esc(t(pod ? "home.dek_over" : "home.dek", { players: num(nPlayers), teams: d.squads.length }))}</p>
      <div class="wall" role="list">${wall.map((s) => {
        const st = status.get(s.team_id), champ = pod?.champion === s.team_id;
        const state = champ ? t("common.place_1") : st?.alive ? t("common.alive") : t("common.out");
        return `<a role="listitem" class="${champ ? "champ" : st?.alive ? "" : "out"}" href="squadra.html?t=${s.team_code}"
          aria-label="${esc(countryName(s.team_code))}, ${esc(state)}">
          <img src="vendor/flags/${s.iso2}.svg" alt=""><span class="nm">${esc(countryName(s.team_code))}</span></a>`;
      }).join("")}</div>
      <div class="wall-key">${pod ? `<span>${esc(t("home.wall_over", { n: d.squads.length - 1 }))}</span>`
        : `<span><b>${esc(t("home.wall_alive", { n: alive }))}</b></span><span>${esc(t("home.wall_out", { n: d.squads.length - alive }))}</span>`}
        <span>${esc(t("home.wall_hint"))}</span></div>
      <div class="stats">
        <div class="stat"><div class="v">${num(done.length)}</div><div class="l">${esc(t("home.stat_matches"))}</div></div>
        <div class="stat"><div class="v">${num(goals)}</div><div class="l">${esc(t("home.stat_goals"))}</div></div>
        <div class="stat"><div class="v">${num(goals / Math.max(done.length, 1), 2)}</div><div class="l">${esc(t("home.stat_avg"))}</div></div>
        ${lastStat}
      </div>
    </section>`);

  if (pod) root.insertAdjacentHTML("beforeend", `
    <section class="block wrap"><div class="story">
      <div class="txt"><h2>${esc(t("home.xi_h"))}</h2><p>${esc(t("home.xi_p", { m: TEAM_MIN_MINUTES }))}</p>
        <a class="go" href="giocatori.html#ruoli">${esc(t("home.xi_go"))}</a></div>
      ${pitchHtml(bestEleven(everyone), teams)}
    </div></section>`);

  // ---------- stories ----------
  const ps = everyone.filter((p) => p.score != null && p.minutes >= RANK_MIN_MINUTES);
  const top = [...ps].sort((a, b) => b.score - a.score).slice(0, 6);
  const shown = new Set(top.map((p) => p.player_id));
  const gems = ps.filter((p) => p.gem && !shown.has(p.player_id)).sort((a, b) => b.score - a.score).slice(0, 4);

  const post = await optional("player_metric_post", []);
  const bestSlices = top.length ? toSlices(playerPercentiles(top[0], everyone, postIndex(post))) : [];
  root.insertAdjacentHTML("beforeend", `
    <section class="block wrap"><div class="story">
      <div class="txt"><h2>${esc(t(pod ? "home.s_talent_h_over" : "home.s_talent_h"))}</h2><p>${esc(t("home.s_talent_p"))}</p>
        <a class="go" href="talenti.html">${esc(t("home.s_talent_go"))}</a></div>
      <div class="cards">${top.map((p) => playerCard(p, teams)).join("")}</div>
    </div>
    ${bestSlices.length ? `<div class="story best-pizza"><div class="txt"><h3>${esc(t(pod ? "pizza.home_h_over" : "pizza.home_h"))}${gi("concept.pizza")}</h3>
      <p><a href="giocatori.html?p=${encodeURIComponent(top[0].player_id)}">${esc(top[0].name)}</a>, ${esc(teams.get(top[0].team_id)?.nm ?? "")}, ${esc(t(`role.${top[0].role}`))}</p>
      <p class="note">${esc(t("pizza.note_player", { role: t(`role_pl.${top[0].role}`), m: PIZZA_MIN_MINUTES }))}</p></div>
      <div class="chart" id="best-pizza"></div></div>` : ""}</section>
    <div class="band"><section class="wrap"><div class="story">
      <div class="txt"><h2>${esc(t("home.s_gems_h"))}</h2><p>${esc(t("home.s_gems_p"))}</p>
        <a class="go" href="gems.html">${esc(t("home.s_gems_go"))}</a></div>
      <div class="cards">${gems.map((p) => playerCard(p, teams)).join("")}</div>
    </div></section></div>`);

  // ---------- simulation teaser ----------
  // after the final: the odds from before kick-off, with the champion highlighted
  const allOdds = await optional("sim_odds", []);
  const cp = pod ? "pre" : "today";
  const ranked = allOdds.filter((o) => o.checkpoint === cp && o.p_win > 0).sort((a, b) => b.p_win - a.p_win);
  let odds = ranked.slice(0, pod ? 8 : 6);
  let simP = t("sim.home_p");
  if (pod) {
    const ci = ranked.findIndex((o) => o.team_id === pod.champion);
    if (ci >= odds.length) odds = [...odds.slice(0, -1), ranked[ci]];
    const c = countryName(code(pod.champion)), pw = ranked[ci]?.p_win ?? 0;
    const p = `${num(100 * pw, pw < 0.1 ? 1 : 0)}%`;
    simP = ci === 0 ? t("sim.home_p_over_fav", { c, p }) : t("sim.home_p_over", { c, p, r: Math.max(ci, 0) });
  }
  if (odds.length) root.insertAdjacentHTML("beforeend", `
    <section class="block wrap"><div class="story">
      <div class="txt"><h2>${esc(t(pod ? "sim.home_h_over" : "sim.home_h"))}</h2><p>${esc(simP)}</p>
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
      <figure class="chart"><div id="styles"></div><figcaption class="cap">${esc(pod ? t("home.s_style_cap_over") : t("home.s_style_cap", { n: alive }))}</figcaption></figure>
    </div></section>`);

  if (bestSlices.length) mount(root.querySelector("#best-pizza"), pizza(bestSlices, pizzaOpts(bestSlices, top[0].name, "player", { maxSize: 460 })));
  if (odds.length) mount(root.querySelector("#sim-odds"), rankedBars(odds.map((o) => ({ label: countryName(code(o.team_id)),
    value: 100 * o.p_win, hl: pod?.champion === o.team_id, tip: t("sim.tip_odds", { c: countryName(code(o.team_id)), p: `${num(100 * o.p_win, o.p_win < 0.1 ? 1 : 0)}%` }) })),
  { fmt: (x) => `${num(x, x < 10 ? 1 : 0)}%` }));
  mount(root.querySelector("#where"), splitBars(hostRows, { aLabel: t("dove.home"), bLabel: t("dove.foreign") }));
  const pts = d.team_style_map.map((r) => ({ x: r.pc1, y: r.pc2, label: teams.get(r.team_id)?.nm ?? "", id: r.team_id }));
  const dom = { x: [Math.min(...pts.map((p) => p.x)) - 0.4, Math.max(...pts.map((p) => p.x)) + 0.4],
                y: [Math.min(...pts.map((p) => p.y)) - 0.4, Math.max(...pts.map((p) => p.y)) + 0.4] };
  mount(root.querySelector("#styles"), stylePanel(pts, pod ? (p) => [pod.champion, pod.runnerUp, pod.third, pod.fourth].includes(p.id) : (p) => status.get(p.id)?.alive, dom, { labelsK: 8 }));
});

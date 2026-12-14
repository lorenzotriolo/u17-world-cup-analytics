import { page } from "../shell.js";
import { load, optional } from "../data.js";
import { locale, t } from "../i18n/index.js";
import { block, countryName, esc, flag, gTitle, gi, num, signed, stats, table, teamLabel } from "../ui.js";
import { RANK_MIN_MINUTES, ROLE_ORDER, familyNames, playerIndex, teamIndex, teamPercentiles, teamStatus, winner } from "../model.js";
import { placeOf, podium } from "../outcome.js";
import { mount, pizza, rankedBars } from "../charts.js";
import { pizzaOpts, pizzaTable, playerCard, toSlices } from "./common.js";

page("squadra", async (root) => {
  // strength: the Bayesian team model of the simulation and the paper (team_strength is only the opponent adjustment)
  const d = await load("teams", "squads", "matches", "team_strength_bayes", "team_style", "team_style_map", "players");
  const perf = await optional("player_performance", []);
  const gems = await optional("hidden_gems", []);
  const [ratings, formations, lineup] = await Promise.all([optional("player_rating", []), optional("team_formation", []),
    optional("team_best_xi", [])]);
  const [teamXg, playerXg] = await Promise.all([optional("team_xg", []), optional("player_xg", [])]);
  const xgOf = new Map(playerXg.map((r) => [r.player_id, r]));
  const teams = teamIndex(d.teams, d.squads);
  const code = new URLSearchParams(location.search).get("t");
  const tm = [...teams.values()].find((x) => x.code === code);
  const back = `<p class="wrap backlink"><a href="squadre.html">${esc(t("squadra.back"))}</a></p>`;
  if (!tm) { root.insertAdjacentHTML("beforeend", `<div class="wrap empty"><p>${esc(t("squadra.notfound"))}</p></div>` + back); return; }
  document.title = `${tm.nm} – ${document.title.split("–").pop().trim()}`;

  const st = teamStatus(d.matches, d.teams).get(tm.team_id);
  const ranked = [...d.team_strength_bayes].sort((a, b) => b.overall - a.overall);
  const rank = ranked.findIndex((s) => s.team_id === tm.team_id) + 1;
  const str = d.team_strength_bayes.find((s) => s.team_id === tm.team_id);

  // ---- header + key facts
  const place = placeOf(podium(d.matches), tm.team_id);  // after the final: champion, 2nd, 3rd, 4th
  const chipTxt = place ? t(`common.place_${place}`) : st?.alive ? t("common.alive") : t("common.out");
  const chip = `<span class="chip${st?.alive || place === 1 ? "" : " out"}">${esc(chipTxt)}</span>`;
  const head = `<header class="head wrap"><div class="tc-head">${flag(code, "xl")}<div>
    <h1>${esc(tm.nm)}${chip}</h1><p class="dek">${esc(tm.confederation ?? "")}</p></div></div></header>`;
  const facts = stats([
    [esc(tm.grp ?? "–"), t("squadra.group")],
    [esc(tm.coach ?? "–"), t("squadra.coach")],
    [`${num(tm.avg_age, 1)}`, t("squadra.age")],
    [num(tm.avg_height, 1), `${t("squadra.height")} (${t("common.cm")})`],
    [`${tm.abroad ?? 0} / ${tm.n ?? "–"}`, t("squadra.abroad")],
    [esc(place ? t(`common.place_${place}`) : t(`stage.${st?.reached ?? "group"}`)), t("squadra.reached")],
    [rank ? t("squadra.rank_of", { r: rank, n: ranked.length }) : "–", t("squadra.strength"), "concept.strength"],
  ]);

  // ---- path through the tournament
  const mine = d.matches.filter((m) => m.home_id === tm.team_id || m.away_id === tm.team_id)
    .sort((a, b) => a.kickoff_utc.localeCompare(b.kickoff_utc));
  const path = mine.map((m) => {
    const home = m.home_id === tm.team_id;
    const opp = home ? m.away_id : m.home_id;
    const oc = teams.get(opp)?.code;
    if (m.status !== "finished") {
      const when = new Date(m.kickoff_utc + "Z").toLocaleString(locale(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
      return `<div class="m"><div class="r">${esc(t(`stage.${m.stage}`))}</div><div>${esc(t("common.vs"))} ${oc ? teamLabel(oc) : esc(t("common.tbd"))}</div><div class="r">${esc(when)}</div></div>`;
    }
    const w = winner(m);
    const res = w ? (w === tm.team_id ? "W" : "L") : "D";
    const gf = home ? m.home_goals : m.away_goals, ga = home ? m.away_goals : m.home_goals;
    const pens = m.pens_home != null ? ` <span class="r">(${home ? m.pens_home : m.pens_away}–${home ? m.pens_away : m.pens_home} ${esc(t("common.pens"))})</span>` : "";
    return `<div class="m ${res}"><div class="r">${esc(t(`stage.${m.stage}`))}${m.stage === "group" ? ` ${esc(m.round_label ?? "")}` : ""}</div>
      <div class="s">${gf}–${ga}${pens}</div><div>${esc(t("common.vs"))} ${teamLabel(oc)}</div></div>`;
  }).join("");

  // ---- where the players play
  const cc = Object.entries(tm.club_countries ?? {}).sort((a, b) => b[1] - a[1]);
  const whereRows = cc.map(([c, n]) => ({ label: countryName(c), value: n, hl: c === code,
    tip: `${countryName(c)}: ${n}${c === code ? ` (${t("squadra.home_club")})` : ""}` }));
  if (tm.free_agents) whereRows.push({ label: t("squadra.free"), value: tm.free_agents, hl: false });

  // ---- style
  const slices = toSlices(teamPercentiles(tm.team_id, d.team_style, d.team_strength_bayes));
  const { names } = familyNames(d.team_style, d.team_style_map);
  const cl = d.team_style_map.find((r) => r.team_id === tm.team_id)?.cluster;
  const family = cl != null ? `<p class="lede"><strong>${esc(t("squadra.family"))}${gi("concept.family")}:</strong> ${esc(names.get(cl) ?? "")}</p>` : "";

  // ---- strength
  const strengthBlock = str ? stats([
    [signed(str.attack, 2), t("squadra.attack")],
    [signed(str.defense, 2), t("squadra.defense")],
    [signed(str.overall, 2), t("squadra.overall")],
  ]) : "";
  const tx = teamXg.find((r) => r.team_id === tm.team_id);
  const xgBlock = tx ? stats([
    [num(tx.xg_for_pm, 2), t("squadra.xg_for"), "concept.xg"],
    [num(tx.xg_against_pm, 2), t("squadra.xg_against"), "concept.xg"],
  ]) + `<p class="note">${esc(t("squadra.goals_vs_xg", { gf: num(tx.goals_for), xf: num(tx.xg_for, 1),
    ga: num(tx.goals_against), xa: num(tx.xg_against, 1) }))}</p>` : "";

  // ---- players
  const people = playerIndex({ players: d.players.filter((p) => p.team_id === tm.team_id), player_performance: perf, hidden_gems: gems,
    player_rating: ratings });
  const best = people.filter((p) => p.rating != null && p.minutes >= RANK_MIN_MINUTES).sort((a, b) => b.rating - a.rating).slice(0, 4);

  // ---- best line-up: the most used formation, with the best tournament rating that fits each position (models.lineups)
  const forms = formations.filter((r) => r.team_id === tm.team_id).sort((a, b) => b.matches - a.matches);
  const xi = lineup.filter((r) => r.team_id === tm.team_id);
  const byId = new Map(people.map((p) => [p.player_id, p]));
  let lineupBlock = "";
  if (xi.length) {
    const f = xi[0].formation, total = forms.reduce((s, r) => s + r.matches, 0);
    const n = forms.find((r) => r.formation === f)?.matches ?? 0;
    const lines = [...new Set(xi.map((r) => Math.floor(r.position_id / 10)))].sort((a, b) => b - a);  // attack on top
    const card = (r) => {
      const p = byId.get(r.player_id) || { name: "?" };
      const sc = r.rating != null ? signed(r.rating, 2) : "–";
      const tip = t("squadra.lineup_tip", { n: p.name, role: p.role ? t(`role.${p.role}`) : "", r: sc, m: num(p.minutes ?? 0) });
      return `<a class="xi" href="giocatori.html?p=${encodeURIComponent(r.player_id)}" title="${esc(tip)}" aria-label="${esc(tip)}">
        <span class="nm">${esc(p.name.split(" ").slice(1).join(" ") || p.name)}</span><span class="sc">${sc}</span></a>`;
    };
    const pitch = `<div class="pitch lineup" role="img" aria-label="${esc(t("squadra.lineup_aria", { f }))}">${lines.map((l) =>
      `<div class="line">${xi.filter((r) => Math.floor(r.position_id / 10) === l).sort((a, b) => a.position_id - b.position_id).map(card).join("")}</div>`).join("")}</div>`;
    const others = forms.filter((r) => r.formation !== f).map((r) => `${r.formation} (${r.matches})`).join(", ");
    lineupBlock = block(t("squadra.lineup_h"), t("squadra.lineup_note", { f, n, t: total }) + (others ? " " + t("squadra.lineup_others", { o: others }) : ""), pitch, "index.rating");
  }
  const roster = [...people].sort((a, b) => (ROLE_ORDER.indexOf(a.role) - ROLE_ORDER.indexOf(b.role)) || (a.number ?? 99) - (b.number ?? 99));
  const rosterTable = table(
    [{ label: "#" }, { label: t("common.player"), align: "l" }, { label: t("common.role"), align: "l" }, { label: t("common.born") },
     { label: t("common.height") }, { label: t("common.club"), align: "l" }, { label: t("common.minutes") },
     ...(playerXg.length ? [{ label: t("common.xg"), g: "concept.xg" }] : []), { label: t("common.rating"), g: "index.rating" },
     { label: t("common.score"), g: "index.score" }],
    roster.map((p) => [p.number ?? "", `<a href="giocatori.html?p=${encodeURIComponent(p.player_id)}">${esc(p.name)}</a>${p.gem ? ` <span class="gemtag">${esc(t("gems.gem_label"))}</span>` : ""}`,
      esc(p.role ? t(`role.${p.role}`) : ""), p.birth_year ?? "", p.height ? `${p.height}` : "",
      p.club ? `${flag(p.club_country)} ${esc(p.club)}` : esc(t("squadra.free")), num(p.minutes),
      ...(playerXg.length ? [p.minutes ? num(xgOf.get(p.player_id)?.xg ?? 0, 1) : ""] : []), p.rating != null ? signed(p.rating, 2) : "",
      signed(p.score, 2)]),
    { wide: true, rowClass: (_, i) => (roster[i].gem ? "gem" : "") });

  root.insertAdjacentHTML("beforeend", back + head + `<div class="wrap">${facts}</div>` +
    block(t("squadra.path"), "", `<div class="path">${path}</div>`) +
    block(t("squadra.where"), t("squadra.where_note"), `<div class="chart" id="c-where"></div>`) +
    block(t("squadra.style"), t("pizza.note_team"), family + (slices.length ? `<div class="chart" id="c-style"></div>${pizzaTable(slices)}` : ""), "concept.pizza") +
    block(t("squadra.strength"), "", strengthBlock, "concept.strength") +
    (xgBlock ? block(t("squadra.xg"), t("squadra.xg_note"), xgBlock, "concept.xg") : "") +
    lineupBlock +
    (best.length ? block(t("squadra.best"), "", `<div class="cards">${best.map((p) => playerCard(p, teams, { by: "rating" })).join("")}</div>`, "index.rating") : "") +
    block(t("squadra.roster"), "", rosterTable));

  if (whereRows.length) mount(root.querySelector("#c-where"), rankedBars(whereRows, { fmt: (x) => num(x) }));
  if (slices.length) mount(root.querySelector("#c-style"), pizza(slices, pizzaOpts(slices, tm.nm, "team")));
});

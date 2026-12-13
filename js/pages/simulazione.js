import { page } from "../shell.js";
import { load, optional } from "../data.js";
import { t } from "../i18n/index.js";
import { block, countryName, dataTable, esc, flag, num, pageHead } from "../ui.js";
import { KO, teamIndex, winner } from "../model.js";
import { podium } from "../outcome.js";
import { dumbbell, mount, raceLines, rankedBars } from "../charts.js";

const pc = (v) => `${num(100 * v, v > 0 && v < 0.1 ? 1 : 0)}%`;
const COUNT = { r32: 16, r16: 8, qf: 4, sf: 2, final: 1 };
const STAGE_KEYS = ["group", "r32", "r16", "qf", "sf", "final"];

/** Bracket skeleton (same layout as the Tabellone page); `cell(stage, drawOrder)` returns a box's inner HTML. */
function bracketHtml(cell, label) {
  const box = (stage, d) => `<div class="bm${stage === "final" ? " final" : ""}" data-k="${stage}-${d}">${cell(stage, d)}</div>`;
  const col = (stage, ds) => `<div class="bcol"><h4>${esc(t(`stage.${stage}`))}</h4>${ds.map((d) => box(stage, d)).join("")}</div>`;
  const range = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => a + i);
  const half = (stage, right) => { const n = COUNT[stage]; return right ? range(n / 2 + 1, n) : range(1, n / 2); };
  const center = `<div class="bcol"><h4>${esc(t("stage.final"))}</h4>${box("final", 1)}
    <h4 style="margin-top:18px">${esc(t("stage.third"))}</h4>${box("third", 1)}</div>`;
  return `<div class="bracket-scroll"><div class="bracket" role="group" aria-label="${esc(label)}">
    ${col("r32", half("r32"))}${col("r16", half("r16"))}${col("qf", half("qf"))}${col("sf", [1])}
    ${center}${col("sf", [2])}${col("qf", half("qf", true))}${col("r16", half("r16", true))}${col("r32", half("r32", true))}
  </div></div>`;
}

page("sim", async (root) => {
  const d = await load("teams", "squads", "matches");
  const [odds, slots, race, surprise, bracket] = await Promise.all([
    optional("sim_odds"), optional("sim_slots"), optional("sim_race"), optional("sim_surprise"), optional("bracket")]);
  const teams = teamIndex(d.teams, d.squads);
  const code = (id) => teams.get(id)?.code;
  const name = (id) => countryName(code(id));
  const team = (id) => (id ? `${flag(code(id))}<span class="n">${esc(name(id))}</span>` : `<span class="n">${esc(t("common.tbd"))}</span>`);

  const pod = podium(d.matches);  // after the final the page reads the forecasts in hindsight
  root.insertAdjacentHTML("beforeend", pageHead(t(pod ? "sim.h1_over" : "sim.h1"), t(pod ? "sim.dek_over" : "sim.dek")));
  if (!odds.length) {
    root.insertAdjacentHTML("beforeend", `<div class="wrap"><div class="empty"><p>${esc(t("sim.nodata"))}</p></div></div>`);
    return;
  }

  // real knockout matches by (stage, draw order)
  const order = new Map(bracket.map((b) => [b.match_id, b.draw_order]));
  const real = new Map();
  for (const m of d.matches) {
    if (m.stage === "group") continue;
    const k = m.stage === "third" ? 1 : order.get(m.match_id);
    if (k != null) real.set(`${m.stage}-${k}`, m);
  }
  const finalPlayed = real.get("final-1")?.status === "finished";
  const pens = `<div class="pens">${esc(t("common.pens"))}</div>`;
  const played = (m) => {
    const w = winner(m);  // null for a level match with no shoot-out stored: neither side is marked
    const row = (s) => `<div class="row ${!w ? "" : m[`${s}_id`] === w ? "w" : "l"}">${team(m[`${s}_id`])}<span class="g">${m[`${s}_goals`]}${
      m[`pens_${s}`] != null ? ` (${m[`pens_${s}`]})` : ""}</span></div>`;
    return row("home") + row("away");
  };

  // ---------- title odds ----------
  const today = odds.filter((o) => o.checkpoint === (pod ? "pre" : "today") && o.p_win > 0).sort((a, b) => b.p_win - a.p_win);
  // before kick-off every team had a chance: the chart keeps the top 16 and the champion, the table keeps everyone
  const shown = pod ? today.filter((o, i) => i < 16 || o.team_id === pod.champion) : today;
  const oddsRows = shown.map((o) => ({ label: name(o.team_id), value: 100 * o.p_win, hl: pod?.champion === o.team_id,
    tip: t("sim.tip_odds", { c: name(o.team_id), p: pc(o.p_win) }) }));
  const oddsTable = dataTable([{ label: t("common.team"), align: "l" }, ...KO.slice(1).map((s) => ({ label: t(`stage.${s}`) })),
    { label: t("sim.col_pwin"), g: "index.p_win" }],
  today.map((o) => [esc(name(o.team_id)), pc(o.p_r16), pc(o.p_qf), pc(o.p_sf), pc(o.p_final), pc(o.p_win)]));

  // ---------- probability bracket ----------
  const slotMap = new Map();
  for (const s of slots) {
    const k = `${s.stage}-${s.draw_order}`;
    if (!slotMap.has(k)) slotMap.set(k, { home: [], away: [] });
    slotMap.get(k)[s.side].push(s);
  }
  const shade = (share) => `background:color-mix(in srgb, var(--s1) ${Math.round(8 + 40 * share)}%, transparent)`;
  const probCell = (stage, dd) => {
    const m = real.get(`${stage}-${dd}`);
    if (m?.status === "finished") return played(m);
    const sides = slotMap.get(`${stage}-${dd}`);
    const side = (s) => {
      const known = m?.[`${s}_id`];
      if (known) return `<div class="row">${team(known)}</div>`;
      const top = (sides?.[s] ?? []).sort((a, b) => b.share - a.share).slice(0, 2);
      if (!top.length) return `<div class="row">${team(null)}</div>`;
      return top.map((c, i) => `<div class="row cand${i ? " second" : ""}" style="${shade(c.share)}">${team(c.team_id)}<span class="g">${pc(c.share)}</span></div>`).join("");
    };
    return `${side("home")}<div class="vs-rule"></div>${side("away")}`;
  };

  // ---------- page ----------
  root.insertAdjacentHTML("beforeend",
    block(t(pod ? "sim.odds_h_over" : "sim.odds_h"), pod ? t("sim.odds_note_over", { c: name(pod.champion) }) : t("sim.odds_note"),
      `<div class="chart" id="c-odds"></div>${oddsTable}`, "index.p_win") +
    (pod ? "" : block(t("sim.bracket_h"), t("sim.bracket_note"), bracketHtml(probCell, t("sim.bracket_h")), "concept.simulation")) +
    block(t("sim.play_h"), t(pod ? "sim.play_note_over" : "sim.play_note"), `<div class="play-ctl">
        ${finalPlayed ? "" : `<button type="button" class="btn" data-mode="today">${esc(t("sim.play_today"))}</button>`}
        <button type="button" class="btn" data-mode="start">${esc(t("sim.play_start"))}</button>
        <p class="note" id="play-note" aria-live="polite"></p></div>
      <div id="play-board" hidden></div><p class="champ" id="play-champ" aria-live="polite"></p>`) +
    block(t("sim.race_h"), t(pod ? "sim.race_note_over" : "sim.race_note"), `<div class="chart" id="c-race"></div><div id="t-race"></div>`, "concept.posterior") +
    block(t("sim.surprise_h"), t(pod ? "sim.surprise_note_over" : "sim.surprise_note"), `<div class="grid surprises">
        <div><h3>${esc(t("sim.surprise_up"))}</h3><div class="chart" id="c-up"></div></div>
        <div><h3>${esc(t("sim.surprise_down"))}</h3><div class="chart" id="c-down"></div></div></div><div id="t-sur"></div>`, "index.expected_stage"));

  if (oddsRows.length) mount(root.querySelector("#c-odds"), rankedBars(oddsRows, { fmt: (x) => `${num(x, x < 10 ? 1 : 0)}%` }));

  // ---------- play the tournament ----------
  let samples = null;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const board = root.querySelector("#play-board"), note = root.querySelector("#play-note"), champ = root.querySelector("#play-champ");
  let run = 0;
  const play = async (mode) => {
    const my = ++run;
    if (!samples) {
      note.textContent = t("sim.play_loading");
      samples = await optional("sim_samples", null);
    }
    const pool = samples?.[mode] ?? [];
    if (!pool.length) { note.textContent = t("sim.play_none"); return; }
    note.textContent = t(mode === "start" ? "sim.play_start_note" : "sim.play_today_note");
    const ids = samples.teams;
    const pick = pool[Math.floor(Math.random() * pool.length)];
    const sim = new Map(pick.filter((e) => e[0] !== "group").map(([s, k, h, a, hg, ag, w]) => [`${s}-${k}`, {
      home_id: ids[h], away_id: ids[a], home_goals: hg, away_goals: ag, win: ids[w] }]));
    const result = (stage, dd) => {
      const k = `${stage}-${dd}`;
      const m = mode === "today" && real.get(k)?.status === "finished" ? real.get(k) : null;
      if (m) return played(m);
      const s = sim.get(k);
      if (!s) return `<div class="row">${team(null)}</div><div class="row">${team(null)}</div>`;
      const row = (x) => `<div class="row ${s[`${x}_id`] === s.win ? "w" : "l"}">${team(s[`${x}_id`])}<span class="g">${s[`${x}_goals`]}</span></div>`;
      return row("home") + row("away") + (s.home_goals === s.away_goals ? pens : "");
    };
    board.innerHTML = bracketHtml(() => `<div class="row">&nbsp;</div><div class="row">&nbsp;</div>`, t("sim.play_h"));
    board.hidden = false;
    champ.textContent = "";
    root.querySelectorAll(".play-ctl .btn").forEach((b) => { b.textContent = t(`sim.play_${b.dataset.mode}`); });
    for (const stage of [...KO.slice(0, -1), "third", "final"]) {
      for (const el of board.querySelectorAll(`[data-k^="${stage}-"]`)) el.innerHTML = result(stage, +el.dataset.k.split("-")[1]);
      if (!reduce) await new Promise((r) => setTimeout(r, 400));
      if (my !== run) return;  // a newer run started
    }
    const fin = mode === "today" && finalPlayed ? real.get("final-1") : sim.get("final-1");
    const w = fin?.win ?? (fin && winner(fin));
    if (w) champ.innerHTML = `${flag(code(w), "lg")} ${esc(t("sim.play_champion", { c: name(w) }))}`;
    const b = root.querySelector(`.play-ctl .btn[data-mode="${mode}"]`);
    if (b) b.textContent = `${t(`sim.play_${mode}`)}: ${t("sim.play_again").toLowerCase()}`;
  };
  root.querySelectorAll(".play-ctl .btn").forEach((b) => b.addEventListener("click", () => play(b.dataset.mode)));

  // ---------- title race ----------
  const cps = [...new Map(race.map((r) => [r.checkpoint, r])).values()].sort((a, b) => a.cutoff_utc.localeCompare(b.cutoff_utc));
  if (cps.length > 1) {
    const labels = cps.map((c) => t(c.label_key));
    const byTeam = new Map();
    for (const r of race) {
      if (!byTeam.has(r.team_id)) byTeam.set(r.team_id, new Map());
      byTeam.get(r.team_id).set(r.checkpoint, r.p_win);
    }
    const last = cps[cps.length - 1].checkpoint;
    const all = [...byTeam].map(([id, m]) => ({ id, label: name(id), latest: m.get(last) ?? 0, peak: Math.max(...m.values()),
      points: cps.map((c, i) => ({ x: labels[i], y: m.get(c.checkpoint) ?? 0 })) }));
    const top = pod ? [pod.champion, pod.runnerUp, pod.third].map((id) => all.find((s) => s.id === id)).filter(Boolean)
      : [...all].sort((a, b) => b.latest - a.latest).slice(0, 3);
    const next = all.filter((s) => !top.includes(s)).sort((a, b) => b.peak - a.peak).slice(0, 5);
    const series = all.filter((s) => s.peak >= 0.005).map((s) => ({ ...s,
      tier: top.includes(s) ? top.indexOf(s) : next.includes(s) ? "hl" : "ctx" }));
    mount(root.querySelector("#c-race"), raceLines(series, labels, { fmt: pc }));
    root.querySelector("#t-race").innerHTML = dataTable([{ label: t("common.team"), align: "l" }, ...labels.map((l) => ({ label: l }))],
      [...top, ...next].map((s) => [esc(s.label), ...s.points.map((p) => pc(p.y))]));
  }

  // ---------- surprises ----------
  if (surprise.length) {
    const stageName = (i) => (i >= 6 ? t("sim.champion") : t(`stage.${STAGE_KEYS[i]}`));
    const ticks = [0, 1, 2, 3, 4, 5, 6].map(stageName);
    const rows = surprise.map((s) => ({ ...s, diff: s.reached_stage - s.expected_stage, label: name(s.team_id) }));
    const mk = (s, kind) => ({ label: s.label, expected: s.expected_stage, reached: s.reached_stage, alive: s.alive, kind,
      tip: t("sim.tip_surprise", { c: s.label, e: num(s.expected_stage, 1), r: stageName(s.reached_stage) }) });
    const up = rows.filter((r) => r.diff > 0).sort((a, b) => b.diff - a.diff).slice(0, 6).map((r) => mk(r, "up"));
    const down = rows.filter((r) => r.diff < 0).sort((a, b) => a.diff - b.diff).slice(0, 6).map((r) => mk(r, "down"));
    if (up.length) mount(root.querySelector("#c-up"), dumbbell(up, ticks));
    if (down.length) mount(root.querySelector("#c-down"), dumbbell(down, ticks));
    root.querySelector("#t-sur").innerHTML = dataTable([{ label: t("common.team"), align: "l" },
      { label: t("sim.col_expected"), g: "index.expected_stage" }, { label: t("sim.col_reached") }, { label: t(pod ? "sim.champion" : "common.alive") }],
    [...up, ...down].map((r) => [esc(r.label), num(r.expected, 1), esc(stageName(r.reached)), r.alive ? "✓" : ""]));
  }
});

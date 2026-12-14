import { page } from "../shell.js";
import { load, optional } from "../data.js";
import { lang, t } from "../i18n/index.js";
import { block, esc, flag, gTitle, gi, num, pct, signed, stats, table, teamLabel } from "../ui.js";
import { PIZZA_MIN_MINUTES, ROLE_ORDER, familyNames, playerIndex, playerPercentiles, postIndex, teamIndex } from "../model.js";
import { intervalDots, mount, pizza, rankedBars } from "../charts.js";
import { pizzaOpts, pizzaTable, toSlices } from "./common.js";
import { TEAM_MIN_MINUTES, roleLeaders } from "../outcome.js";
import { shareBlock, shareMap, similarBlock, splitBlock, splitRows, summary } from "./scout.js";
import { isWatched, onWatchChange, toggleWatch, watched } from "../watchlist.js";

const LIMIT = 150;

page("giocatori", async (root) => {
  const d = await load("teams", "squads", "players");
  const [perf, gems, obs, post, xgRows, splits, share, similar, meta, style, styleMap, ratings] = await Promise.all([
    optional("player_performance"), optional("hidden_gems"), optional("player_obscurity"), optional("player_metric_post"),
    optional("player_xg"), optional("player_splits"), optional("player_share"), optional("player_similar"), optional("meta", {}),
    optional("team_style"), optional("team_style_map"), optional("player_rating")]);
  const xgOf = new Map(xgRows.map((r) => [r.player_id, r]));
  const { names: familyName } = familyNames(style, styleMap);
  const familyOf = new Map(styleMap.map((r) => [r.team_id, r.cluster]));
  const teams = teamIndex(d.teams, d.squads);
  const people = playerIndex({ players: d.players, player_performance: perf, hidden_gems: gems, player_obscurity: obs, player_rating: ratings });
  const byId = new Map(people.map((p) => [p.player_id, p]));
  const pid = new URLSearchParams(location.search).get("p");

  root.insertAdjacentHTML("beforeend", `<header class="head wrap"><h1>${esc(t("giocatori.h1"))}</h1><p class="dek">${esc(t("giocatori.dek"))}</p></header>`);

  // ---------- profile ----------
  const p = pid && byId.get(pid);
  if (p) {
    const tm = teams.get(p.team_id) || {};
    const rolePeers = new Set(people.filter((x) => x.role === p.role).map((x) => x.player_id));
    const mine = post.filter((r) => r.player_id === p.player_id);
    const roleMean = (metric) => {
      const v = post.filter((r) => r.metric === metric && rolePeers.has(r.player_id)).map((r) => r.mean_p90);
      return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
    };
    const rows = mine.map((r) => {
      const m = roleMean(r.metric);
      if (!m) return null;
      const title = gTitle(`metric.${r.metric}`, r.metric);
      return { label: title, value: (100 * r.mean_p90) / m, lo: (100 * r.lo90) / m, hi: (100 * r.hi90) / m, emph: false,
        tip: t("giocatori.tip_metric", { m: title, v: num(r.mean_p90, 2), avg: num(m, 2) }) };
    }).filter(Boolean).sort((a, b) => b.value - a.value);
    const o = p.obsc || {};
    const obsRows = ["nation", "club", "media"].filter((k) => o[k] != null)
      .map((k) => ({ label: gTitle(`component.${k}`, k), value: o[k] }));
    // what happened on the pitch first, then our estimates
    const facts = stats([
      [num(p.minutes), t("common.minutes"), "concept.minutes"],
      [num(p.goals ?? 0), t("common.goals")],
      [num(p.assists ?? 0), t("common.assists")],
      [num(p.yellow_cards ?? 0), t("common.yellow_cards")],
      [num(p.red_cards ?? 0), t("common.red_cards")],
      ...(xgRows.length ? [[num(xgOf.get(p.player_id)?.xg ?? 0, 2), t("common.xg"), "concept.xg"]] : []),
    ]) + stats([
      ...(p.rating != null ? [[signed(p.rating, 2), t("common.rating"), "index.rating"]] : []),
      [signed(p.score, 2), t("common.score"), "index.score"],
      [pct(p.p_top20), t("common.p_top20"), "index.p_top20"],
      [p.obscurity != null ? num(p.obscurity, 2) : "–", t("common.obscurity"), "index.obscurity"],
      ...(xgRows.length ? [[num(xgOf.get(p.player_id)?.xg_per90 ?? (p.minutes ? 0 : null), 2), t("common.xg_per90"), "concept.xg"]] : []),
    ]);
    const px = xgOf.get(p.player_id);
    const xgNote = px ? `<p class="note">${esc(t("giocatori.xg_note", { g: num(px.goals), x: num(px.xg, 2), s: num(px.shots) }))}</p>` : "";
    const byPost = postIndex(post);
    const slices = toSlices(playerPercentiles(p, people, byPost));
    const rivals = people.filter((x) => x.role === p.role && x.player_id !== p.player_id && x.minutes >= PIZZA_MIN_MINUTES && byPost.has(x.player_id))
      .sort((a, b) => a.name.localeCompare(b.name, lang()));
    const cmpOpts = rivals.map((x) => `<option value="${esc(x.player_id)}">${esc(x.name)} (${esc(teams.get(x.team_id)?.nm ?? "")})</option>`).join("");
    const sRows = splitRows(p.player_id, splits, meta.role_metrics?.[p.role] ?? []);
    const sh = shareMap(p.player_id, share);
    const fam = familyOf.get(p.team_id);
    const sub = [tm.nm, p.role ? t(`role.${p.role}`) : null, p.birth_year, p.height ? `${p.height} ${t("common.cm")}` : null].filter(Boolean).join(", ");
    root.insertAdjacentHTML("beforeend", `<section class="block wrap profile"><div class="tc-head">${flag(tm.code, "xl")}<div>
        <h2 style="margin:0">${esc(p.name)}${p.gem ? ` <span class="gemtag">${esc(t("gems.gem_label"))}</span>` : ""}</h2>
        <p class="lede">${esc(sub)}${p.club ? `<br>${flag(p.club_country)} ${esc(p.club)}` : ""}${
          fam != null ? `<br>${esc(t("squadra.family"))}: ${esc(familyName.get(fam) ?? "")}` : ""}</p></div>
        <div class="actions no-print"><button type="button" class="btn follow" id="b-follow" aria-pressed="false">${esc(t("watch.follow"))}</button>
          <button type="button" class="btn export" id="b-export">${esc(t("scout.export"))}</button>
          <a class="watch-link" id="a-watch" href="osservati.html"></a></div></div>${facts}${xgNote}
      ${summary(p, slices, sRows, sh)}
      ${slices.length ? `<h3>${esc(t("pizza.h_player"))}${gi("concept.pizza")}</h3>
        <p class="note">${esc(t("pizza.note_player", { role: t(`role_pl.${p.role}`), m: PIZZA_MIN_MINUTES }))}</p>
        ${p.minutes < PIZZA_MIN_MINUTES ? `<p class="note warn">${esc(t("pizza.few_minutes", { m: PIZZA_MIN_MINUTES }))}</p>` : ""}
        <div class="controls"><label>${esc(t("pizza.compare"))} <select id="f-cmp"><option value="">${esc(t("pizza.compare_none"))}</option>${cmpOpts}</select></label></div>
        <div class="chart" id="c-pizza"></div><div id="t-pizza"></div>` : ""}
      ${splitBlock(sRows)}
      ${shareBlock(sh)}
      ${similarBlock(p.player_id, similar, byId, teams)}
      ${rows.length ? `<div class="no-print"><h3>${esc(t("pizza.detail"))}: ${esc(t("giocatori.metric").toLowerCase())}${gi("concept.index100")}</h3><p class="note">${esc(t("giocatori.profile_note"))}</p><div class="chart" id="c-prof"></div></div>` : ""}
      ${obsRows.length ? `<h3>${esc(t("common.obscurity"))}${gi("index.obscurity")}</h3><div class="chart" id="c-obs"></div>` : ""}
    </section>`);
    const drawPizza = (otherId) => {
      const o = otherId && byId.get(otherId);
      const cmp = o ? Object.assign(toSlices(playerPercentiles(o, people, byPost)), { name: o.name }) : null;
      const el = root.querySelector("#c-pizza"), fresh = el.cloneNode(false);
      el.replaceWith(fresh);
      mount(fresh, pizza(slices, pizzaOpts(slices, p.name, "player", { compare: cmp })));
      root.querySelector("#t-pizza").innerHTML = pizzaTable(slices, cmp ? { name: o.name, slices: cmp } : null);
    };
    if (slices.length) {
      drawPizza("");
      root.querySelector("#f-cmp").addEventListener("input", (e) => drawPizza(e.target.value));
    }
    root.querySelectorAll("[data-cmp]").forEach((b) => b.addEventListener("click", () => {
      const sel = root.querySelector("#f-cmp");
      if (!sel) return;
      if (![...sel.options].some((o) => o.value === b.dataset.cmp)) sel.insertAdjacentHTML("beforeend",
        `<option value="${esc(b.dataset.cmp)}">${esc(byId.get(b.dataset.cmp)?.name ?? "")}</option>`);
      sel.value = b.dataset.cmp;
      drawPizza(sel.value);
      root.querySelector("#c-pizza").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center" });
    }));
    const follow = root.querySelector("#b-follow"), watchLink = root.querySelector("#a-watch");
    const syncFollow = () => {
      follow.setAttribute("aria-pressed", String(isWatched(p.player_id)));
      watchLink.textContent = t("watch.list_link", { n: watched().length });
    };
    follow.addEventListener("click", () => {
      if (toggleWatch(p.player_id) == null) watchLink.textContent = t("watch.no_storage");
      else syncFollow();
    });
    onWatchChange(syncFollow);
    syncFollow();
    root.querySelector("#b-export").addEventListener("click", () => {
      document.body.classList.add("print-sheet");
      window.print();
    });
    window.addEventListener("afterprint", () => document.body.classList.remove("print-sheet"));
    if (rows.length) mount(root.querySelector("#c-prof"), intervalDots(rows, { zero: false, ref: 100 }));
    if (obsRows.length) mount(root.querySelector("#c-obs"), rankedBars(obsRows, { fmt: (x) => num(x, 2) }));
  }

  // ---------- best five per role, full ranking on request (the home's team of the tournament links here) ----------
  if (!p) {
    const TOP = 5;
    const lead = roleLeaders(people, Infinity);
    const cols = [{ label: "#" }, { label: t("common.player"), align: "l" }, { label: t("common.team"), align: "l" },
      { label: t("common.rating"), g: "index.rating" }, { label: t("common.score"), g: "index.score" }];
    const roleCard = ([role, ps]) => `<div class="rank-wrap"><h3>${esc(t(`role_pl.${role}`))}</h3>${table(cols,
      ps.map((x, i) => [i + 1, `<a href="?p=${encodeURIComponent(x.player_id)}">${esc(x.name)}</a>${x.gem ? ` <span class="gemtag">${esc(t("common.gem"))}</span>` : ""}`,
        teamLabel(teams.get(x.team_id)?.code), signed(x.rating, 2), signed(x.score, 2)]),
      { rowClass: (_, i) => (i >= TOP ? "more" : "") })}${ps.length > TOP
      ? `<button type="button" class="btn more-btn" aria-expanded="false" data-n="${ps.length}">${esc(t("giocatori.roles_all", { n: ps.length }))}</button>` : ""}</div>`;
    root.insertAdjacentHTML("beforeend", `<div id="ruoli">${block(t("giocatori.roles_h"), t("giocatori.roles_note", { m: TEAM_MIN_MINUTES }),
      `<div class="roles">${[...lead].filter(([, ps]) => ps.length).map(roleCard).join("")}</div>`)}</div>`);
    root.querySelectorAll("#ruoli .more-btn").forEach((b) => b.addEventListener("click", () => {
      const open = b.getAttribute("aria-expanded") !== "true";
      b.setAttribute("aria-expanded", String(open));
      b.closest(".rank-wrap").classList.toggle("open", open);
      b.textContent = open ? t("giocatori.roles_less", { k: TOP }) : t("giocatori.roles_all", { n: b.dataset.n });
    }));
    if (location.hash === "#ruoli") root.querySelector("#ruoli").scrollIntoView();  // the block did not exist when the page loaded
  }

  // ---------- list ----------
  const teamOpts = [...teams.values()].filter((x) => x.code).sort((a, b) => a.nm.localeCompare(b.nm, lang()))
    .map((x) => `<option value="${x.team_id}">${esc(x.nm)}</option>`).join("");
  const famOpts = [...familyName].sort((a, b) => a[1].localeCompare(b[1], lang()))
    .map(([c, n]) => `<option value="${c}">${esc(n)}</option>`).join("");
  const roleOpts = ROLE_ORDER.map((r) => `<option value="${r}">${esc(t(`role.${r}`))}</option>`).join("");
  root.insertAdjacentHTML("beforeend", block(t("giocatori.pick"), "", `
    <div class="controls">
      <label>${esc(t("common.search"))} <input type="search" id="f-q" autocomplete="off"></label>
      <label>${esc(t("common.team"))} <select id="f-team"><option value="">${esc(t("common.all_f"))}</option>${teamOpts}</select></label>
      <label>${esc(t("common.role"))} <select id="f-role"><option value="">${esc(t("common.all"))}</option>${roleOpts}</select></label>
      ${famOpts ? `<label>${esc(t("scout.f_family"))} <select id="f-fam"><option value="">${esc(t("common.all"))}</option>${famOpts}</select></label>` : ""}
      <label>${esc(t("common.min_minutes"))} <select id="f-min">${[0, 90, 180, 270].map((m) => `<option${m === 90 ? " selected" : ""}>${m}</option>`).join("")}</select></label>
    </div><p class="note" id="f-count" aria-live="polite"></p><div id="f-list"></div>`));

  const $ = (id) => root.querySelector(id);
  // cards as small coloured chips, with the count spelled out for screen readers and in the tooltip
  const cardsCell = (x) => {
    const y = x.yellow_cards ?? 0, r = x.red_cards ?? 0;
    if (!y && !r) return "–";
    const label = esc(t("common.cards_cell", { y, r }));
    return `<span class="bookings" title="${label}" aria-label="${label}">${y ? `<span class="booking y" aria-hidden="true">${y}</span>` : ""}${
      r ? `<span class="booking r" aria-hidden="true">${r}</span>` : ""}</span>`;
  };
  const norm = (s) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  const draw = () => {
    const q = norm($("#f-q").value.trim()), team = $("#f-team").value, role = $("#f-role").value, min = +$("#f-min").value;
    const fam = $("#f-fam")?.value ?? "";
    const list = people.filter((x) => (!q || norm(x.name).includes(q)) && (!team || x.team_id === team) && (!role || x.role === role)
      && (!fam || String(familyOf.get(x.team_id)) === fam) && x.minutes >= min)
      .sort((a, b) => (b.score ?? -99) - (a.score ?? -99));
    $("#f-count").textContent = t("giocatori.count", { n: list.length }) + (list.length > LIMIT ? ` ${t("giocatori.first_n", { n: LIMIT })}` : "");
    $("#f-list").innerHTML = table(
      [{ label: t("common.player"), align: "l" }, { label: t("common.team"), align: "l" }, { label: t("common.role"), align: "l" },
       { label: t("common.born") }, { label: t("common.minutes") }, { label: t("common.goals") }, { label: t("common.assists") },
       { label: t("common.cards") }, ...(xgRows.length ? [{ label: t("common.xg"), g: "concept.xg" }] : []),
       { label: t("common.score"), g: "index.score" },
       { label: t("common.p_top20"), g: "index.p_top20" }, { label: t("common.obscurity"), g: "index.obscurity" }],
      list.slice(0, LIMIT).map((x) => [`<a href="?p=${encodeURIComponent(x.player_id)}">${esc(x.name)}</a>${x.gem ? ` <span class="gemtag">${esc(t("common.gem"))}</span>` : ""}`,
        teamLabel(teams.get(x.team_id)?.code), esc(x.role ? t(`role.${x.role}`) : ""), x.birth_year ?? "", num(x.minutes),
        num(x.goals ?? 0), num(x.assists ?? 0), cardsCell(x),
        ...(xgRows.length ? [num(xgOf.get(x.player_id)?.xg ?? 0, 1)] : []), signed(x.score, 2), pct(x.p_top20), x.obscurity != null ? num(x.obscurity, 2) : "–"]),
      { wide: true, rowClass: (_, i) => (list[i].gem ? "gem" : "") });
  };
  root.querySelectorAll(".controls input, .controls select").forEach((el) => el.addEventListener("input", draw));
  draw();
});

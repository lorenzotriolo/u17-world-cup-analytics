import { page } from "../shell.js";
import { load } from "../data.js";
import { lang, t } from "../i18n/index.js";
import { block, countryName, dataTable, esc, num, pageHead, stats, teamLabel } from "../ui.js";
import { mount, rankedBars, splitBars } from "../charts.js";

page("dove", async (root) => {
  const d = await load("squads", "clubs_by_country", "players");
  const total = d.squads.reduce((s, x) => s + x.n, 0);
  const abroad = d.squads.reduce((s, x) => s + x.abroad, 0);
  const free = d.squads.reduce((s, x) => s + (x.free_agents ?? 0), 0);
  const hosts = new Map();
  for (const r of d.clubs_by_country) {
    const h = hosts.get(r.club_country) || { c: r.club_country, home: 0, foreign: 0 };
    if (r.club_country === r.team_code) h.home += r.n; else h.foreign += r.n;
    hosts.set(r.club_country, h);
  }
  const hostList = [...hosts.values()].sort((a, b) => b.home + b.foreign - (a.home + a.foreign));
  const top = hostList.slice(0, 15).map((r) => ({ label: countryName(r.c), a: r.home, b: r.foreign,
    tip: t("dove.tip_host", { c: countryName(r.c), n: r.home + r.foreign, f: r.foreign }) }));
  const sel = hostList.find((r) => r.c === "ITA") ? "ITA" : hostList[0]?.c;

  const byTeam = [...d.squads].sort((a, b) => b.abroad / b.n - a.abroad / a.n).map((s) => ({
    label: countryName(s.team_code), a: s.n - s.abroad - (s.free_agents ?? 0), b: s.abroad,
    tip: t("dove.tip_team", { c: countryName(s.team_code), a: s.abroad, n: s.n }) }));

  root.insertAdjacentHTML("beforeend", pageHead(t("dove.h1"), t("dove.dek")) +
    `<div class="wrap">${stats([
      [num(abroad), t("dove.stat_abroad")], [num(total - abroad - free), t("dove.stat_home")],
      [num(hostList.length), t("dove.stat_countries")], [num(free), t("dove.stat_free")],
    ])}</div>` +
    block(t("dove.hosts"), t("dove.hosts_note"), `<div class="chart" id="c-hosts"></div>
      <div class="legend"><span><i style="background:var(--s1)"></i>${esc(t("dove.home"))}</span><span><i style="background:var(--s2)"></i>${esc(t("dove.foreign"))}</span></div>` +
      dataTable([{ label: t("dove.col_country"), align: "l" }, { label: t("dove.home") }, { label: t("dove.foreign") }],
        hostList.map((r) => [teamLabel(r.c, { link: false }), r.home, r.foreign]))) +
    block(t("dove.in_country", { c: "…" }), "", `<div class="controls"><label>${esc(t("dove.country"))}
      <select id="f-c">${[...hostList].sort((a, b) => countryName(a.c).localeCompare(countryName(b.c), lang()))
        .map((r) => `<option value="${r.c}"${r.c === sel ? " selected" : ""}>${esc(countryName(r.c))} (${r.home + r.foreign})</option>`).join("")}</select></label></div>
      <p class="lede" id="c-note"></p><div class="chart" id="c-country"></div><div id="c-list"></div>`) +
    block(t("dove.by_team"), t("dove.by_team_note"), `<div class="chart" id="c-team"></div>
      <div class="legend"><span><i style="background:var(--s1)"></i>${esc(t("dove.at_home"))}</span><span><i style="background:var(--s2)"></i>${esc(t("dove.abroad"))}</span></div>`));

  mount(root.querySelector("#c-hosts"), splitBars(top, { aLabel: t("dove.home"), bLabel: t("dove.foreign") }));
  mount(root.querySelector("#c-team"), splitBars(byTeam, { aLabel: t("dove.at_home"), bLabel: t("dove.abroad") }));

  const sec = root.querySelector("#c-country").closest("section");
  const drawCountry = (c) => {
    const name = countryName(c);
    const rows = d.clubs_by_country.filter((r) => r.club_country === c).sort((a, b) => b.n - a.n);
    const n = rows.reduce((s, r) => s + r.n, 0), f = rows.filter((r) => r.team_code !== c).reduce((s, r) => s + r.n, 0);
    sec.querySelector("h2").textContent = t("dove.in_country", { c: name });
    sec.querySelector("#c-note").textContent = t("dove.in_country_note", { n, c: name, f });
    const el = sec.querySelector("#c-country");
    el.replaceChildren();
    const fresh = el.cloneNode(false);
    el.replaceWith(fresh);
    mount(fresh, rankedBars(rows.map((r) => ({ label: countryName(r.team_code), value: r.n, hl: r.team_code === c })), { fmt: (x) => num(x) }));
    const people = d.players.filter((p) => p.club_country === c).sort((a, b) => (a.club ?? "").localeCompare(b.club ?? "", lang()));
    sec.querySelector("#c-list").innerHTML = dataTable(
      [{ label: t("common.player"), align: "l" }, { label: t("common.team"), align: "l" }, { label: t("common.club"), align: "l" }],
      people.map((p) => [`<a href="giocatori.html?p=${encodeURIComponent(p.player_id)}">${esc(p.name)}</a>`, teamLabel(p.team_code), esc(p.club ?? "")]));
  };
  sec.querySelector("#f-c").addEventListener("input", (e) => drawCountry(e.target.value));
  if (sel) drawCountry(sel);
});

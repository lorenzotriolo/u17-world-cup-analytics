import { page } from "../shell.js";
import { load, optional } from "../data.js";
import { t } from "../i18n/index.js";
import { block, countryName, esc, num, pct, signed, table, teamLabel } from "../ui.js";
import { RANK_MIN_MINUTES, playerIndex, teamIndex } from "../model.js";
import { downloadCsv, onWatchChange, toCsv, toggleWatch, watched } from "../watchlist.js";

page("osservati", async (root) => {
  const d = await load("teams", "squads", "players");
  const [perf, gems, obs] = await Promise.all([optional("player_performance"), optional("hidden_gems"), optional("player_obscurity")]);
  const teams = teamIndex(d.teams, d.squads);
  const people = playerIndex({ players: d.players, player_performance: perf, hidden_gems: gems, player_obscurity: obs });
  const byId = new Map(people.map((p) => [p.player_id, p]));

  root.insertAdjacentHTML("beforeend", `<header class="head wrap"><h1>${esc(t("watch.h1"))}</h1><p class="dek">${esc(t("watch.dek"))}</p></header>`);
  root.insertAdjacentHTML("beforeend", block(t("watch.h_list"), t("watch.local_note"),
    `<div class="controls"><button type="button" class="btn" id="w-csv">${esc(t("watch.export_csv"))}</button></div>
     <p class="note" id="w-count" aria-live="polite"></p><div id="w-list"></div>`));
  const $ = (s) => root.querySelector(s);

  // Players with at least one full match first, by score; the rest after them, by minutes.
  const ranked = (x) => x.minutes >= RANK_MIN_MINUTES && x.score != null;
  const current = () => watched().map((id) => byId.get(id)).filter(Boolean)
    .sort((a, b) => ranked(b) - ranked(a) || (ranked(a) ? b.score - a.score : b.minutes - a.minutes));

  const draw = () => {
    const ids = watched(), list = current(), gone = ids.length - list.length;
    $("#w-csv").disabled = !list.length;
    $("#w-count").textContent = [list.length ? t("watch.count", { n: list.length }) : "",
      gone ? t("watch.missing", { n: gone }) : ""].filter(Boolean).join(" ");
    if (!list.length) {
      $("#w-list").innerHTML = `<div class="empty"><p>${esc(t("watch.empty"))}</p>
        <p><a href="giocatori.html">${esc(t("watch.empty_link"))}</a></p></div>`;
      return;
    }
    const few = list.some((x) => !ranked(x));
    $("#w-list").innerHTML = table(
      [{ label: t("common.player"), align: "l" }, { label: t("common.team"), align: "l" }, { label: t("common.role"), align: "l" },
       { label: t("common.minutes"), g: "concept.minutes" }, { label: t("common.score"), g: "index.score" },
       { label: t("common.p_top20"), g: "index.p_top20" }, { label: t("common.obscurity"), g: "index.obscurity" },
       { label: t("watch.col_action"), align: "l" }],
      list.map((x) => [`<a href="giocatori.html?p=${encodeURIComponent(x.player_id)}">${esc(x.name)}</a>`,
        teamLabel(teams.get(x.team_id)?.code), esc(x.role ? t(`role.${x.role}`) : ""),
        `${num(x.minutes)}${ranked(x) ? "" : "*"}`, signed(x.score, 2), pct(x.p_top20), x.obscurity != null ? num(x.obscurity, 2) : "–",
        `<button type="button" class="linkish unwatch" data-id="${esc(x.player_id)}" aria-label="${esc(t("watch.remove_aria", { name: x.name }))}">${esc(t("watch.remove"))}</button>`]),
      { wide: true }) + (few ? `<p class="note">* ${esc(t("watch.few", { m: RANK_MIN_MINUTES }))}</p>` : "");
  };

  $("#w-list").addEventListener("click", (e) => {
    const b = e.target.closest(".unwatch");
    if (!b) return;
    const rows = [...$("#w-list").querySelectorAll(".unwatch")], i = rows.indexOf(b);
    toggleWatch(b.dataset.id);
    draw();
    // Keep keyboard focus in the table: the next row's button, else the previous one, else the export button.
    const left = [...$("#w-list").querySelectorAll(".unwatch")];
    (left[Math.min(i, left.length - 1)] ?? $("#w-list a") ?? $("#w-csv")).focus();
  });

  $("#w-csv").addEventListener("click", () => {
    const head = [t("common.player"), t("common.team"), t("common.role"), t("common.minutes"), t("common.score"),
      t("common.p_top20"), t("common.obscurity")];
    const fix = (x, n) => (x == null || Number.isNaN(x) ? "" : Number(x.toFixed(n)));  // numbers: no formula guard
    const rows = current().map((x) => {
      const code = teams.get(x.team_id)?.code;
      return [x.name, code ? countryName(code) : "", x.role ? t(`role.${x.role}`) : "", x.minutes ?? "",
        fix(x.score, 3), fix(x.p_top20, 3), fix(x.obscurity, 3)];
    });
    downloadCsv(`${t("watch.csv_file")}.csv`, toCsv([head, ...rows]));
  });

  onWatchChange(draw);
  draw();
});

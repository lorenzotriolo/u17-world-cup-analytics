import { page } from "../shell.js";
import { load } from "../data.js";
import { lang, t } from "../i18n/index.js";
import { esc, num, pageHead } from "../ui.js";
import { teamIndex, teamStatus } from "../model.js";
import { placeOf, podium } from "../outcome.js";

page("squadre", async (root) => {
  const d = await load("teams", "squads", "matches", "team_strength_bayes");
  const teams = teamIndex(d.teams, d.squads);
  const status = teamStatus(d.matches, d.teams);
  const pod = podium(d.matches);
  const strength = new Map(d.team_strength_bayes.map((s) => [s.team_id, s.overall]));
  const list = [...teams.values()].filter((x) => x.code);

  const sorters = {
    name: (a, b) => a.nm.localeCompare(b.nm, lang()),
    strength: (a, b) => (strength.get(b.team_id) ?? -9) - (strength.get(a.team_id) ?? -9),
    age: (a, b) => (a.avg_age ?? 99) - (b.avg_age ?? 99),
    abroad: (a, b) => b.abroad - a.abroad,
  };

  root.insertAdjacentHTML("beforeend", pageHead(t("squadre.h1"), t("squadre.dek")) + `<div class="wrap">
    <div class="controls"><span class="seg" role="group" aria-label="${esc(t("squadre.sort"))}">
      ${Object.keys(sorters).map((k, i) => `<button type="button" data-k="${k}" aria-pressed="${i === 0}">${esc(t(`squadre.sort_${k}`))}</button>`).join("")}
    </span></div><div class="tiles" id="tiles"></div></div>`);

  const draw = (k) => {
    root.querySelector("#tiles").innerHTML = [...list].sort(sorters[k]).map((x) => {
      const st = status.get(x.team_id), place = placeOf(pod, x.team_id);
      const chip = place ? t(`common.place_${place}`) : st?.alive ? t("common.alive") : t(`stage.${st?.reached ?? "group"}`);
      return `<a class="tile${st?.alive ? "" : " out"}" href="squadra.html?t=${x.code}">
        <img class="flag lg" src="vendor/flags/${x.iso2}.svg" alt="">
        <div class="nm">${esc(x.nm)}<span class="chip${st?.alive ? "" : " out"}">${esc(chip)}</span></div>
        <div class="meta">${esc(t("squadre.group", { g: x.grp }))}, ${esc(x.confederation ?? "")}</div>
        <div class="meta">${esc(t("squadre.age", { a: num(x.avg_age, 1) }))}, ${esc(t("squadre.abroad", { n: x.abroad }))}</div>
      </a>`;
    }).join("");
  };
  root.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => {
    root.querySelectorAll(".seg button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    draw(b.dataset.k);
  }));
  draw("name");
});

import { page } from "../shell.js";
import { load } from "../data.js";
import { lang, t } from "../i18n/index.js";
import { block, esc, pageHead, table } from "../ui.js";

const parse = (v, fallback) => {
  if (v == null) return fallback;
  if (typeof v !== "string") return v;
  try { return JSON.parse(v); } catch { return fallback; }
};

page("metodo", async (root, meta) => {
  const { glossary: all, squads } = await load("glossary", "squads");
  const glossary = all[lang()] ?? all.it ?? all;
  const cov = parse(meta.per_source_coverage, {});
  const blocked = new Set(parse(meta.blocked_sources, []));
  const nSquad = squads.reduce((s, x) => s + x.n, 0);
  const state = (src) => (blocked.has(src) ? t("metodo.state_blocked") : t("metodo.state_ok"));
  const sources = [
    ["FotMob", t("metodo.fotmob"), cov.fotmob != null ? t("metodo.cov_matches", { n: cov.fotmob }) : "–", state("fotmob")],
    ["SofaScore", t("metodo.sofascore"), cov.sofascore != null ? t("metodo.cov_matches", { n: cov.sofascore }) : "–", state("sofascore")],
    ["Transfermarkt", t("metodo.transfermarkt"), cov.transfermarkt != null ? t("metodo.cov_players", { n: cov.transfermarkt }) : "–", state("transfermarkt")],
    ["FIFA", t("metodo.fifa"), nSquad ? t("metodo.cov_players", { n: nSquad }) : "–", t("metodo.state_manual")],
  ].map((r) => r.map(esc));

  const list = (keys) => `<ul class="prose">${keys.map((k) => `<li>${esc(t(k))}</li>`).join("")}</ul>`;
  const entry = (e) => `<details class="gentry"><summary>${esc(e.title)}</summary><dl>
    <dt>${esc(t("metodo.g_what"))}</dt><dd>${esc(e.what)}</dd><dt>${esc(t("metodo.g_read"))}</dt><dd>${esc(e.read)}</dd>
    <dt>${esc(t("metodo.g_example"))}</dt><dd>${esc(e.example)}</dd><dt>${esc(t("metodo.g_limit"))}</dt><dd>${esc(e.limit)}</dd></dl></details>`;
  const gloss = ["concept", "index", "component", "metric", "feature"].filter((s) => glossary[s]).map((s) =>
    `<h3>${esc(t(`metodo.g_${s}`))}</h3>${Object.values(glossary[s]).sort((a, b) => a.title.localeCompare(b.title, lang())).map(entry).join("")}`).join("");

  root.insertAdjacentHTML("beforeend", pageHead(t("metodo.h1"), t("metodo.dek")) +
    block(t("metodo.sources"), "", table([{ label: t("metodo.col_source"), align: "l" }, { label: t("metodo.col_use"), align: "l" },
      { label: t("metodo.col_cov") }, { label: t("metodo.col_state"), align: "l" }], sources, { wide: true })) +
    block(t("metodo.how"), "", list(["metodo.how_1", "metodo.how_2", "metodo.how_3", "metodo.how_4", "metodo.how_5", "metodo.how_6", "metodo.how_7"])) +
    block(t("metodo.limits"), "", list(["metodo.lim_1", "metodo.lim_2", "metodo.lim_3", "metodo.lim_4", "metodo.lim_5"])) +
    block(t("metodo.glossary"), t("metodo.glossary_note"), gloss));
});

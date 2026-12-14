import { page } from "../shell.js";
import { load } from "../data.js";
import { lang, t } from "../i18n/index.js";
import { block, esc, pageHead } from "../ui.js";

// Glossary entries kept as labels elsewhere but not explained on this page (user's decision, Dec 2026).
const HIDDEN = new Set(["component.media"]);

page("metodo", async (root) => {
  const { glossary: all } = await load("glossary");
  const glossary = all[lang()] ?? all.it ?? all;

  const list = (keys) => `<ul class="prose">${keys.map((k) => `<li>${esc(t(k))}</li>`).join("")}</ul>`;
  const entry = (e) => `<details class="gentry"><summary>${esc(e.title)}</summary><dl>
    <dt>${esc(t("metodo.g_what"))}</dt><dd>${esc(e.what)}</dd><dt>${esc(t("metodo.g_read"))}</dt><dd>${esc(e.read)}</dd>
    <dt>${esc(t("metodo.g_example"))}</dt><dd>${esc(e.example)}</dd><dt>${esc(t("metodo.g_limit"))}</dt><dd>${esc(e.limit)}</dd></dl></details>`;
  const gloss = ["concept", "index", "component", "metric", "feature"].filter((s) => glossary[s]).map((s) =>
    `<h3>${esc(t(`metodo.g_${s}`))}</h3>${Object.entries(glossary[s]).filter(([k]) => !HIDDEN.has(`${s}.${k}`))
      .map(([, e]) => e).sort((a, b) => a.title.localeCompare(b.title, lang())).map(entry).join("")}`).join("");

  root.insertAdjacentHTML("beforeend", pageHead(t("metodo.h1"), t("metodo.dek")) +
    block(t("metodo.how"), "", list(["metodo.how_1", "metodo.how_2", "metodo.how_3", "metodo.how_8", "metodo.how_4", "metodo.how_5", "metodo.how_6", "metodo.how_7"])) +
    block(t("metodo.limits"), "", list(["metodo.lim_1", "metodo.lim_2", "metodo.lim_3", "metodo.lim_4"])) +
    block(t("metodo.glossary"), t("metodo.glossary_note"), gloss));
});

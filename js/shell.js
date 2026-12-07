// Page frame: masthead with emblem and navigation, footer, theme, glossary, "export first" message.
import { LANGS, lang, locale, setLang, t } from "./i18n/index.js";
import { load, NoData } from "./data.js";
import { esc, initGlossary, noData, setCodes, setGlossary } from "./ui.js";

const NAV = ["home", "gironi", "tabellone", "sim", "squadre", "giocatori", "osservati", "talenti", "gems", "dove", "stili", "metodo"];
const href = (k) => (k === "home" ? "index.html" : k === "sim" ? "simulazione.html" : `${k}.html`);

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  const b = document.querySelector(".mast .theme");
  if (b) b.textContent = theme === "dark" ? t("site.theme_light") : t("site.theme_dark");
}

function emblem(src) {
  // The official emblem is a FIFA trademark: saved locally by the user (git-ignored); meta.emblem says if it is there.
  const img = document.createElement("img");
  img.className = "emblem";
  img.alt = t("site.title");
  img.src = src;
  return img;
}

function masthead(current) {
  const mast = document.createElement("header");
  mast.className = "mast";
  mast.innerHTML = `<div class="wrap">
    <a class="brand" href="index.html"><span class="word">${esc(t("site.word"))}<small>${esc(t("site.sub"))}</small></span></a>
    <nav aria-label="${esc(t("site.sections"))}"><ul>${NAV.map((k) =>
      `<li><a href="${href(k)}"${k === current ? ' aria-current="page"' : ""}>${esc(t(`nav.${k}`))}</a></li>`).join("")}</ul></nav>
    <div class="langs" role="group" aria-label="${esc(t("site.lang"))}">${LANGS.map((l) =>
      `<button type="button" lang="${l}" data-l="${l}" aria-pressed="${l === lang()}">${l.toUpperCase()}</button>`).join("")}</div>
    <button class="theme" type="button"></button></div>`;
  mast.querySelectorAll(".langs button").forEach((b) => b.addEventListener("click", () => setLang(b.dataset.l)));
  mast.querySelector(".theme").addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    localStorage.setItem("u17-theme", next);
    applyTheme(next);
    document.dispatchEvent(new Event("themechange"));
  });
  return mast;
}

// Author credit in the footer: profile links, opened in a new tab.
const AUTHOR_LINKS = [
  ["LinkedIn", "https://www.linkedin.com/in/lorenzo-triolo-415b7a265/"],
  ["GitHub", "https://github.com/lorenzotriolo"],
];

function footer(meta) {
  const f = document.createElement("footer");
  f.className = "foot";
  const when = meta?.last_update_utc
    ? new Date(meta.last_update_utc + (meta.last_update_utc.endsWith("Z") ? "" : "Z"))
      .toLocaleString(locale(), { day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" })
    : null;
  f.innerHTML = `<div class="wrap">${when ? `<p class="upd">${esc(t("site.updated", { date: when }))}</p>` : ""}
    <p>${esc(t("site.foot_sources"))}</p>
    <p>${esc(t("site.foot_about"))} <a href="metodo.html">${esc(t("site.foot_method"))}</a></p>
    <div class="author"><p>${esc(t("site.foot_author"))}</p><p class="links">${AUTHOR_LINKS.map(([label, url]) =>
      `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>`).join("")}</p></div></div>`;
  return f;
}

function script(src, tries = 3) {
  return new Promise((resolve, reject) => {
    const el = document.createElement("script");
    el.src = src;
    el.onload = resolve;
    el.onerror = () => { el.remove(); tries > 1 ? script(src, tries - 1).then(resolve, reject) : reject(new Error(src)); };
    document.head.append(el);
  });
}

/** d3 then Plot (Plot's UMD build needs the d3 global). */
async function vendor() {
  if (!window.d3) await script("vendor/d3.min.js");
  if (!window.Plot) await script("vendor/plot.umd.min.js");
}

/** Run a page: `render(root)` fills <main>. */
export async function page(current, render) {
  document.documentElement.lang = lang();
  const skip = document.querySelector("a.sr");
  if (skip) skip.textContent = t("site.skip");
  document.title = NAV.includes(current) && current !== "home" ? `${t(`nav.${current}`)} – ${t("site.title")}` : t("site.title");
  const saved = localStorage.getItem("u17-theme");
  applyTheme(saved ?? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  const main = document.querySelector("main") ?? document.body.appendChild(document.createElement("main"));
  main.id = "main";
  document.body.prepend(masthead(current));
  applyTheme(document.documentElement.dataset.theme);
  initGlossary();
  let meta = null;
  try {
    const [base] = await Promise.all([load("codes", "glossary", "meta"), vendor()]);
    setCodes(base.codes);
    setGlossary(base.glossary[lang()] ?? base.glossary.it ?? base.glossary);
    meta = base.meta;
    if (meta?.emblem) document.querySelector(".mast .brand").prepend(emblem(meta.emblem));
    await render(main, meta);
  } catch (e) {
    if (e instanceof NoData) noData(main, e.message);
    else { console.error(e); main.insertAdjacentHTML("beforeend", `<div class="wrap"><div class="empty">${esc(String(e))}</div></div>`); }
  }
  document.body.append(footer(meta));
}

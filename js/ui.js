// DOM helpers, Italian number formats, flags, tables, glossary cards.
import { lang, locale, t } from "./i18n/index.js";

export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export function h(html) {
  const tpl = document.createElement("template");
  tpl.innerHTML = html.trim();
  return tpl.content.childElementCount === 1 ? tpl.content.firstElementChild : tpl.content;
}

const nf = (d) => new Intl.NumberFormat(locale(), { minimumFractionDigits: d, maximumFractionDigits: d });
export const num = (x, d = 0) => (x == null || Number.isNaN(x) ? "–" : nf(d).format(x));
export const pct = (x) => (x == null ? "–" : `${Math.round(100 * x)}%`);
export const signed = (x, d = 1) => (x == null ? "–" : (x > 0 ? "+" : x < 0 ? "−" : "") + nf(d).format(Math.abs(x)));
export const dateIt = (iso) => new Date(iso + (iso.endsWith("Z") ? "" : "Z")).toLocaleString(locale(), { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });

// ---------- flags and team labels ----------
let CODES = {};
export function setCodes(rows) { CODES = Object.fromEntries(rows.map((r) => [r.fifa, r])); }
export const codeInfo = (code) => CODES[code];
export const countryName = (code) => CODES[code]?.[`name_${lang()}`] ?? CODES[code]?.name_it ?? code ?? "–";

export function flag(code, cls = "") {
  const c = CODES[code];
  if (!c) return code ? `<span class="code">${esc(code)}</span>` : "";
  return `<img class="flag ${cls}" src="vendor/flags/${c.iso2}.svg" alt="" title="${esc(countryName(code))}" loading="lazy">`;
}

export function teamLabel(code, { link = true, name } = {}) {
  const label = `${flag(code)}<span>${esc(name ?? countryName(code))}</span>`;
  return link && code ? `<a class="team" href="squadra.html?t=${encodeURIComponent(code)}">${label}</a>` : `<span class="team">${label}</span>`;
}

// ---------- page pieces ----------
export function pageHead(title, dek) {
  return `<header class="head wrap"><h1>${esc(title)}</h1>${dek ? `<p class="dek">${esc(dek)}</p>` : ""}</header>`;
}

export function block(title, lede = "", inner = "", gkey = "") {
  return `<section class="block wrap"><h2>${esc(title)}${gkey ? gi(gkey) : ""}</h2>${lede ? `<p class="lede">${esc(lede)}</p>` : ""}${inner}</section>`;
}

/** Words and long labels ("Sedicesimi", "26ª su 48", a coach's name) take the smaller text size: only short figures stay big. */
const isWordy = (v) => { const s = String(v).replace(/<[^>]*>/g, ""); return s.length > 7 || /\p{L}{4,}/u.test(s); };

export function stats(items) {
  return `<div class="stats">${items.map(([v, l, g]) =>
    `<div class="stat"><div class="v${isWordy(v) ? " txt" : ""}">${v}</div><div class="l">${esc(l)}${g ? gi(g) : ""}</div></div>`).join("")}</div>`;
}

/** headers: [{label, align:'l'|'r', g:glossaryKey}] ; rows: [[cellHtml...], {cls}] */
export function table(headers, rows, { wide = false, rowClass = () => "" } = {}) {
  const th = headers.map((c) => `<th class="${c.align === "l" ? "l" : ""}" scope="col">${esc(c.label)}${c.g ? gi(c.g) : ""}</th>`).join("");
  const body = rows.map((r, i) => `<tr class="${rowClass(r, i)}">${r.map((v, j) =>
    `<td class="${headers[j]?.align === "l" ? "l" : ""}">${v ?? ""}</td>`).join("")}</tr>`).join("");
  return `<div class="tbl"><table class="t${wide ? " wide" : ""}"><thead><tr>${th}</tr></thead><tbody>${body}</tbody></table></div>`;
}

export function dataTable(headers, rows, opts) {
  return `<details class="data"><summary>${esc(t("common.show_data"))}</summary>${table(headers, rows, opts)}</details>`;
}

export function noData(root, name) {
  root.innerHTML = `<div class="wrap"><div class="empty"><p><strong>${esc(t("site.nodata_title"))}</strong> ${esc(t("site.nodata"))}</p>
    <p><code>uv run u17 export-site</code></p><p class="note">(${esc(name)}.json)</p></div></div>`;
}

// ---------- glossary ----------
let GLOSS = {};
export function setGlossary(g) { GLOSS = g; }
export const gTitle = (key, fallback) => lookup(key)?.title ?? fallback;
function lookup(key) {
  const [sec, k] = key.split(".");
  return GLOSS[sec]?.[k];
}

export function gi(key) {
  if (!lookup(key)) return "";
  return `<button type="button" class="gi" data-g="${esc(key)}" aria-label="${esc(t("gloss.aria", { t: lookup(key).title }))}">i</button>`;
}

let card = null, pinned = false, owner = null, hideTimer = null;

function showCard(btn, pin) {
  const e = lookup(btn.dataset.g);
  if (!e) return;
  clearTimeout(hideTimer);
  if (!card) {
    card = h(`<div class="gcard" role="dialog" aria-modal="false" id="gcard"><button class="x" type="button" aria-label="${esc(t("common.close"))}">×</button><div class="c"></div></div>`);
    document.body.append(card);
    card.querySelector(".x").addEventListener("click", hideCard);
    card.addEventListener("mouseenter", () => clearTimeout(hideTimer));
    card.addEventListener("mouseleave", () => { if (!pinned) hideTimer = setTimeout(hideCard, 150); });
  }
  card.querySelector(".c").innerHTML = `<h4>${esc(e.title)}</h4><dl>
    <dt>${esc(t("gloss.what"))}</dt><dd>${esc(e.what)}</dd><dt>${esc(t("gloss.read"))}</dt><dd>${esc(e.read)}</dd>
    <dt>${esc(t("gloss.example"))}</dt><dd>${esc(e.example)}</dd><dt>${esc(t("gloss.limit"))}</dt><dd>${esc(e.limit)}</dd></dl>`;
  card.classList.toggle("pinned", pin);
  card.setAttribute("aria-label", e.title);
  pinned = pin; owner = btn;
  btn.setAttribute("aria-expanded", "true");
  btn.setAttribute("aria-controls", "gcard");
  const r = btn.getBoundingClientRect();
  card.style.display = "block";
  const w = card.offsetWidth, hgt = card.offsetHeight;
  let left = window.scrollX + r.left - 12;
  left = Math.max(window.scrollX + 12, Math.min(left, window.scrollX + document.documentElement.clientWidth - w - 12));
  let top = window.scrollY + r.bottom + 8;
  if (r.bottom + hgt + 16 > window.innerHeight && r.top > hgt + 16) top = window.scrollY + r.top - hgt - 8;
  card.style.left = `${left}px`;
  card.style.top = `${top}px`;
  if (pin) card.querySelector(".x").focus({ preventScroll: true });
}

function hideCard() {
  if (!card) return;
  card.style.display = "none";
  if (owner) { owner.setAttribute("aria-expanded", "false"); if (pinned) owner.focus({ preventScroll: true }); }
  pinned = false; owner = null;
}

export function initGlossary() {
  document.addEventListener("mouseover", (ev) => {
    const b = ev.target.closest?.(".gi");
    if (b && !pinned) showCard(b, false);
  });
  document.addEventListener("mouseout", (ev) => {
    const b = ev.target.closest?.(".gi");
    if (b && !pinned) hideTimer = setTimeout(hideCard, 200);
  });
  document.addEventListener("focusin", (ev) => {
    const b = ev.target.closest?.(".gi");
    if (b && !pinned) showCard(b, false);
  });
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest?.(".gi");
    if (b) { ev.preventDefault(); if (pinned && owner === b) hideCard(); else showCard(b, true); return; }
    if (pinned && card && !card.contains(ev.target)) hideCard();
  });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") hideCard(); });
}

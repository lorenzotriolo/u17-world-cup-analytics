// Language layer: picks it/en/es and resolves strings. Order: ?lang= → saved choice → browser → Italian.
import { T as it } from "./it.js";
import { T as en } from "./en.js";
import { T as es } from "./es.js";

const TABLES = { it, en, es };
const LOCALES = { it: "it-IT", en: "en-GB", es: "es-ES" };
export const LANGS = ["it", "en", "es"];
const KEY = "u17-lang";

function pick() {
  const ok = (l) => (LANGS.includes(l) ? l : null);
  let saved = null;
  try { saved = localStorage.getItem(KEY); } catch { /* private mode */ }
  const q = ok(new URLSearchParams(location.search).get("lang"));
  if (q) { try { localStorage.setItem(KEY, q); } catch { /* ignore */ } }
  return q || ok(saved) || ok((navigator.language || "").slice(0, 2).toLowerCase()) || "it";
}

const LANG = pick();
export const lang = () => LANG;
export const locale = () => LOCALES[LANG];

export function setLang(l) {
  if (!LANGS.includes(l)) return;
  try { localStorage.setItem(KEY, l); } catch { /* ignore */ }
  const u = new URL(location.href);
  u.searchParams.delete("lang");
  location.replace(u.toString());
}

function find(table, path) {
  return path.split(".").reduce((o, k) => (o == null ? o : o[k]), table);
}

export function t(path, vars = {}) {
  let v = find(TABLES[LANG], path);
  if (typeof v !== "string") v = find(it, path);  // fall back to Italian rather than show a key
  if (typeof v !== "string") {
    console.warn("missing string", path);
    return `⟦${path}⟧`;
  }
  return v.replace(/\{(\w+)\}/g, (_, k) => (vars[k] ?? `{${k}}`));
}

// Scout watchlist: the ids of followed players, kept in localStorage (this browser only, nothing leaves it).
const KEY = "u17-watchlist";

/** Followed player ids, in the order they were added. Empty when storage is blocked or holds junk. */
export function watched() {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || "[]");
    return Array.isArray(v) ? [...new Set(v.filter((x) => typeof x === "string"))] : [];
  } catch {
    return [];
  }
}

function save(ids) {
  try { localStorage.setItem(KEY, JSON.stringify(ids)); return true; } catch { return false; }
}

export const isWatched = (id) => watched().includes(id);

/** Follow or unfollow; returns the new state, or null when the browser refuses to store it. */
export function toggleWatch(id) {
  const ids = watched();
  const on = !ids.includes(id);
  return save(on ? [...ids, id] : ids.filter((x) => x !== id)) ? on : null;
}

/** Redraw when another tab changes the list. */
export function onWatchChange(fn) {
  window.addEventListener("storage", (e) => { if (e.key === KEY || e.key === null) fn(); });
}

/** RFC 4180 CSV. Text cells that a spreadsheet would read as a formula get a leading apostrophe. */
export function toCsv(rows) {
  const cell = (v) => {
    if (v == null) return "";
    let s = String(v);
    if (typeof v === "string" && /^[=+\-@\t\r]/.test(s)) s = `'${s}`;
    return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return rows.map((r) => r.map(cell).join(",")).join("\r\n");
}

/** Save text as a file through a client-side Blob (BOM so Excel reads UTF-8 accents). */
export function downloadCsv(name, text) {
  const url = URL.createObjectURL(new Blob(["﻿", text], { type: "text/csv;charset=utf-8" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

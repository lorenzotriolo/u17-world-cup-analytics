// How the tournament ended: winner of a match, podium, team of the tournament, role leaders, top scorers.
// Pure functions with no imports, so node can test them (tests/js).

/** Winner of a finished match, shoot-out included; null if not finished or level with no shoot-out stored. */
export function winner(m) {
  if (m.status !== "finished") return null;
  if (m.home_goals > m.away_goals) return m.home_id;
  if (m.away_goals > m.home_goals) return m.away_id;
  if (m.pens_home != null && m.pens_away != null) return m.pens_home > m.pens_away ? m.home_id : m.away_id;
  return null;
}

const loser = (m) => { const w = winner(m); return w == null ? null : w === m.home_id ? m.away_id : m.home_id; };

/** Final standings once the final is played, else null. Third and fourth stay null until the third-place match is. */
export function podium(matches) {
  const final = matches.find((m) => m.stage === "final" && m.status === "finished");
  if (!final || winner(final) == null) return null;
  const thirdMatch = matches.find((m) => m.stage === "third") ?? null;
  const done = thirdMatch && winner(thirdMatch) != null;
  return { champion: winner(final), runnerUp: loser(final), third: done ? winner(thirdMatch) : null,
    fourth: done ? loser(thirdMatch) : null, final, thirdMatch };
}

export const TEAM_MIN_MINUTES = 180;  // two full matches, like the report's role table
export const PHASE_MIN_MINUTES = 90;  // one full match: in one phase alone many starters stay under 180
// Formations: places per group, and how they are drawn, attack first. Groups are roles, except AM, the playmaker
// behind the strikers, filled like the wingers (AM_W) from the attacking midfielders and wingers. In the back three
// the full-backs play as wing-backs. Line tokens: "X" takes the next player of group X, "X*" all that are left.
const BACK4 = ["FB", "CB*", "FB"], WB = ["FB", "CM*", "FB"];
export const FORMATIONS = {
  "4-3-3": { slots: [["GK", 1], ["FB", 2], ["CB", 2], ["CM", 3], ["AM_W", 2], ["ST", 1]],
    lines: [["AM_W", "ST*", "AM_W"], ["CM*"], BACK4, ["GK*"]] },
  "4-4-2": { slots: [["GK", 1], ["FB", 2], ["CB", 2], ["CM", 2], ["AM_W", 2], ["ST", 2]],
    lines: [["ST*"], ["AM_W", "CM*", "AM_W"], BACK4, ["GK*"]] },
  "4-2-3-1": { slots: [["GK", 1], ["FB", 2], ["CB", 2], ["CM", 2], ["AM_W", 2], ["AM", 1], ["ST", 1]],
    lines: [["ST*"], ["AM_W", "AM*", "AM_W"], ["CM*"], BACK4, ["GK*"]] },
  "3-5-2": { slots: [["GK", 1], ["FB", 2], ["CB", 3], ["CM", 3], ["ST", 2]],
    lines: [["ST*"], WB, ["CB*"], ["GK*"]] },
  "3-4-3": { slots: [["GK", 1], ["FB", 2], ["CB", 3], ["CM", 2], ["AM_W", 2], ["ST", 1]],
    lines: [["AM_W", "ST*", "AM_W"], WB, ["CB*"], ["GK*"]] },
  "3-4-1-2": { slots: [["GK", 1], ["FB", 2], ["CB", 3], ["CM", 2], ["AM", 1], ["ST", 2]],
    lines: [["ST*"], ["AM*"], WB, ["CB*"], ["GK*"]] },
};
const POOL = { AM: "AM_W" };  // group -> role it is filled from, when not the same
const ROLES = ["GK", "CB", "FB", "CM", "AM_W", "ST"];

// Who had the best tournament: rankings use the tournament rating (models.rating), not the role score, which
// estimates a player's level and shrinks goals and assists towards the role average.
// Ratings equal to two decimals, as the site shows them, are a tie: the player with more minutes goes first.
const shown = (p) => Math.round(p.rating * 100);
const byRating = (a, b) => shown(b) - shown(a) || (b.minutes ?? 0) - (a.minutes ?? 0) || b.rating - a.rating;
const ranked = (players, role, minMinutes = TEAM_MIN_MINUTES) => players
  .filter((p) => p.role === role && p.rating != null && (p.minutes ?? 0) >= minMinutes)
  .sort(byRating);

/** Team of the tournament in a formation (key of FORMATIONS): players are taken best rating first, each into the
 * first group of its role with a free place (a winger goes to the flank, else behind the strikers). Options:
 * maxPerTeam, a team that already has that many players gives way to the next best of another team; onePerRole, a
 * group (the two strikers, the centre-backs, the wingers...) takes at most one player per team; minMinutes, the
 * minutes floor (TEAM_MIN_MINUTES unless given).
 * Returns [{role: group, players}] in the formation's order. */
export function bestEleven(players, opts = {}) {
  return bestElevenDetail(players, opts).xi;
}

/** bestEleven plus `capped`: the players who reached a free place they could take but whose team already had
 * maxPerTeam players, best first (left out by the cap, not by better players). */
export function bestElevenDetail(players, { formation = "4-3-3", maxPerTeam = Infinity, onePerRole = false,
  minMinutes = TEAM_MIN_MINUTES } = {}) {
  const slots = FORMATIONS[formation].slots;
  const need = new Map(slots), picked = new Map(slots.map(([g]) => [g, []])), perTeam = new Map(), capped = [];
  const groupsOf = (role) => slots.map(([g]) => g).filter((g) => (POOL[g] ?? g) === role);
  const pool = ROLES.flatMap((role) => ranked(players, role, minMinutes)).sort(byRating);
  for (const p of pool) {
    const g = groupsOf(p.role).find((g) => picked.get(g).length < need.get(g) &&
      !(onePerRole && picked.get(g).some((q) => q.team_id === p.team_id)));
    if (!g) continue;
    const n = perTeam.get(p.team_id) ?? 0;
    if (n >= maxPerTeam) { capped.push(p); continue; }
    picked.get(g).push(p);
    perTeam.set(p.team_id, n + 1);
  }
  return { xi: slots.map(([g]) => ({ role: g, players: picked.get(g) })), capped };
}

/** The players of a bestEleven result line by line as the formation is drawn, attack first, goalkeeper last. */
export function formationLines(xi, formation = "4-3-3") {
  const left = new Map(xi.map((r) => [r.role, [...r.players]]));
  return FORMATIONS[formation].lines.map((line) => line.flatMap((tok) => {
    const all = tok.endsWith("*"), list = left.get(tok.replace("*", "")) ?? [];
    return all ? list.splice(0) : list.splice(0, 1);
  }));
}

/** Highest tournament rating among outfield players, or among goalkeepers; null if there is none. */
export function bestPlayer(players, { goalkeeper = false } = {}) {
  return players.filter((p) => p.rating != null && (p.role === "GK") === goalkeeper).sort(byRating)[0] ?? null;
}

/** The k best players of each role. */
export function roleLeaders(players, k = 3) {
  return new Map(ROLES.map((r) => [r, ranked(players, r).slice(0, k)]));
}

/** The k best tournament ratings of each team (Map team_id -> players, best first), with at least minMinutes. */
export function topByTeam(players, k = 3, minMinutes = 90) {
  const out = new Map();
  for (const p of players) {
    if (p.rating == null || (p.minutes ?? 0) < minMinutes) continue;
    if (!out.has(p.team_id)) out.set(p.team_id, []);
    out.get(p.team_id).push(p);
  }
  for (const [id, list] of out) out.set(id, list.sort((a, b) => b.rating - a.rating).slice(0, k));
  return out;
}

/** Everyone tied on the most goals (at least one), fewer minutes first. */
export function topScorers(players) {
  const g = (p) => p.goals ?? 0;
  const best = Math.max(0, ...players.map(g));
  if (!best) return [];
  return players.filter((p) => g(p) === best).sort((a, b) => (a.minutes ?? 0) - (b.minutes ?? 0));
}

/** Final place of a team (1 champion ... 4 fourth), or null if it is not on the podium or the final is not played. */
export function placeOf(pod, teamId) {
  if (!pod) return null;
  const i = [pod.champion, pod.runnerUp, pod.third, pod.fourth].indexOf(teamId);
  return i < 0 ? null : i + 1;
}

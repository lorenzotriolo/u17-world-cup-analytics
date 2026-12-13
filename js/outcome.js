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
export const FORMATION = [["GK", 1], ["FB", 2], ["CB", 2], ["CM", 3], ["AM_W", 2], ["ST", 1]];  // 4-3-3
const ROLES = ["GK", "CB", "FB", "CM", "AM_W", "ST"];

const ranked = (players, role) => players
  .filter((p) => p.role === role && p.score != null && (p.minutes ?? 0) >= TEAM_MIN_MINUTES)
  .sort((a, b) => b.score - a.score);

/** Team of the tournament: the best model scores per role, in 4-3-3. */
export function bestEleven(players) {
  return FORMATION.map(([role, n]) => ({ role, players: ranked(players, role).slice(0, n) }));
}

/** The k best players of each role. */
export function roleLeaders(players, k = 3) {
  return new Map(ROLES.map((r) => [r, ranked(players, r).slice(0, k)]));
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

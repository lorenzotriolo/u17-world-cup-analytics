// Tournament logic shared by pages: team lookup, who is still alive, style family names, player index.
import { t } from "./i18n/index.js";
import { countryName } from "./ui.js";

export const ROLE_ORDER = ["GK", "CB", "FB", "CM", "AM_W", "ST"];
export const KO = ["r32", "r16", "qf", "sf", "final"];
export const STAGE_ORDER = ["group", "r32", "r16", "qf", "sf", "third", "final"];

export function teamIndex(teams, squads) {
  const byId = new Map();
  const sq = new Map(squads.map((s) => [s.team_id, s]));
  for (const tm of teams) {
    const s = sq.get(tm.team_id) || {};
    byId.set(tm.team_id, { ...tm, ...s, code: s.team_code, name_it: s.name_it ?? tm.name.replace(/ U17$/, ""),
      nm: s.team_code ? countryName(s.team_code) : (s.name_it ?? tm.name.replace(/ U17$/, "")) });
  }
  return byId;
}

/** Status per team: alive (bool), reached (furthest stage code), lostTo. */
export function teamStatus(matches, teams) {
  const status = new Map(teams.map((tm) => [tm.team_id, { alive: true, reached: "group" }]));
  const groupDone = matches.filter((m) => m.stage === "group").every((m) => m.status === "finished");
  const inKo = new Set();
  for (const m of matches) {
    if (m.stage === "group") continue;
    for (const id of [m.home_id, m.away_id]) {
      if (!id || !status.has(id)) continue;
      inKo.add(id);
      const s = status.get(id);
      if (STAGE_ORDER.indexOf(m.stage) > STAGE_ORDER.indexOf(s.reached)) s.reached = m.stage;
    }
    if (m.status === "finished" && m.stage !== "third") {
      const w = winner(m);
      const loser = w === m.home_id ? m.away_id : m.home_id;
      if (w && status.has(loser)) status.get(loser).alive = false;
    }
  }
  if (groupDone) for (const [id, s] of status) if (!inKo.has(id)) s.alive = false;
  const final = matches.find((m) => m.stage === "final" && m.status === "finished");
  if (final) for (const [id, s] of status) s.alive = id === winner(final);
  return status;
}

export function winner(m) {
  if (m.status !== "finished") return null;
  if (m.home_goals > m.away_goals) return m.home_id;
  if (m.away_goals > m.home_goals) return m.away_id;
  if (m.pens_home != null && m.pens_away != null) return m.pens_home > m.pens_away ? m.home_id : m.away_id;
  return null;
}

/** Name each style family by the two features that set it apart most: "More possession, fewer long balls" (in the page language). */
export function familyNames(teamStyle, styleMap) {
  const cl = new Map(styleMap.map((r) => [r.team_id, r.cluster]));
  const acc = new Map();
  for (const r of teamStyle) {
    const c = cl.get(r.team_id);
    if (c == null) continue;
    const k = `${c}|${r.feature}`;
    const a = acc.get(k) || [0, 0];
    a[0] += r.z; a[1] += 1;
    acc.set(k, a);
  }
  const prof = new Map();
  for (const [k, [s, n]] of acc) {
    const [c, f] = k.split("|");
    if (!prof.has(+c)) prof.set(+c, {});
    prof.get(+c)[f] = s / n;
  }
  const names = new Map();
  for (const [c, p] of prof) {
    const top = Object.entries(p).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, 2);
    const parts = top.map(([f, z]) => t(z > 0 ? "stili.more" : "stili.less", { f: t(`feature_short.${f}`) }));
    const label = parts.join(", ");
    names.set(c, label.charAt(0).toUpperCase() + label.slice(1));
  }
  return { names, profiles: prof };
}

/** One record per player with everything the pages need. */
export function playerIndex({ players, player_performance = [], hidden_gems = [], player_obscurity = [] }) {
  const perf = new Map(player_performance.map((r) => [r.player_id, r]));
  const gem = new Map(hidden_gems.map((r) => [r.player_id, r]));
  const obs = new Map(player_obscurity.map((r) => [r.player_id, r]));
  return players.map((p) => {
    const pf = perf.get(p.player_id) || {};
    const g = gem.get(p.player_id) || {};
    const o = obs.get(p.player_id) || {};
    return {
      ...p, role: p.role ?? pf.role ?? g.role, score: pf.score_mean, lo: pf.score_lo90, hi: pf.score_hi90,
      p_top20: pf.p_top20 ?? g.p_top20, obscurity: o.total ?? g.obscurity, obsc: o, gem: !!g.gem,
      reasons: g.reasons ? JSON.parse(g.reasons) : [], minutes: p.minutes ?? g.minutes ?? 0,
    };
  });
}

/** Percentile (0-100) of `value` among `values`. */
export function percentile(values, value) {
  const v = values.filter((x) => x != null);
  if (!v.length || value == null) return null;
  return (100 * v.filter((x) => x < value).length + 50 * v.filter((x) => x === value).length) / v.length;
}

// ---------- pizza plots ----------
/** Metric family for pizza colours: 0 attack, 1 build-up, 2 defence (goalkeeping included). */
export const METRIC_GROUP = {
  xg: 0, goals: 0, total_shots: 0, shots_on_target: 0, touches_opp_box: 0, dribbles_succeeded: 0,
  chances_created: 1, big_chances_created: 1, assists: 1, passes_into_final_third: 1, accurate_passes: 1,
  accurate_crosses: 1, long_balls_accurate: 1,
  recoveries: 2, interceptions: 2, tackles: 2, aerials_won: 2, clearances: 2, save_rate: 2, shot_stopping: 2,
  keeper_high_claim: 2, keeper_sweeper: 2,
};
/** Team pizza: style features plus attack/defence strength; 0 attack, 1 possession, 2 defence. */
export const TEAM_GROUP = {
  shots: 0, box_shot_share: 0, crosses: 0, attack: 0,
  possession: 1, territory: 1, long_ball_share: 1,
  def_actions_per_opp_possession: 2, defense: 2,
};
// The score is already shrunk towards the role mean, so rankings only ask for one full match: a higher cut would
// penalise short careers twice. The pizza's reference group (who a player is compared with) stays at two matches.
export const RANK_MIN_MINUTES = 90;
export const PIZZA_MIN_MINUTES = 180;

/** Per-90 posterior means by player: Map(player_id -> Map(metric -> mean)). */
export function postIndex(post) {
  const by = new Map();
  for (const r of post || []) {
    if (!by.has(r.player_id)) by.set(r.player_id, new Map());
    by.get(r.player_id).set(r.metric, r.mean_p90);
  }
  return by;
}

/** Percentile of each of the player's metrics among same-role players with enough minutes. */
export function playerPercentiles(p, people, byPost) {
  const mine = byPost.get(p.player_id);
  if (!mine) return [];
  const peers = people.filter((x) => x.role === p.role && x.minutes >= PIZZA_MIN_MINUTES && byPost.has(x.player_id));
  return [...mine.entries()].filter(([m]) => m in METRIC_GROUP).map(([metric, value]) => ({
    key: metric, group: METRIC_GROUP[metric], value,
    pct: percentile(peers.map((x) => byPost.get(x.player_id).get(metric)).filter((v) => v != null), value) ?? 50,
  })).sort((a, b) => a.group - b.group || Object.keys(METRIC_GROUP).indexOf(a.key) - Object.keys(METRIC_GROUP).indexOf(b.key));
}

/** Percentile of each style feature and of attack/defence strength among all teams. */
export function teamPercentiles(teamId, style, strength) {
  const vals = new Map();
  for (const r of style || []) {
    if (!vals.has(r.feature)) vals.set(r.feature, new Map());
    vals.get(r.feature).set(r.team_id, r.value);
  }
  for (const k of ["attack", "defense"]) vals.set(k, new Map((strength || []).map((s) => [s.team_id, s[k]])));
  return Object.keys(TEAM_GROUP).filter((k) => vals.get(k)?.has(teamId)).map((k) => {
    const all = [...vals.get(k).values()].filter((v) => v != null);
    const value = vals.get(k).get(teamId);
    return { key: k, group: TEAM_GROUP[k], value, pct: percentile(all, value) ?? 50 };
  });
}

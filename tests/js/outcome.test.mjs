import { test } from "node:test";
import assert from "node:assert/strict";
import { FORMATIONS, bestEleven, bestElevenDetail, bestPlayer, formationLines, placeOf, podium, roleLeaders, topByTeam, topScorers, winner } from "../../site/js/outcome.js";

const m = (stage, home_id, away_id, hg, ag, extra = {}) =>
  ({ stage, home_id, away_id, home_goals: hg, away_goals: ag, status: "finished", pens_home: null, pens_away: null, ...extra });

test("winner by goals and by penalties", () => {
  assert.equal(winner(m("final", "ESP", "ITA", 1, 3)), "ITA");
  assert.equal(winner(m("sf", "ESP", "SEN", 0, 0, { pens_home: 4, pens_away: 2 })), "ESP");
  assert.equal(winner({ ...m("final", "A", "B", 1, 0), status: "scheduled" }), null);
});

test("podium after final and third-place match", () => {
  const p = podium([m("sf", "ESP", "SEN", 0, 0, { pens_home: 4, pens_away: 2 }), m("third", "SEN", "FRA", 1, 0), m("final", "ESP", "ITA", 1, 3)]);
  assert.deepEqual([p.champion, p.runnerUp, p.third, p.fourth], ["ITA", "ESP", "SEN", "FRA"]);
  assert.equal(p.final.away_goals, 3);
});

test("no podium before the final is played", () => {
  assert.equal(podium([m("sf", "A", "B", 1, 0), { ...m("final", "A", "C", 0, 0), status: "scheduled" }]), null);
});

test("third and fourth unknown while the third-place match is unplayed", () => {
  const p = podium([{ ...m("third", "SEN", "FRA", 0, 0), status: "scheduled" }, m("final", "ESP", "ITA", 1, 3)]);
  assert.equal(p.champion, "ITA");
  assert.equal(p.third, null);
  assert.equal(p.fourth, null);
});

// Rankings use the tournament rating; the role score (talent estimate) is a different field and must not matter.
const pl = (player_id, role, rating, minutes = 300, goals = 0) => ({ player_id, role, rating, score: -rating, minutes, goals });

test("best eleven picks the top ratings per role in 4-3-3 and skips short careers", () => {
  const people = [pl("g1", "GK", 0.3), pl("g2", "GK", 0.9, 90), pl("g3", "GK", 0.1),
    pl("c1", "CB", 0.5), pl("c2", "CB", 0.7), pl("c3", "CB", 0.2),
    pl("f1", "FB", 0.4), pl("f2", "FB", 0.6),
    pl("m1", "CM", 1.5), pl("m2", "CM", 1.4), pl("m3", "CM", 1.3), pl("m4", "CM", 1.2),
    pl("w1", "AM_W", 1.0), pl("w2", "AM_W", 0.9), pl("s1", "ST", 1.1), pl("s2", "ST", null)];
  const xi = bestEleven(people);
  assert.deepEqual(xi.map((r) => r.role), ["GK", "FB", "CB", "CM", "AM_W", "ST"]);
  assert.deepEqual(xi.map((r) => r.players.map((p) => p.player_id)),
    [["g1"], ["f2", "f1"], ["c2", "c1"], ["m1", "m2", "m3"], ["w1", "w2"], ["s1"]]);
});

test("a role with too few players leaves its slots empty", () => {
  const xi = bestEleven([pl("s1", "ST", 1.0)]);
  assert.equal(xi.find((r) => r.role === "CM").players.length, 0);
  assert.equal(xi.find((r) => r.role === "ST").players.length, 1);
});

test("role leaders: top k per role, best first", () => {
  const lead = roleLeaders([pl("a", "CB", 0.1), pl("b", "CB", 0.9), pl("c", "CB", 0.5), pl("d", "CB", 0.7), pl("e", "CB", 2, 100)], 3);
  assert.deepEqual(lead.get("CB").map((p) => p.player_id), ["b", "d", "c"]);
  assert.deepEqual([...lead.keys()], ["GK", "CB", "FB", "CM", "AM_W", "ST"]);
});

test("top scorers: everyone tied on most goals, fewer minutes first; null goals count as zero", () => {
  const s = topScorers([pl("a", "ST", 0, 400, 5), pl("b", "ST", 0, 300, 5), pl("c", "ST", 0, 300, 4), { ...pl("d", "ST", 0), goals: null }]);
  assert.deepEqual(s.map((p) => p.player_id), ["b", "a"]);
  assert.deepEqual(topScorers([{ ...pl("d", "ST", 0), goals: null }]), []);
});

test("final place of a team: 1 to 4 on the podium, otherwise null", () => {
  const p = podium([m("third", "SEN", "FRA", 1, 0), m("final", "ESP", "ITA", 1, 3)]);
  assert.deepEqual(["ITA", "ESP", "SEN", "FRA", "BRA"].map((id) => placeOf(p, id)), [1, 2, 3, 4, null]);
  assert.equal(placeOf(null, "ITA"), null);
});

test("top players per team: best ratings first, minutes floor, unrated left out", () => {
  const p = (id, team_id, rating, minutes) => ({ player_id: id, team_id, rating, score: 0, minutes });
  const best = topByTeam([p("a", "ITA", 0.2, 400), p("b", "ITA", 0.9, 300), p("c", "ITA", 0.5, 95), p("d", "ITA", 1.4, 60),
    p("e", "ITA", null, 500), p("f", "ITA", 0.1, 500), p("g", "SEN", 0.3, 200)], 3, 90);
  assert.deepEqual(best.get("ITA").map((x) => x.player_id), ["b", "c", "a"]);
  assert.deepEqual(best.get("SEN").map((x) => x.player_id), ["g"]);
});

test("best eleven with a cap per team: the next best of another team takes the place", () => {
  const p = (id, role, rating, team) => ({ ...pl(id, role, rating), team_id: team });
  const people = [p("st_a", "ST", 3, "A"), p("gk_a", "GK", 2.9, "A"), p("cm_a", "CM", 2.8, "A"),
    p("cm_b", "CM", 1.0, "B"), p("cm_c", "CM", 0.9, "C"), p("cm_d", "CM", 0.8, "D"), p("st_b", "ST", 0.5, "B")];
  const xi = Object.fromEntries(bestEleven(people, { maxPerTeam: 2 }).map((r) => [r.role, r.players.map((x) => x.player_id)]));
  assert.deepEqual(xi.ST, ["st_a"]);
  assert.deepEqual(xi.GK, ["gk_a"]);
  assert.deepEqual(xi.CM, ["cm_b", "cm_c", "cm_d"]);  // team A already has two players
  const free = Object.fromEntries(bestEleven(people).map((r) => [r.role, r.players.map((x) => x.player_id)]));
  assert.deepEqual(free.CM, ["cm_a", "cm_b", "cm_c"]);  // no cap: unchanged
});

test("with a cap, a team over it keeps its best players, whatever their roles", () => {
  const p = (id, role, rating, team) => ({ ...pl(id, role, rating), team_id: team });
  const strong = [p("a1", "CM", 2.0, "A"), p("a2", "ST", 1.9, "A"), p("a3", "FB", 1.8, "A"), p("a4", "CB", 1.7, "A"),
    p("a5", "GK", 1.6, "A")];
  const others = ["GK", "FB", "FB", "CB", "CB", "CM", "CM", "CM", "AM_W", "AM_W", "ST"].map((r, i) => p(`o${i}`, r, 0.1, `T${i}`));
  const kept = bestEleven([...strong, ...others], { maxPerTeam: 3 }).flatMap((r) => r.players).filter((x) => x.team_id === "A");
  assert.deepEqual(kept.map((x) => x.player_id).sort(), ["a1", "a2", "a3"]);
});

test("ratings equal to two decimals, as the site shows them: more minutes first", () => {
  const people = [pl("cb_short", "CB", 0.9105, 433), pl("cb_long", "CB", 0.9083, 630), pl("cb_top", "CB", 0.9349, 261),
    pl("cb_low", "CB", 0.80, 900)];
  const cb = bestEleven(people).find((r) => r.role === "CB").players.map((x) => x.player_id);
  assert.deepEqual(cb, ["cb_top", "cb_long"]);
});

test("best eleven in another formation: 4-4-2 takes two strikers and two central midfielders", () => {
  const people = [pl("s1", "ST", 2.0), pl("s2", "ST", 1.0), pl("s3", "ST", 0.5),
    pl("m1", "CM", 1.5), pl("m2", "CM", 1.4), pl("m3", "CM", 1.3)];
  const xi = Object.fromEntries(bestEleven(people, { formation: "4-4-2" }).map((r) => [r.role, r.players.map((x) => x.player_id)]));
  assert.deepEqual(xi.ST, ["s1", "s2"]);
  assert.deepEqual(xi.CM, ["m1", "m2"]);

});

const byGroup = (xi) => Object.fromEntries(xi.map((r) => [r.role, r.players.map((x) => x.player_id)]));
const tp = (id, role, rating, team) => ({ ...pl(id, role, rating), team_id: team });

test("every formation has eleven places and draws all of them on the pitch", () => {
  assert.deepEqual(Object.keys(FORMATIONS), ["4-3-3", "4-4-2", "4-2-3-1", "3-5-2", "3-4-3", "3-4-1-2"]);
  const roles = ["GK", "FB", "CB", "CM", "AM_W", "ST"];
  const people = roles.flatMap((r) => [1, 2, 3, 4].map((i) => tp(`${r}${i}`, r, i / 10, `T${r}${i}`)));
  for (const f of Object.keys(FORMATIONS)) {
    const xi = bestEleven(people, { formation: f });
    assert.equal(xi.flatMap((r) => r.players).length, 11, f);
    const lines = formationLines(xi, f);
    assert.equal(lines.flat().length, 11, f);
    assert.deepEqual(lines.at(-1).map((p) => p.role), ["GK"], f);
  }
});

test("one player per nation in each role: the two strikers come from two teams", () => {
  const people = [tp("a1", "ST", 2.0, "A"), tp("a2", "ST", 1.9, "A"), tp("b1", "ST", 0.5, "B")];
  assert.deepEqual(byGroup(bestEleven(people, { formation: "4-4-2", onePerRole: true })).ST, ["a1", "b1"]);
  assert.deepEqual(byGroup(bestEleven(people, { formation: "4-4-2" })).ST, ["a1", "a2"]);  // rule off: unchanged
});

test("wingers and the playmaker come from the same players: a winger kept off the flank by his team-mate plays behind the striker", () => {
  const people = [tp("a1", "AM_W", 2.0, "A"), tp("a2", "AM_W", 1.9, "A"), tp("b1", "AM_W", 1.0, "B"), tp("c1", "AM_W", 0.9, "C")];
  const xi = byGroup(bestEleven(people, { formation: "4-2-3-1", onePerRole: true }));
  assert.deepEqual(xi.AM_W, ["a1", "b1"]);
  assert.deepEqual(xi.AM, ["a2"]);
  assert.deepEqual(byGroup(bestEleven(people, { formation: "3-4-1-2" })).AM, ["a1"]);
});

test("the cap per team and the rule per role work together", () => {
  const people = [tp("a1", "CM", 3, "A"), tp("a2", "CM", 2.9, "A"), tp("a3", "ST", 2.8, "A"), tp("a4", "GK", 2.7, "A"),
    tp("b1", "CM", 1, "B"), tp("c1", "CM", 0.9, "C")];
  const xi = byGroup(bestEleven(people, { formation: "4-3-3", onePerRole: true, maxPerTeam: 2 }));
  assert.deepEqual(xi.CM, ["a1", "b1", "c1"]);
  assert.deepEqual(xi.ST, ["a3"]);
  assert.deepEqual(xi.GK, []);  // team A already has two
});

test("best player of the tournament: outfield players or goalkeepers only, unrated left out", () => {
  const people = [pl("g1", "GK", 2.2), pl("g2", "GK", 2.5, 90), pl("s1", "ST", 2.6), pl("c1", "CM", 1.7), pl("x", "CM", null)];
  assert.equal(bestPlayer(people).player_id, "s1");
  assert.equal(bestPlayer(people, { goalkeeper: true }).player_id, "g2");
  assert.equal(bestPlayer([pl("s1", "ST", 1)], { goalkeeper: true }), null);
});

test("players left out by the cap: those who had a free place but whose team was full, not those beaten by better players", () => {
  const people = [tp("a_gk", "GK", 1.54, "A"), tp("a_cb", "CB", 1.22, "A"), tp("a_fb", "FB", 1.16, "A"),
    tp("b_w", "AM_W", 1.04, "B"), tp("a_w", "AM_W", 0.83, "A"), tp("c_w", "AM_W", 0.68, "C"), tp("d_w", "AM_W", 0.5, "D")];
  const { xi, capped } = bestElevenDetail(people, { formation: "4-4-2", maxPerTeam: 3, onePerRole: true });
  assert.deepEqual(byGroup(xi).AM_W, ["b_w", "c_w"]);
  assert.deepEqual(capped.map((p) => p.player_id), ["a_w"]);  // d_w had no free place: not left out by the cap
  assert.deepEqual(byGroup(bestEleven(people, { formation: "4-4-2", maxPerTeam: 3, onePerRole: true })), byGroup(xi));
});

test("a lower minutes floor, for one phase of the tournament", () => {
  const people = [pl("s1", "ST", 2.0, 124), pl("s2", "ST", 1.0, 300), pl("s3", "ST", 3.0, 60)];
  assert.deepEqual(byGroup(bestEleven(people)).ST, ["s2"]);
  assert.deepEqual(byGroup(bestEleven(people, { minMinutes: 90 })).ST, ["s1"]);
});

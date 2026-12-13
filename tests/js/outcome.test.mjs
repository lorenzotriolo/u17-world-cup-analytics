import { test } from "node:test";
import assert from "node:assert/strict";
import { bestEleven, placeOf, podium, roleLeaders, topScorers, winner } from "../../site/js/outcome.js";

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

const pl = (player_id, role, score, minutes = 300, goals = 0) => ({ player_id, role, score, minutes, goals });

test("best eleven picks the top scores per role in 4-3-3 and skips short careers", () => {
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

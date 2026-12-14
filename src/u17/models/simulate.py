"""Monte Carlo simulation of the tournament from any moment, on top of the Bayesian team model.

Every simulated tournament i draws one parameter set from the posterior (draw i % draws) and plays every match
that was not finished at the cut-off: goals are Poisson, a knockout draw after 90' is a coin flip (penalties,
no extra time). Matches finished before the cut-off keep their real result.

Group stage (only when some group match is still open): 12 tables with the FIFA tiebreak (points, head-to-head
points/goal difference/goals among teams level on points, goal difference, goals, then random), the 8 best
thirds (points, goal difference, goals, random) and the round of 32 filled from the real bracket's slots.
"""

from __future__ import annotations

import datetime as dt
import functools
import itertools
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import numpy as np
import polars as pl

from u17 import db
from u17.models import team_bayes
from u17.transform.bracket import KO_ORDER, compute_standings, next_slot, winner

log = logging.getLogger(__name__)
STAGE_INDEX = {"group": 0, "r32": 1, "r16": 2, "qf": 3, "sf": 4, "final": 5}  # 6 = champion
KO_COUNT = {"r32": 16, "r16": 8, "qf": 4, "sf": 2, "final": 1}
TEMPLATE_FALLBACK = Path("config/r32_template.csv")  # FIFA's fixed round-of-32 shape, saved from a real draw
REACH_COLS = ("p_r32", "p_r16", "p_qf", "p_sf", "p_final", "p_win")


def play(lam_h: np.ndarray, lam_a: np.ndarray, rng: np.random.Generator, knockout: bool):
    """Goals for N simulated matches and the winning side (0 home, 1 away, -1 draw in groups)."""
    hg, ag = rng.poisson(lam_h), rng.poisson(lam_a)
    side = np.where(hg > ag, 0, np.where(ag > hg, 1, -1))
    if knockout:
        tie = side == -1
        side[tie] = rng.integers(0, 2, int(tie.sum()))
    return hg, ag, side


def _group_stats(n_teams: int, results, rng):
    n = len(results[0][2])
    pts, gf, ga = (np.zeros((n, n_teams)) for _ in range(3))
    for i, j, hg, ag in results:
        pts[:, i] += 3 * (hg > ag) + (hg == ag)
        pts[:, j] += 3 * (ag > hg) + (hg == ag)
        gf[:, i] += hg
        ga[:, i] += ag
        gf[:, j] += ag
        ga[:, j] += hg
    hp, hd, hf = (np.zeros((n, n_teams)) for _ in range(3))
    for i, j, hg, ag in results:  # mini-table among teams level on points
        tie = pts[:, i] == pts[:, j]
        hp[:, i] += tie * (3 * (hg > ag) + (hg == ag))
        hp[:, j] += tie * (3 * (ag > hg) + (hg == ag))
        hd[:, i] += tie * (hg - ag)
        hd[:, j] += tie * (ag - hg)
        hf[:, i] += tie * hg
        hf[:, j] += tie * ag
    gd = gf - ga
    order = np.lexsort((rng.random((n, n_teams)), -gf, -gd, -hf, -hd, -hp, -pts), axis=-1)
    return order, pts, gd, gf


def group_table(n_teams: int, results, rng: np.random.Generator) -> np.ndarray:
    """(N, n_teams) local team indices, best first. `results`: (i, j, home_goals[N], away_goals[N])."""
    return _group_stats(n_teams, results, rng)[0]


@functools.lru_cache(maxsize=None)
def _assign_positions(groups: tuple, slots: tuple) -> tuple[int, ...]:
    """Slot index for each group in `groups` (sorted: the set of groups decides, as in FIFA's table)."""
    free = list(range(len(slots)))
    out = []
    for g in groups:  # greedy: first free slot whose opponent is from another group
        k = next((k for k in free if slots[k][1] != g), None)
        if k is None:
            break
        out.append(k)
        free.remove(k)
    if len(out) == len(groups):
        return tuple(out)
    for perm in itertools.permutations(range(len(slots)), len(groups)):  # exact, same preference order
        if all(slots[k][1] != g for k, g in zip(perm, groups)):
            return perm
    return tuple(range(len(groups)))  # impossible: same-group meetings allowed


def assign_thirds(thirds: list[tuple[str, str]], slots: list[tuple[int, str]]) -> dict[int, str]:
    """Best thirds (team, group), best first, into slots (draw_order, opponent group) in draw order."""
    slots = sorted(slots)
    by_group = sorted(thirds, key=lambda x: x[1])
    pos = _assign_positions(tuple(g for _, g in by_group), tuple(slots))
    return {slots[k][0]: t for k, (t, _) in zip(pos, by_group)}


@dataclass
class Game:
    stage: str
    slot: object  # draw order, or group letter
    home: np.ndarray
    away: np.ndarray
    hg: np.ndarray
    ag: np.ndarray
    win: np.ndarray  # team index, -1 for a group draw
    simulated: bool


@dataclass
class SimResult:
    team_ids: list[str]
    reach: np.ndarray  # (N, teams) furthest stage index
    games: list[Game] = field(default_factory=list)

    def odds(self) -> list[dict]:
        out = []
        for j, t in enumerate(self.team_ids):
            r = self.reach[:, j]
            out.append(dict(team_id=t, **{c: float(np.mean(r >= k + 1)) for k, c in enumerate(REACH_COLS)}))
        return out

    def samples(self, k: int) -> list[list]:
        tid = self.team_ids
        sim = [g for g in self.games if g.simulated]
        return [[[g.stage, g.slot, tid[g.home[i]], tid[g.away[i]], int(g.hg[i]), int(g.ag[i]),
                  tid[g.win[i]] if g.win[i] >= 0 else None] for g in sim]
                for i in range(min(k, len(self.reach)))]

    def slot_shares(self, top: int = 3) -> list[dict]:
        rows = []
        for g in self.games:
            if not g.simulated or g.stage == "group":
                continue
            for side, arr in (("home", g.home), ("away", g.away)):
                ids, cnt = np.unique(arr, return_counts=True)
                for c, t in sorted(zip(cnt, ids), reverse=True)[:top]:
                    rows.append(dict(stage=g.stage, draw_order=int(g.slot), side=side, team_id=self.team_ids[t],
                                     share=float(c / len(arr))))
        return rows


def _load(con):
    cols = ["match_id", "stage", "grp", "kickoff_utc", "home_id", "away_id", "home_goals", "away_goals",
            "pens_home", "pens_away", "status"]
    ms = [dict(zip(cols, r)) for r in con.execute(f"select {', '.join(cols)} from matches").fetchall()]
    order = dict(con.execute("select match_id, draw_order from bracket").fetchall())
    for m in ms:
        m["draw_order"] = 1 if m["stage"] == "third" else order.get(m["match_id"])
    return ms


def _template(ms: list[dict], saved: Path | None = None) -> tuple[dict, list[tuple[int, str]]]:
    """Round-of-32 slots (draw_order, side) -> (rank, group): from the real bracket once the groups are over,
    before that from a saved copy (the shape is fixed by the regulations, only the teams change)."""
    try:
        return _derive_template(ms)
    except LookupError:
        for p in (saved, TEMPLATE_FALLBACK):
            if p is not None and Path(p).exists():
                return _read_template(Path(p))
        raise


def _read_template(path: Path) -> tuple[dict, list[tuple[int, str]]]:
    slots, thirds = {}, []
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        d, side, rank, grp = line.split(",")
        slots[(int(d), side)] = (int(rank), grp)
        if int(rank) == 3:
            thirds.append((int(d), grp))  # for a third, grp is the group of the winner it meets
    if len(slots) != 2 * KO_COUNT["r32"]:
        raise LookupError(f"{path}: expected {2 * KO_COUNT['r32']} round-of-32 slots, found {len(slots)}")
    return slots, sorted(thirds)


def save_template(con: duckdb.DuckDBPyConnection, path: Path) -> bool:
    """Save the round-of-32 shape derived from the real bracket; False while it is not known yet."""
    try:
        slots, thirds = _derive_template(_load(con))
    except LookupError:
        return False
    opp = dict(thirds)
    rows = ["draw_order,side,rank,grp"] + [f"{d},{side},{rk},{opp[d] if rk == 3 else g}"
                                           for (d, side), (rk, g) in sorted(slots.items())]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(rows) + "\n", encoding="utf-8")
    return True


def _derive_template(ms: list[dict]) -> tuple[dict, list[tuple[int, str]]]:
    group = [m for m in ms if m["stage"] == "group"]
    r32 = [m for m in ms if m["stage"] == "r32"]
    if not group or any(m["status"] != "finished" for m in group) or len(r32) != KO_COUNT["r32"] or any(
            m["draw_order"] is None or not m["home_id"] or not m["away_id"] for m in r32):
        raise LookupError("round-of-32 slots unknown until the real group stage is over")
    st = compute_standings(pl.DataFrame(group, infer_schema_length=None))
    rank = {r["team_id"]: (int(r["rank"]), r["grp"]) for r in st.iter_rows(named=True)}
    slots, thirds = {}, []
    for m in r32:
        h, a = rank[m["home_id"]], rank[m["away_id"]]
        slots[(m["draw_order"], "home")], slots[(m["draw_order"], "away")] = h, a
        if h[0] == 3:
            thirds.append((m["draw_order"], a[1]))
        if a[0] == 3:
            thirds.append((m["draw_order"], h[1]))
    return slots, sorted(thirds)


def simulate_from(con: duckdb.DuckDBPyConnection, post: team_bayes.Posterior, cutoff: dt.datetime | None,
                  n: int = 20000, seed: int = 17, template: Path | None = None) -> SimResult:
    """Simulate everything not finished before `cutoff` (None = now: every finished match is fixed)."""
    ms = _load(con)
    teams = sorted({t for m in ms for t in (m["home_id"], m["away_id"]) if t}
                   | {t for (t,) in con.execute("select team_id from teams").fetchall()})
    idx = {t: i for i, t in enumerate(teams)}
    pidx = post.index()
    draws = len(post.mu)
    att = np.zeros((draws, len(teams)))
    de = np.zeros_like(att)
    for t, j in idx.items():
        if t in pidx:
            att[:, j], de[:, j] = post.att[:, pidx[t]], post.de[:, pidx[t]]
    rng = np.random.default_rng(seed)
    k = np.arange(n) % draws
    mu, A, D, r = post.mu[k], att[k], de[k], np.arange(n)

    def lam(h, a):
        return np.exp(mu + A[r, h] - D[r, a])

    def fixed(m):
        return (m["status"] == "finished" and m["home_goals"] is not None
                and (cutoff is None or team_bayes._ts(m["kickoff_utc"]) < cutoff))

    full = lambda v: np.full(n, v)  # noqa: E731
    res = SimResult(teams, np.zeros((n, len(teams)), dtype=np.int8))
    group = [m for m in ms if m["stage"] == "group"]
    slots: dict[tuple, np.ndarray] = {}

    if group and all(fixed(m) for m in group):
        for m in ms:
            if m["stage"] == "r32":
                if m["draw_order"] is None or not m["home_id"] or not m["away_id"]:
                    raise LookupError("round of 32 incomplete in the bracket")
                slots[("r32", m["draw_order"], "home")] = full(idx[m["home_id"]])
                slots[("r32", m["draw_order"], "away")] = full(idx[m["away_id"]])
    else:
        template, third_slots = _template(ms, template)
        letters = sorted({m["grp"] for m in group})
        pos, s3 = {}, []
        for g in letters:
            gm = [m for m in group if m["grp"] == g]
            local = sorted({t for m in gm for t in (m["home_id"], m["away_id"])})
            li = {t: i for i, t in enumerate(local)}
            results = []
            for m in gm:
                h, a = full(idx[m["home_id"]]), full(idx[m["away_id"]])
                if fixed(m):
                    hg, ag = full(m["home_goals"]), full(m["away_goals"])
                    side = np.where(hg > ag, 0, np.where(ag > hg, 1, -1))
                else:
                    hg, ag, side = play(lam(h, a), lam(a, h), rng, knockout=False)
                results.append((li[m["home_id"]], li[m["away_id"]], hg, ag))
                res.games.append(Game("group", g, h, a, hg, ag, np.where(side == 0, h, np.where(side == 1, a, -1)),
                                      not fixed(m)))
            order, pts, gd, gf = _group_stats(len(local), results, rng)
            glob = np.array([idx[t] for t in local])
            pos[g] = glob[order]
            s3.append((pts[r, order[:, 2]], gd[r, order[:, 2]], gf[r, order[:, 2]]))
        p3, d3, f3 = (np.stack([x[i] for x in s3], axis=1) for i in range(3))
        best = np.lexsort((rng.random(p3.shape), -f3, -d3, -p3), axis=-1)[:, :len(third_slots)]
        third_team = {d: np.zeros(n, dtype=int) for d, _ in third_slots}
        for i in range(n):
            chosen = tuple(letters[j] for j in best[i])
            for d, g in assign_thirds([(g, g) for g in chosen], third_slots).items():
                third_team[d][i] = pos[g][i, 2]
        for (d, side), (rk, g) in template.items():
            slots[("r32", d, side)] = third_team[d] if rk == 3 else pos[g][:, rk - 1]

    real = {(m["stage"], m["draw_order"]): m for m in ms if m["stage"] != "group"}
    for stage in [*KO_ORDER, "third"]:
        for d in range(1, KO_COUNT.get(stage, 1) + 1):
            m = real.get((stage, d))
            if m and fixed(m) and m["home_id"] and m["away_id"]:
                h, a = full(idx[m["home_id"]]), full(idx[m["away_id"]])
                hg, ag = full(m["home_goals"]), full(m["away_goals"])
                w_id = winner(m)
                side = full(0 if w_id == m["home_id"] else 1) if w_id else rng.integers(0, 2, n)
                simulated = False
            else:
                h, a = slots[(stage, d, "home")], slots[(stage, d, "away")]
                hg, ag, side = play(lam(h, a), lam(a, h), rng, knockout=True)
                simulated = True
            w, lose = np.where(side == 0, h, a), np.where(side == 0, a, h)
            res.games.append(Game(stage, d, h, a, hg, ag, w, simulated))
            if stage == "third":
                continue
            s = STAGE_INDEX[stage]
            res.reach[r, h] = np.maximum(res.reach[r, h], s)
            res.reach[r, a] = np.maximum(res.reach[r, a], s)
            nxt = next_slot(stage, d)
            if nxt:
                slots[nxt] = w
            else:
                res.reach[r, w] = 6
            if stage == "sf":
                slots[("third", 1, "home" if d == 1 else "away")] = lose
    return res


def _reached(con) -> dict[str, int]:
    """Furthest stage each team actually reached (6 = champion)."""
    out = {t: 0 for (t,) in con.execute("select team_id from teams").fetchall()}
    for m in _load(con):
        if m["stage"] in STAGE_INDEX and m["stage"] != "group":
            for t in (m["home_id"], m["away_id"]):
                if t:
                    out[t] = max(out.get(t, 0), STAGE_INDEX[m["stage"]])
            if m["stage"] == "final" and (w := winner(m)):
                out[w] = 6
    return out


def _strength(con: duckdb.DuckDBPyConnection, post: team_bayes.Posterior) -> list[dict]:
    """Posterior mean attack, defence and their sum for the teams of this tournament (the fit also holds other teams)."""
    ours = {r[0] for r in con.execute("select team_id from teams").fetchall()}
    att, de = post.att.mean(0), post.de.mean(0)
    return [dict(team_id=t, attack=float(att[i]), defense=float(de[i]), overall=float(att[i] + de[i]))
            for i, t in enumerate(post.team_ids) if t in ours]


def run(con: duckdb.DuckDBPyConnection, settings=None, cache_dir: Path = Path("data/sim_cache"),
        n: int | None = None, samples: int | None = None) -> dict:
    """Simulate from every checkpoint and from now; write sim_odds, sim_slots, sim_race, sim_surprise, sim_samples and
    team_strength_bayes (posterior means of the last fit, the strength table of the paper and of the team pages)."""
    if settings is None:
        from u17.config import load_settings

        settings = load_settings()
    m = settings.model
    n, samples = n or m.sim_n, samples or m.sim_samples
    cps = team_bayes.checkpoints(con)
    if not cps:
        return {}
    odds, race, runs = [], [], {}
    post = None
    tpl = Path(cache_dir) / "r32_template.csv"
    save_template(con, tpl)
    for i, cp in enumerate(cps):
        post = team_bayes.posterior(con, cp, Path(cache_dir), latest=i == len(cps) - 1,
                                    half_life=m.sim_half_life_months, friendly=m.sim_friendly_weight,
                                    draws=m.sim_draws, seed=17)
        try:
            res = simulate_from(con, post, cp.cutoff_utc, n=n, seed=17, template=tpl)
        except LookupError as e:
            log.warning("simulation from %s skipped: %s", cp.key, e)
            continue
        runs[cp.key] = res
        for o in res.odds():
            odds.append(dict(checkpoint=cp.key, **o))
            race.append(dict(checkpoint=cp.key, label_key=cp.label_key, cutoff_utc=cp.cutoff_utc,
                             team_id=o["team_id"], p_win=o["p_win"]))
    try:
        today = simulate_from(con, post, None, n=n, seed=17, template=tpl)
    except LookupError as e:
        log.warning("simulation skipped: %s (save %s once a real round of 32 is known)", e, TEMPLATE_FALLBACK)
        return {}
    odds += [dict(checkpoint="today", **o) for o in today.odds()]
    reached = _reached(con)
    surprise = []
    if "pre" in runs:
        pre = runs["pre"]
        for j, t in enumerate(pre.team_ids):
            got = reached.get(t, 0)
            surprise.append(dict(team_id=t, expected_stage=float(pre.reach[:, j].mean()), reached_stage=got,
                                 p_reach_actual=float(np.mean(pre.reach[:, j] >= got)),
                                 alive=bool((today.reach[:, today.team_ids.index(t)] > got).any())))
    sample_rows = [dict(mode="today", i=i, payload=json.dumps(s)) for i, s in enumerate(today.samples(samples))]
    if "pre" in runs:
        sample_rows += [dict(mode="start", i=i, payload=json.dumps(s))
                        for i, s in enumerate(runs["pre"].samples(samples))]
    schemas = {
        "sim_odds": dict(checkpoint=pl.Utf8, team_id=pl.Utf8, **{c: pl.Float64 for c in REACH_COLS}),
        "sim_slots": dict(stage=pl.Utf8, draw_order=pl.Int32, side=pl.Utf8, team_id=pl.Utf8, share=pl.Float64),
        "sim_race": dict(checkpoint=pl.Utf8, label_key=pl.Utf8, cutoff_utc=pl.Datetime, team_id=pl.Utf8,
                         p_win=pl.Float64),
        "sim_surprise": dict(team_id=pl.Utf8, expected_stage=pl.Float64, reached_stage=pl.Int32,
                             p_reach_actual=pl.Float64, alive=pl.Boolean),
        "sim_samples": dict(mode=pl.Utf8, i=pl.Int32, payload=pl.Utf8),
        "team_strength_bayes": dict(team_id=pl.Utf8, attack=pl.Float64, defense=pl.Float64, overall=pl.Float64),
    }
    data = dict(sim_odds=odds, sim_slots=today.slot_shares(), sim_race=race, sim_surprise=surprise,
                sim_samples=sample_rows, team_strength_bayes=_strength(con, post))
    for t, rows in data.items():
        db.replace(con, t, pl.DataFrame(rows, schema=schemas[t]))
    return {"today": today, **runs}

"""Recompute the numbers behind the paper's caveats from the local database (read only, about 30 seconds).

    uv run python report/checks.py

1. Level and rating (RQ2): the agreement expected if all players of a role were equally good, the agreement without
   goals and assists, and how far the group-stage rating predicts the knockout one.
2. Relative age (RQ3): the slope of the role score, allowing team-mates to resemble each other.
3. Forecasts (RQ1): the model against the senior FIFA ranking alone.
"""
import importlib.util
import math
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import poisson, spearmanr

from u17.models import rae, rating, shrinkage
from u17.models.roles import load_config

DB = Path("data/u17.duckdb")
MIN_MINUTES = 180       # level against rating, as in the paper's figure
SIMULATIONS = 300
XG_DISPERSION = 0.32    # measured: xG varies between a player's matches about a third as much as a Poisson count


def ranking_record(games, rank: dict) -> dict:
    """games: (home, away, home goals, away goals, home pens, away pens, stage). How often the team with the better
    (lower) rank won, over the matches with a winner in 90 minutes, and advanced, over the knockout matches."""
    won = decided = advanced = knockout = 0
    for home, away, hg, ag, ph, pa, stage in games:
        better = home if rank[home] < rank[away] else away
        winner = home if hg > ag else away if ag > hg else None
        if winner:
            decided += 1
            won += winner == better
        if stage != "group":
            knockout += 1
            advanced += (winner or (home if ph > pa else away)) == better
    return dict(won=won, decided=decided, advanced=advanced, knockout=knockout)


def equal_players(rng, n, rate: float, kind: str, dispersion: float = 1.0) -> np.ndarray:
    """Totals of players who all have the role's rate: binomial for rates, else Poisson counts (or a scaled Poisson
    with variance = dispersion x mean)."""
    if kind == "rate":
        return rng.binomial(np.asarray(n).astype(int), rate).astype(float)
    return rng.poisson(np.asarray(n) * rate / dispersion) * dispersion


def _z(v):
    return (v - v.mean()) / (v.std() or 1.0)


def _match_rows(con, cfg) -> dict:
    """metric -> player-match rows (match_id, player_id, role, y, n), as the rating counts them."""
    out = {}
    for m in sorted({m for r in cfg.weights for m in cfg.rating_weights(r)}):
        rate = m in cfg.rate_metrics
        roles = sorted(r for r in cfg.weights if m in cfg.rating_weights(r))
        d = shrinkage.metric_frame(con, m, roles, rate, "attack" if m in cfg.defensive_metrics else "weakness",
                                   keep_match=True).to_pandas()
        d["y"] = (d["successes"] if rate else d["value"]).astype(float)
        d["n"] = d["attempts"].astype(float) if rate else d["exposure"] if "exposure" in d else d["minutes"] / 90
        out[m] = d[["match_id", "player_id", "role", "y", "n"]]
    return out


def _by_role(rows, cfg, players: dict, stage: dict) -> dict:
    """role -> (player ids, metrics), each metric with the arrays simplified() needs: filtered once, not per simulation."""
    out = {}
    for role in cfg.weights:
        ids = [p for p, r in players.items() if r == role]
        at = {p: i for i, p in enumerate(ids)}
        metrics = []
        for m, wt in cfg.rating_weights(role).items():
            d = rows[m]
            d = d[(d.role == role) & d.player_id.isin(ids)]
            metrics.append(dict(name=m, weight=wt, level=cfg.weights[role].get(m, 0.0), y=d.y.to_numpy(), n=d.n.to_numpy(),
                                who=d.player_id.map(at).to_numpy(), stage=d.match_id.map(stage).map(rating.STAGE_WEIGHT).to_numpy(),
                                kind="rate" if m in cfg.rate_metrics else "count"))
        out[role] = ids, metrics
    return out


def simplified(by_role: dict, rng=None) -> tuple[pd.Series, pd.Series]:
    """Level and rating without the Bayesian fit: both add two matches of role average, the rating also adds totals,
    goals and the stage weights. With rng the counts are drawn for players who are all equally good."""
    level, rated = [], []
    for ids, metrics in by_role.values():
        a, b = np.zeros(len(ids)), np.zeros(len(ids))
        for m in metrics:
            r0 = m["y"].sum() / m["n"].sum()
            y = m["y"] if rng is None else equal_players(rng, m["n"], r0, m["kind"],
                                                         XG_DISPERSION if m["name"] == "xg" else 1.0)
            y1, n1, yw, nw = (np.bincount(m["who"], v, len(ids)) for v in (y, m["n"], y * m["stage"], m["n"] * m["stage"]))
            k = rating.K_ATTEMPTS if m["kind"] == "rate" else rating.K
            stopping = m["name"] == shrinkage.SHOT_STOPPING
            sign = -1 if stopping else 1
            a += m["level"] * _z(sign * (y1 + k * r0) / (n1 + k))
            b += m["weight"] * (_z(sign * (yw + k * r0) / (nw + k)) + _z(nw - yw if stopping else yw)) / 2
        level.append(pd.Series(a / sum(m["level"] for m in metrics), ids))
        rated.append(pd.Series(b / sum(m["weight"] for m in metrics), ids))
    return pd.concat(level), pd.concat(rated)


def shared_top(a: pd.Series, b: pd.Series, n: int = 20) -> int:
    return len(set(a.nlargest(n).index) & set(b.nlargest(n).index))


def rho(a, b) -> float:
    return float(spearmanr(a, b)[0])


def rho_interval(a, b, rng, draws: int = 1000) -> str:
    a, b = np.asarray(a), np.asarray(b)
    boot = [rho(a[i], b[i]) for i in rng.integers(0, len(a), (draws, len(a)))]
    return "{:.2f} (90% interval {:.2f} to {:.2f})".format(rho(a, b), *np.quantile(boot, [.05, .95]))


def level_or_luck(con, cfg) -> None:
    stage = dict(con.execute("select match_id, stage from matches").fetchall())
    d = con.sql("""select player_id, r.role, r.rating, p.score_mean as score from player_rating r
                   join player_performance p using (player_id) where r.minutes >= $m""",
                params=dict(m=MIN_MINUTES)).pl().to_pandas().set_index("player_id")
    print(f"level v rating, {len(d)} players: {rho(d.score, d.rating):.2f}, shared top 20: {shared_top(d.score, d.rating)}")

    class NoGoals:
        def __getattr__(self, name):
            return getattr(cfg, name)

        def rating_weights(self, role):
            return {m: w for m, w in cfg.rating_weights(role).items() if m not in ("goals", "assists")}

    r = rating._rate(con, NoGoals(), stage).to_pandas().set_index("player_id").rating.reindex(d.index)
    print(f"  without goals and assists: {rho(d.score, r):.2f}, shared top 20: {shared_top(d.score, r)}")

    data, rng = _by_role(_match_rows(con, cfg), cfg, d.role.to_dict(), stage), np.random.default_rng(3)
    a, b = simplified(data)
    sims = [simplified(data, rng) for _ in range(SIMULATIONS)]
    c = np.array([(rho(x, y), shared_top(x, y)) for x, y in sims])
    print(f"  simplified measures on the real data: {rho(a, b):.2f}")
    print("  all players of a role equally good: {:.2f} (90% interval {:.2f} to {:.2f}), shared top 20: {:.1f}".format(
        c[:, 0].mean(), *np.quantile(c[:, 0], [.05, .95]), c[:, 1].mean()))

    ph = con.sql("""select g.role, g.rating as grp, k.rating as ko from player_rating_phase g
                    join player_rating_phase k using (player_id)
                    where g.phase = 'group' and k.phase = 'knockout' order by player_id""").pl().to_pandas()
    gk = ph[ph.role == "GK"]
    print(f"group-stage v knockout rating, {len(ph)} players: {rho_interval(ph.grp, ph.ko, rng)}")
    print(f"  {len(gk)} goalkeepers: {rho_interval(gk.grp, gk.ko, rng)}")


def relative_age(con) -> None:
    have = {r[0] for r in con.execute("select table_name from information_schema.tables").fetchall()}
    p = rae.performance([r for r in rae._ranked(con, have, rae.RANK_MIN_MINUTES) if r["born"]])
    print("role score per year of relative age, {} players: {value:.2f} (90% interval, clustered by team, {lo:.2f} to {hi:.2f})".format(
        p["n"], **p["slope_per_year"]))


def forecasts(con) -> None:
    spec = importlib.util.spec_from_file_location("make_data", Path(__file__).with_name("make_data.py"))
    make_data = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(make_data)
    from u17.models import team_bayes as tb

    rank = dict(con.execute("select team_id, fifa_rank from nation_context").fetchall())
    games = con.execute("""select home_id, away_id, home_goals, away_goals, pens_home, pens_away, stage, kickoff_utc
                           from matches where status = 'finished' and home_goals is not null""").fetchall()
    r = ranking_record([g[:7] for g in games], rank)
    print(f"better FIFA ranking: won {r['won']} of {r['decided']}, advanced in {r['advanced']} of {r['knockout']}")

    # the ranking as a forecast: goals ~ Poisson(exp(mu + beta x difference in -log rank)), fitted before the tournament
    past = [m for m in con.execute("""select home_team_id, away_team_id, home_goals, away_goals from prior_matches
                                      where home_team_id is not null and away_team_id is not null""").fetchall()
            if m[0] in rank and m[1] in rank]
    diff = np.array([math.log(rank[a]) - math.log(rank[h]) for h, a, *_ in past])
    hg, ag = np.array([m[2] for m in past]), np.array([m[3] for m in past])
    mu, beta = minimize(lambda x: -(poisson.logpmf(hg, np.exp(x[0] + x[1] * diff)).sum()
                                    + poisson.logpmf(ag, np.exp(x[0] - x[1] * diff)).sum()), [.2, .2],
                        method="Nelder-Mead").x

    def by_rank(h, a):
        gap, goals = math.log(rank[a]) - math.log(rank[h]), np.arange(12)
        m = np.outer(poisson.pmf(goals, math.exp(mu + beta * gap)), poisson.pmf(goals, math.exp(mu - beta * gap)))
        return np.tril(m, -1).sum() / m.sum(), np.trace(m) / m.sum(), np.triu(m, 1).sum() / m.sum()

    # forecast_games goes checkpoint by checkpoint and keeps the order of the matches query inside each one
    model, cps, order = make_data.forecast_games(con), tb.checkpoints(con), []
    for cp, nxt in zip(cps, [c.cutoff_utc for c in cps[1:]] + [None]):
        order += [g for g in games if tb._ts(g[7]) >= cp.cutoff_utc and (nxt is None or tb._ts(g[7]) < nxt)]
    assert [(g[2], g[3]) for g in order] == [(m["home_goals"], m["away_goals"]) for m in model]
    result = [0 if g[2] > g[3] else 1 if g[2] == g[3] else 2 for g in order]
    ours = np.array([-math.log(m["p"][k]) for m, k in zip(model, result)])
    theirs = np.array([-math.log(by_rank(g[0], g[1])[k]) for g, k in zip(order, result)])
    gap = ours - theirs
    boot = gap[np.random.default_rng(0).integers(0, len(gap), (4000, len(gap)))].mean(1)
    print("log loss: model {:.2f}, ranking {:.2f} (fitted on {} matches), difference {:.2f} (90% interval {:.2f} to {:.2f})".format(
        ours.mean(), theirs.mean(), len(past), gap.mean(), *np.quantile(boot, [.05, .95])))


if __name__ == "__main__":
    con, cfg = duckdb.connect(str(DB), read_only=True), load_config()
    level_or_luck(con, cfg)
    relative_age(con)
    forecasts(con)

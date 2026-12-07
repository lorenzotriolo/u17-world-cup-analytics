"""Scouting context for every player: production split by opponent strength, share of the team's attacking
play, and the most similar profiles in the same role.

- Opponent tiers: the 48 teams split in half by the Bayesian team strength (`team_strength.overall`): "top" and
  "low". A player's per-90 production is summed separately against each half. Raw counts, not shrunk: the split
  answers "where did the numbers come from?", the shrunk score answers "how good is he?".
  Only count metrics are split; success rates (config `rate_metrics`) would need their attempts.
- Team share: the player's total over the tournament divided by his team's total in the same matches.
- Similar profiles: within a role, each metric of the role's profile (config/roles.toml) is standardised across the
  role's players using the shrunk per-90 estimates (`player_metric_post.mean_p90`); similarity is the cosine between
  two players' standardised vectors. Candidates need `min_minutes`.
"""

from __future__ import annotations

from collections import defaultdict

import duckdb
import numpy as np
import polars as pl

from u17 import db
from u17.models.roles import RolesConfig, load_config

SHARE_METRICS = ("total_shots", "chances_created", "touches_opp_box", "big_chances_created", "goals", "assists")
SIMILAR_K = 5
SIMILAR_MIN_MINUTES = 90


def opponent_tiers(con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    rows = con.execute("select team_id, overall from team_strength order by overall desc, team_id").fetchall()
    half = (len(rows) + 1) // 2
    return {t: "top" if i < half else "low" for i, (t, _) in enumerate(rows)}


def _per_match(con) -> tuple[dict, dict, dict]:
    """minutes[(player, match)], values[(player, match)][metric], team of each player, opponent of each appearance.
    FotMob counts plus the per-match `xg` of our shot model (source 'xg')."""
    team = dict(con.execute("select player_id, team_id from players").fetchall())
    opp = {}
    for mid, h, a in con.execute("select match_id, home_id, away_id from matches where status = 'finished'").fetchall():
        opp[(mid, h)], opp[(mid, a)] = a, h
    minutes, values = {}, defaultdict(dict)
    for mid, pid, metric, v in con.execute(
            "select match_id, player_id, metric, value from player_match_stats where source in ('fotmob', 'xg')").fetchall():
        if (mid, team.get(pid)) not in opp or v is None:
            continue
        if metric == "minutes_played":
            minutes[(pid, mid)] = float(v)
        else:
            values[(pid, mid)][metric] = float(v)
    return minutes, values, {k: (team.get(k[0]), opp[(k[1], team.get(k[0]))]) for k in minutes}


def splits(con: duckdb.DuckDBPyConnection, cfg: RolesConfig | None = None) -> pl.DataFrame:
    cfg = cfg or load_config()
    tiers = opponent_tiers(con)
    role = dict(con.execute("select player_id, role from player_performance").fetchall())
    minutes, values, sides = _per_match(con)
    mins: dict[tuple, float] = defaultdict(float)
    sums: dict[tuple, float] = defaultdict(float)
    for (pid, mid), m in minutes.items():
        if m <= 0 or pid not in role:
            continue
        tier = tiers.get(sides[(pid, mid)][1])
        if tier is None:
            continue
        mins[(pid, tier)] += m
        for metric in cfg.weights.get(role[pid], {}):
            if metric not in cfg.rate_metrics:
                sums[(pid, tier, metric)] += values[(pid, mid)].get(metric, 0.0)
    rows = [dict(player_id=pid, tier=tier, metric=metric, minutes=mins[(pid, tier)],
                 p90=round(90 * s / mins[(pid, tier)], 3))
            for (pid, tier, metric), s in sums.items()]
    return pl.DataFrame(rows, schema=dict(player_id=pl.Utf8, tier=pl.Utf8, metric=pl.Utf8, minutes=pl.Float64,
                                          p90=pl.Float64))


def team_share(con: duckdb.DuckDBPyConnection) -> pl.DataFrame:
    minutes, values, sides = _per_match(con)
    own: dict[tuple, float] = defaultdict(float)
    team_tot: dict[tuple, float] = defaultdict(float)
    for key, m in minutes.items():
        if m <= 0:
            continue
        pid, team = key[0], sides[key][0]
        for metric in SHARE_METRICS:
            v = values[key].get(metric, 0.0)
            own[(pid, team, metric)] += v
            team_tot[(team, metric)] += v
    rows = [dict(player_id=pid, metric=metric, value=v, team_value=team_tot[(team, metric)],
                 share=round(v / team_tot[(team, metric)], 4))
            for (pid, team, metric), v in own.items() if team_tot[(team, metric)] > 0]
    return pl.DataFrame(rows, schema=dict(player_id=pl.Utf8, metric=pl.Utf8, value=pl.Float64,
                                          team_value=pl.Float64, share=pl.Float64))


def similar(con: duckdb.DuckDBPyConnection, cfg: RolesConfig | None = None, k: int = SIMILAR_K,
            min_minutes: float = SIMILAR_MIN_MINUTES) -> pl.DataFrame:
    cfg = cfg or load_config()
    role = dict(con.execute("select player_id, role from player_performance").fetchall())
    mins = dict(con.execute("""select player_id, sum(value) from player_match_stats
                               where source = 'fotmob' and metric = 'minutes_played' group by 1""").fetchall())
    post: dict[str, dict[str, float]] = defaultdict(dict)
    for pid, metric, v in con.execute("select player_id, metric, mean_p90 from player_metric_post").fetchall():
        post[pid][metric] = v
    rows = []
    for r, weights in cfg.weights.items():
        metrics = sorted(weights)
        ids = [p for p in post if role.get(p) == r and all(m in post[p] for m in metrics)]
        if len(ids) < 2:
            continue
        x = np.array([[post[p][m] for m in metrics] for p in ids])
        sd = x.std(axis=0)
        z = (x - x.mean(axis=0)) / np.where(sd > 0, sd, 1)
        norm = np.linalg.norm(z, axis=1)
        cos = (z @ z.T) / np.outer(np.where(norm > 0, norm, 1), np.where(norm > 0, norm, 1))
        ok = np.array([(mins.get(p) or 0) >= min_minutes for p in ids])
        for i, p in enumerate(ids):
            cand = [j for j in np.argsort(-cos[i], kind="stable") if j != i and ok[j]][:k]
            rows += [dict(player_id=p, rank=n + 1, other_id=ids[j], similarity=round(float(cos[i, j]), 3))
                     for n, j in enumerate(cand)]
    return pl.DataFrame(rows, schema=dict(player_id=pl.Utf8, rank=pl.Int32, other_id=pl.Utf8, similarity=pl.Float64))


def run(con: duckdb.DuckDBPyConnection, cfg: RolesConfig | None = None) -> None:
    cfg = cfg or load_config()
    db.replace(con, "player_splits", splits(con, cfg))
    db.replace(con, "player_share", team_share(con))
    db.replace(con, "player_similar", similar(con, cfg))

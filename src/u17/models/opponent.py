"""Team strength from match scores: independent Poisson goals on a neutral venue.

log λ(home goals) = μ + attack_home − defense_away, and the mirror for away goals. Higher defense = concedes less.
Penalized MLE: a ridge pulls attack and defense toward a prior β·z, where z is the standardized
−log(senior FIFA rank) — so a team without games gets exactly its prior. Shoot-out goals are excluded.
"""

from __future__ import annotations

import math

import duckdb
import numpy as np
import polars as pl
from scipy.optimize import minimize

from u17 import db


def prior(ranks: dict[str, int | None], beta: float = 0.3) -> dict[str, float]:
    known = {t: -math.log(r) for t, r in ranks.items() if r}
    if not known:
        return {t: 0.0 for t in ranks}
    v = np.array(list(known.values()))
    mu, sd = v.mean(), v.std() or 1.0
    return {t: beta * (known[t] - mu) / sd if t in known else 0.0 for t in ranks}


def fit(con: duckdb.DuckDBPyConnection, beta: float = 0.3, ridge: float = 2.0) -> None:
    teams = [t for (t,) in con.execute("select team_id from teams order by 1").fetchall()]
    ranks = dict(con.execute("select team_id, fifa_rank from nation_context").fetchall())
    p = prior({t: ranks.get(t) for t in teams}, beta)
    idx = {t: i for i, t in enumerate(teams)}
    games = con.execute("select home_id, away_id, home_goals, away_goals from matches "
                        "where status = 'finished' and home_goals is not null").fetchall()
    games = [g for g in games if g[0] in idx and g[1] in idx]
    n = len(teams)
    h = np.array([idx[g[0]] for g in games], dtype=int)
    a = np.array([idx[g[1]] for g in games], dtype=int)
    hg = np.array([g[2] for g in games], dtype=float)
    ag = np.array([g[3] for g in games], dtype=float)
    pv = np.array([p[t] for t in teams])

    def loss(x):
        mu, att, de = x[0], x[1:n + 1], x[n + 1:]
        lh, la = mu + att[h] - de[a], mu + att[a] - de[h]
        nll = np.sum(np.exp(lh) - hg * lh) + np.sum(np.exp(la) - ag * la)
        pen = ridge * (np.sum((att - pv) ** 2) + np.sum((de - pv) ** 2))
        eh, ea = np.exp(lh), np.exp(la)
        g = np.zeros_like(x)
        g[0] = np.sum(eh - hg) + np.sum(ea - ag)
        ga, gd = np.zeros(n), np.zeros(n)
        np.add.at(ga, h, eh - hg); np.add.at(ga, a, ea - ag)
        np.add.at(gd, a, -(eh - hg)); np.add.at(gd, h, -(ea - ag))
        g[1:n + 1] = ga + 2 * ridge * (att - pv)
        g[n + 1:] = gd + 2 * ridge * (de - pv)
        return nll + pen, g

    mean_goals = (hg.sum() + ag.sum()) / max(2 * len(games), 1)
    x0 = np.concatenate([[math.log(max(mean_goals, 0.1))], pv, pv])
    x = minimize(loss, x0, jac=True, method="L-BFGS-B").x if games else x0
    att, de = x[1:n + 1], x[n + 1:]
    db.replace(con, "team_strength", pl.DataFrame(dict(team_id=teams, attack=att, defense=de, overall=att + de),
                                                  schema=dict(team_id=pl.Utf8, attack=pl.Float64,
                                                              defense=pl.Float64, overall=pl.Float64)))

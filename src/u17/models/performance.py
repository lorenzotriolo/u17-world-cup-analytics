"""Role performance score from posterior draws.

Per draw and per role: z-score each metric across the role's players, then a weighted mean of the z-scores
(weights from config/roles.toml). Uncertainty in the metrics flows into the score through the draws.
p_top20 = share of draws in which the player is at or above the role's 80th percentile for that draw.
A player without draws for a metric (e.g. no attempts for a rate) counts as the role average (z = 0) on it.
"""

from __future__ import annotations

import duckdb
import numpy as np
import polars as pl

from u17 import db
from u17.models.roles import RolesConfig, load_config


def _role_tensor(draws: pl.DataFrame, players: list[str], metrics: list[str]) -> np.ndarray:
    """(n_draws, n_players, n_metrics), NaN where a player has no draws for a metric."""
    n_draws = int(draws["draw"].max()) + 1
    pi = {p: i for i, p in enumerate(players)}
    mi = {m: i for i, m in enumerate(metrics)}
    t = np.full((n_draws, len(players), len(metrics)), np.nan)
    d = draws.filter(pl.col("player_id").is_in(players) & pl.col("metric").is_in(metrics))
    t[d["draw"].to_numpy(), [pi[p] for p in d["player_id"].to_list()], [mi[m] for m in d["metric"].to_list()]] = \
        d["value"].to_numpy()
    return t


def run(con: duckdb.DuckDBPyConnection, cfg: RolesConfig | None = None) -> None:
    cfg = cfg or load_config()
    draws = con.sql("select player_id, metric, draw, value from player_metric_draws").pl()
    roles = con.sql("select player_id, role from player_roles").pl()
    have = set(draws["player_id"].unique().to_list())
    perf_rows, z_rows = [], []
    for role, weights in cfg.weights.items():
        players = sorted(p for p in roles.filter(pl.col("role") == role)["player_id"].to_list() if p in have)
        metrics = [m for m in weights if m in set(draws["metric"].unique().to_list())]
        if len(players) < 2 or not metrics:
            continue
        t = _role_tensor(draws, players, metrics)
        mean = np.nanmean(t, axis=1, keepdims=True)
        sd = np.nanstd(t, axis=1, keepdims=True)
        z = np.where(sd > 0, (t - mean) / np.where(sd > 0, sd, 1), 0.0)
        z = np.nan_to_num(z, nan=0.0)
        w = np.array([weights[m] for m in metrics])
        score = (z * w).sum(axis=2) / w.sum()  # (draws, players)
        p80 = np.quantile(score, 0.8, axis=1, keepdims=True)
        top = (score >= p80).mean(axis=0)
        for j, pid in enumerate(players):
            perf_rows.append(dict(player_id=pid, role=role, score_mean=float(score[:, j].mean()),
                                  score_lo90=float(np.quantile(score[:, j], 0.05)),
                                  score_hi90=float(np.quantile(score[:, j], 0.95)), p_top20=float(top[j])))
            for k, m in enumerate(metrics):
                z_rows.append(dict(player_id=pid, role=role, metric=m, z_mean=float(z[:, j, k].mean())))
    db.replace(con, "player_performance", pl.DataFrame(perf_rows, schema=dict(
        player_id=pl.Utf8, role=pl.Utf8, score_mean=pl.Float64, score_lo90=pl.Float64, score_hi90=pl.Float64,
        p_top20=pl.Float64)))
    db.replace(con, "player_metric_z", pl.DataFrame(z_rows, schema=dict(
        player_id=pl.Utf8, role=pl.Utf8, metric=pl.Utf8, z_mean=pl.Float64)))

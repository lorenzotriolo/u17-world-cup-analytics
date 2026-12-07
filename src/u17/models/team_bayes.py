"""Bayesian team strength for the tournament simulation.

Goals are independent Poisson on a neutral venue: log λ_home = μ + att_home − def_away (and the mirror).
Hierarchical prior: att_i ~ Normal(X_i · w_att, σ_att), def_i likewise, with X = standardized covariates
(senior FIFA rank, U17 World Cup history, squad club quality). The weights are learned from the data:
pre-tournament results (time-decayed, friendlies down-weighted) plus this tournament's matches up to a cut-off.

A checkpoint is a moment of the tournament (before kick-off, after each group matchday, after each knockout
round). Past checkpoints never change, so their posterior draws are cached as .npz files.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import math
import re
from dataclasses import dataclass
from pathlib import Path

import duckdb
import numpy as np
import polars as pl

COVARIATES = ("senior", "history", "squad")
KO_STAGES = ("r32", "r16", "qf", "sf", "final")
MATCH_HOURS = 4  # a round is over this long after its last kickoff


@dataclass
class Checkpoint:
    key: str
    label_key: str
    cutoff_utc: dt.datetime


@dataclass
class Posterior:
    team_ids: list[str]
    mu: np.ndarray   # (draws,)
    att: np.ndarray  # (draws, teams)
    de: np.ndarray   # (draws, teams)

    def index(self) -> dict[str, int]:
        return {t: i for i, t in enumerate(self.team_ids)}


def _ts(x) -> dt.datetime:
    if isinstance(x, dt.datetime):
        return x.replace(tzinfo=None)
    return dt.datetime.fromisoformat(str(x)[:19])


def checkpoints(con: duckdb.DuckDBPyConnection) -> list[Checkpoint]:
    rows = con.execute("select stage, round_label, kickoff_utc, status from matches").fetchall()
    if not rows:
        return []
    first = min(_ts(r[2]) for r in rows)
    out = [Checkpoint("pre", "sim.cp_pre", first)]
    rounds: list[tuple[str, str, list]] = [(f"g{lbl}", f"sim.cp_g{lbl}", [r for r in rows if r[0] == "group" and r[1] == lbl])
                                           for lbl in ("1", "2", "3")]
    rounds += [(s, f"sim.cp_{s}", [r for r in rows if r[0] == s]) for s in KO_STAGES]
    for key, label, ms in rounds:
        if not ms or not all(m[3] == "finished" for m in ms):
            break
        out.append(Checkpoint(key, label, max(_ts(m[2]) for m in ms) + dt.timedelta(hours=MATCH_HOURS)))
    return out


def match_data(con: duckdb.DuckDBPyConnection, cutoff: dt.datetime, half_life: float = 12,
               friendly: float = 0.5, goal_weight: float = 1.0) -> pl.DataFrame:
    """Weighted results known at `cutoff`: pre-tournament matches plus tournament matches finished before it.

    goal_weight < 1 replaces a tournament team's goals with goal_weight·goals + (1 − goal_weight)·xG where the
    match has xG (table team_match_xg); pre-tournament results have no shot data and keep their goals.
    """
    first = _ts(con.execute("select min(kickoff_utc) from matches").fetchone()[0])
    rows = []
    have = {r[0] for r in con.execute("select table_name from information_schema.tables").fetchall()}
    xg: dict[tuple[str, str], float] = {}
    if goal_weight < 1 and "team_match_xg" in have:
        xg = {(m, t): v for m, t, v in con.execute("select match_id, team_id, xg from team_match_xg").fetchall()}
    blend = lambda g, m, t: g if (m, t) not in xg else goal_weight * g + (1 - goal_weight) * xg[(m, t)]  # noqa: E731
    if "prior_matches" in have:
        for d, hss, ass, hid, aid, hg, ag, kind in con.execute(
                "select date, home_ss, away_ss, home_team_id, away_team_id, home_goals, away_goals, kind "
                "from prior_matches").fetchall():
            day = d if isinstance(d, dt.date) else dt.date.fromisoformat(str(d))
            if day >= first.date():
                continue
            age = (first.date() - day).days / 30.44
            w = 0.5 ** (age / half_life) * (friendly if kind in ("friendly", "youth_other") else 1.0)
            rows.append(dict(home=hid or f"ss:{hss}", away=aid or f"ss:{ass}", hg=int(hg), ag=int(ag), weight=w))
    for mid, h, a, hg, ag, k in con.execute(
            "select match_id, home_id, away_id, home_goals, away_goals, kickoff_utc from matches "
            "where status = 'finished' and home_goals is not null").fetchall():
        if _ts(k) < cutoff:
            rows.append(dict(home=h, away=a, hg=blend(int(hg), mid, h), ag=blend(int(ag), mid, a), weight=1.0))
    goal_type = pl.Float64 if xg else pl.Int64  # goals-only data keeps integer columns (and its cache keys)
    return pl.DataFrame(rows, schema=dict(home=pl.Utf8, away=pl.Utf8, hg=goal_type, ag=goal_type,
                                          weight=pl.Float64))


def _z(values: dict[str, float]) -> dict[str, float]:
    if len(values) < 2:
        return {k: 0.0 for k in values}
    v = np.array(list(values.values()), dtype=float)
    sd = v.std() or 1.0
    return {k: float((x - v.mean()) / sd) for k, x in values.items()}


def covariates(con: duckdb.DuckDBPyConnection) -> pl.DataFrame:
    """One row per tournament team; a covariate that is unknown for a team is 0 (the tournament average)."""
    have = {r[0] for r in con.execute("select table_name from information_schema.tables").fetchall()}
    teams = [t for (t,) in con.execute("select team_id from teams order by 1").fetchall()]
    senior, history, squad = {}, {}, {}
    if "nation_context" in have:
        for t, rank, apps in con.execute("select team_id, fifa_rank, u17_appearances from nation_context").fetchall():
            if rank:
                senior[t] = -math.log(rank)
            if apps is not None:
                history[t] = float(apps)
    if {"squad_list", "squad_links", "players"} <= have:
        from u17.models.obscurity import _read_csv, club_tier

        pats = [(re.compile(r["club_pattern"]), int(r["tier"])) for r in _read_csv(Path("config/club_tiers.csv"))]
        tally: dict[str, list[int]] = {}
        for t, club in con.execute("select p.team_id, s.club from players p join squad_links k using (player_id) "
                                   "join squad_list s on s.team_code = k.team_code and s.number = k.number").fetchall():
            tier = club_tier(club, None, {}, pats)  # known academies only
            tally.setdefault(t, []).append(1 if tier and tier <= 2 else 0)
        squad = {t: sum(v) / len(v) for t, v in tally.items() if v}
    zs = [_z({t: v for t, v in d.items() if t in teams}) for d in (senior, history, squad)]
    return pl.DataFrame(dict(team_id=teams, **{name: [z.get(t, 0.0) for t in teams] for name, z in zip(COVARIATES, zs)}))


def fit(data: pl.DataFrame, cov: pl.DataFrame, draws: int = 1000, seed: int = 17) -> Posterior:
    import pymc as pm

    ids = sorted(set(cov["team_id"].to_list()) | set(data["home"].to_list()) | set(data["away"].to_list()))
    idx = {t: i for i, t in enumerate(ids)}
    X = np.zeros((len(ids), len(COVARIATES)))
    for r in cov.iter_rows(named=True):
        X[idx[r["team_id"]]] = [r[c] for c in COVARIATES]
    h = np.array([idx[t] for t in data["home"]], dtype=int)
    a = np.array([idx[t] for t in data["away"]], dtype=int)
    hg, ag = data["hg"].to_numpy(), data["ag"].to_numpy()
    w = data["weight"].to_numpy()
    with pm.Model():
        mu = pm.Normal("mu", math.log(1.3), 0.5)
        w_att = pm.Normal("w_att", 0, 0.5, shape=len(COVARIATES))
        w_def = pm.Normal("w_def", 0, 0.5, shape=len(COVARIATES))
        s_att = pm.HalfNormal("s_att", 0.5)
        s_def = pm.HalfNormal("s_def", 0.5)
        att = pm.Deterministic("att", pm.math.dot(X, w_att) + s_att * pm.Normal("z_att", 0, 1, shape=len(ids)))
        de = pm.Deterministic("de", pm.math.dot(X, w_def) + s_def * pm.Normal("z_def", 0, 1, shape=len(ids)))
        if len(data):
            lh = mu + att[h] - de[a]
            la = mu + att[a] - de[h]
            ll = w * (hg * lh - pm.math.exp(lh)) + w * (ag * la - pm.math.exp(la))
            pm.Potential("lik", ll.sum())
        tr = pm.sample(draws=draws, tune=max(500, draws // 2), chains=2, cores=1, random_seed=seed,
                       progressbar=False, compute_convergence_checks=False)
    post = tr.posterior
    flat = lambda v: post[v].values.reshape(-1, *post[v].values.shape[2:])  # noqa: E731
    return Posterior(ids, flat("mu"), flat("att"), flat("de"))


def _score_matrix(post: Posterior, home: str, away: str, max_goals: int = 12) -> np.ndarray:
    """P(home scores i, away scores j), averaged over posterior draws."""
    from scipy.stats import poisson

    ix = post.index()
    h, a = ix[home], ix[away]
    lh = np.exp(post.mu + post.att[:, h] - post.de[:, a])
    la = np.exp(post.mu + post.att[:, a] - post.de[:, h])
    g = np.arange(max_goals + 1)
    ph, pa = poisson.pmf(g[None, :], lh[:, None]), poisson.pmf(g[None, :], la[:, None])
    m = np.einsum("di,dj->ij", ph, pa) / len(lh)
    return m / m.sum()


def outcome_probs(post: Posterior, home: str, away: str) -> tuple[float, float, float]:
    """(home win, draw, away win) after 90 minutes."""
    m = _score_matrix(post, home, away)
    return float(np.tril(m, -1).sum()), float(np.trace(m)), float(np.triu(m, 1).sum())


def backtest(con: duckdb.DuckDBPyConnection, weights=(1.0, 0.5, 0.0), half_life: float = 12,
             friendly: float = 0.5, draws: int = 500, seed: int = 17) -> dict[float, dict]:
    """Out-of-sample check of the goals/xG blend: at every checkpoint after the first matchday, fit on what was
    known then and score the next round's matches (1X2 log loss and mean log-probability of the exact score).
    The pre-tournament checkpoint is skipped: it has no tournament matches, so every blend fits the same data."""
    cps = checkpoints(con)
    cov = covariates(con)
    games = con.execute("select home_id, away_id, home_goals, away_goals, kickoff_utc from matches "
                        "where status = 'finished' and home_goals is not null").fetchall()
    out = {}
    for w in weights:
        ll, sl = [], []
        for cp, nxt in zip(cps[1:], cps[2:]):
            window = [g for g in games if cp.cutoff_utc <= _ts(g[4]) < nxt.cutoff_utc]
            if not window:
                continue
            post = fit(match_data(con, cp.cutoff_utc, half_life, friendly, goal_weight=w), cov, draws=draws,
                       seed=seed)
            for h, a, hg, ag, _ in window:
                p = outcome_probs(post, h, a)
                ll.append(-np.log(max(p[0 if hg > ag else 1 if hg == ag else 2], 1e-12)))
                m = _score_matrix(post, h, a)
                sl.append(np.log(max(m[min(hg, m.shape[0] - 1), min(ag, m.shape[1] - 1)], 1e-12)))
        out[w] = dict(n=len(ll), log_loss=float(np.mean(ll)) if ll else float("nan"),
                      score_loglik=float(np.mean(sl)) if sl else float("nan"))
    return out


CACHE_VERSION = 1  # bump when the model itself changes


def save(post: Posterior, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, team_ids=np.array(post.team_ids), mu=post.mu, att=post.att, de=post.de)


def load(path: Path) -> Posterior:
    z = np.load(path, allow_pickle=False)
    return Posterior([str(t) for t in z["team_ids"]], z["mu"], z["att"], z["de"])


def _inputs(con, cp, half_life, friendly):
    return match_data(con, cp.cutoff_utc, half_life, friendly), covariates(con)


def _key(data: pl.DataFrame, cov: pl.DataFrame, draws: int, seed: int) -> str:
    h = hashlib.sha256()
    for part in (data.write_csv(), cov.write_csv(), f"{draws},{seed},{CACHE_VERSION}"):
        h.update(part.encode())
    return h.hexdigest()[:12]


def cache_path(con: duckdb.DuckDBPyConnection, cp: Checkpoint, cache_dir: Path, half_life: float = 12,
               friendly: float = 0.5, draws: int = 1000, seed: int = 17) -> Path:
    """Cache file for a checkpoint: its name carries a hash of the data, covariates and settings it was fitted on."""
    return Path(cache_dir) / f"{cp.key}-{_key(*_inputs(con, cp, half_life, friendly), draws, seed)}.npz"


def posterior(con: duckdb.DuckDBPyConnection, cp: Checkpoint, cache_dir: Path, latest: bool,
              half_life: float = 12, friendly: float = 0.5, draws: int = 1000, seed: int = 17) -> Posterior:
    """Cached posterior for a past checkpoint, refitted when its inputs or settings change; the latest checkpoint
    is always refitted (its data can still grow)."""
    data, cov = _inputs(con, cp, half_life, friendly)
    path = Path(cache_dir) / f"{cp.key}-{_key(data, cov, draws, seed)}.npz"
    if path.exists() and not latest:
        return load(path)
    post = fit(data, cov, draws=draws, seed=seed)
    for old in Path(cache_dir).glob(f"{cp.key}*.npz"):  # drop fits on outdated inputs
        if old.stem == cp.key or old.stem.startswith(f"{cp.key}-"):
            old.unlink()
    save(post, path)
    return post

"""Hierarchical shrinkage of per-player metrics, adjusted for opponent strength.

Count metric, match k of player i in role r:
    y_ik ~ Poisson(exposure_ik · exp(η_ik)),  η_ik = μ_r + σ_r·z_i + γ·opp_weakness_k
exposure = minutes / 90, scaled by the opponent's possession for defensive volume (see metric_frame); for the
keepers' shot stopping (value = goals conceded) it is the goals expected from the shots on target faced, and
the reported value is goals prevented = 1 − exp(μ_r + σ_r·z_i).
Rate metric: successes_ik ~ Binomial(attempts_ik, logit⁻¹(η_ik)), same η.
Matches of the same player vary more than chance for some metrics (passes) and less for others (xG, a sum of small
probabilities), so each observation's log-likelihood is divided by φ, the variance of the metric in that role relative
to a Poisson or binomial count (see dispersion; a quasi-likelihood, φ = 1 gives the plain model).
z_i ~ N(0, 1), μ_r ~ N(empirical role level, 1), σ_r ~ HalfNormal(0.5), γ ~ N(0, 0.5).
The reported value is evaluated at an average opponent (opp_weakness = 0): exp(μ_r + σ_r·z_i) per 90
for counts, logit⁻¹(μ_r + σ_r·z_i) for rates. Few minutes ⇒ z_i stays near 0 ⇒ value near the role mean.
"""

from __future__ import annotations

import logging

import duckdb
import numpy as np
import polars as pl
import pymc as pm
from scipy.optimize import minimize_scalar

from u17 import db
from u17.config import load_settings
from u17.models.roles import load_config

log = logging.getLogger(__name__)
ADVI_ITERATIONS = 20_000
N_DRAWS_STORED = 200
MIN_DISPERSION = 0.2       # floor of φ: a few identical matches do not make a metric certain
MIN_REPEATS = 20           # matches beyond each player's first needed to measure φ in a role, else φ = 1


def _index(values: list[str]) -> tuple[list[str], dict[str, int]]:
    uniq = list(dict.fromkeys(values))
    return uniq, {v: i for i, v in enumerate(uniq)}


def _observed(df: pl.DataFrame, kind: str) -> tuple[np.ndarray, np.ndarray]:
    """(y, n) per row: value and exposure for counts, successes and attempts for rates. Exposure is minutes / 90 by
    default; a frame can bring its own (possession-scaled defending, expected saves)."""
    if kind == "rate":
        return df["successes"].to_numpy().astype(float), df["attempts"].to_numpy().astype(float)
    exposure = df["exposure"] if "exposure" in df.columns else df["minutes"] / 90.0
    return df["value"].to_numpy().astype(float), exposure.to_numpy().astype(float)


def dispersion(df: pl.DataFrame, kind: str) -> dict[str, float]:
    """φ per role: how much a player's matches vary around his own average (adjusted for the opponent), relative to a
    Poisson count or a binomial with the same mean. 1 = pure chance, above 1 = matches differ for other reasons too."""
    y, n = _observed(df, kind)
    role, opp = df["role"].to_numpy(), df["opp_weakness"].to_numpy().astype(float)
    _, ix = np.unique(df["player_id"].to_numpy(), return_inverse=True)
    own_y = np.bincount(ix, y)

    def share(gamma: float) -> np.ndarray:  # of the player's own total that this match should make up
        e = n * np.exp(gamma * opp)
        return e / np.maximum(np.bincount(ix, e)[ix], 1e-12)

    def expected(gamma: float) -> np.ndarray:
        m = own_y[ix] * share(gamma)
        return np.minimum(m, n) if kind == "rate" else m

    def loss(gamma: float) -> float:
        m = expected(gamma)
        return float((m - y * np.log(np.maximum(m, 1e-12))).sum())

    gamma = minimize_scalar(loss, bounds=(-1.5, 1.5), method="bounded").x
    m = expected(gamma)
    var = m * (1 - m / np.maximum(n, 1e-12)) if kind == "rate" else m
    out = {}
    for r in dict.fromkeys(role.tolist()):
        rows = role == r
        chance = (var * (1 - share(gamma)))[rows].sum()
        repeats = rows.sum() - len(np.unique(ix[rows]))
        out[r] = (max(float(((y - m) ** 2)[rows].sum() / chance), MIN_DISPERSION)
                  if repeats >= MIN_REPEATS and chance > 0 else 1.0)
    return out


def _fit(df: pl.DataFrame, kind: str, method: str, draws: int, seed: int):
    players, pidx = _index(df["player_id"].to_list())
    roles, ridx = _index(df["role"].to_list())
    first_role = df.unique("player_id", keep="first", maintain_order=True)
    player_role = np.array([ridx[r] for r in first_role["role"].to_list()])
    obs_player = np.array([pidx[p] for p in df["player_id"].to_list()])
    opp = df["opp_weakness"].to_numpy().astype(float)

    y, n = _observed(df, kind)
    phi = dispersion(df, kind)
    log.info("dispersion %s", {r: round(v, 2) for r, v in phi.items()})
    weight = np.array([1.0 / phi[r] for r in df["role"].to_list()])
    init = np.zeros(len(roles))
    for r, i in ridx.items():
        m = df["role"].to_numpy() == r
        level = y[m].sum() / max(n[m].sum(), 1e-9)
        if kind == "count":
            init[i] = np.log(max(level, 1e-3))
        else:
            p = np.clip(level, 0.02, 0.98)
            init[i] = np.log(p / (1 - p))

    with pm.Model(coords={"player": players, "role": roles}):
        mu = pm.Normal("mu", mu=init, sigma=1.0, dims="role")
        sigma = pm.HalfNormal("sigma", sigma=0.5, dims="role")
        z = pm.Normal("z", 0.0, 1.0, dims="player")
        gamma = pm.Normal("gamma", 0.0, 0.5)
        theta = mu[player_role] + sigma[player_role] * z
        eta = theta[obs_player] + gamma * opp
        # Poisson and binomial log-likelihoods without the terms that do not depend on the parameters; written out
        # because of the weights and because totals can be continuous (xG).
        if kind == "count":
            pm.Potential("y", (weight * (y * eta - n * pm.math.exp(eta))).sum())
            pm.Deterministic("player_value", pm.math.exp(theta), dims="player")
        else:
            pm.Potential("y", (weight * (y * eta - n * pm.math.log1pexp(eta))).sum())
            pm.Deterministic("player_value", pm.math.invlogit(theta), dims="player")
        if method == "advi":
            approx = pm.fit(n=ADVI_ITERATIONS, method="advi", random_seed=seed, progressbar=False)
            return approx.sample(draws, random_seed=seed)
        return pm.sample(draws=draws, tune=1000, chains=2, nuts_sampler="nutpie", random_seed=seed,
                         progressbar=False)


def fit_count_metric(df: pl.DataFrame, method: str = "nuts", draws: int = 1000, seed: int = 17):
    """df: player_id, role, minutes, value, opp_weakness (one row per player-match)."""
    return _fit(df, "count", method, draws, seed)


def fit_rate_metric(df: pl.DataFrame, method: str = "nuts", draws: int = 1000, seed: int = 17):
    """df: player_id, role, minutes, successes, attempts, opp_weakness."""
    return _fit(df, "rate", method, draws, seed)


def _player_draws(idata, player_ids: list[str]) -> np.ndarray:
    """(n_draws, n_players) posterior of player_value, columns in player_ids order."""
    da = idata.posterior["player_value"]
    arr = np.asarray(da.values)
    arr = arr.reshape(-1, arr.shape[-1])
    coords = [str(p) for p in da.coords["player"].values]
    col = {p: i for i, p in enumerate(coords)}
    return arr[:, [col[p] for p in player_ids]]


def _metric_draws(idata, player_ids: list[str], metric: str) -> np.ndarray:
    a = _player_draws(idata, player_ids)
    return goals_prevented(a) if metric == SHOT_STOPPING else a


def summarize(idata, player_ids: list[str], metric: str = "") -> pl.DataFrame:
    a = _metric_draws(idata, player_ids, metric)
    return pl.DataFrame(dict(player_id=player_ids, metric=[metric] * len(player_ids), mean_p90=a.mean(0),
                             lo90=np.quantile(a, 0.05, axis=0), hi90=np.quantile(a, 0.95, axis=0)))


def draws(idata, player_ids: list[str], metric: str = "", n: int = N_DRAWS_STORED) -> pl.DataFrame:
    a = _metric_draws(idata, player_ids, metric)
    keep = np.linspace(0, a.shape[0] - 1, n).round().astype(int)
    a = a[keep]
    return pl.DataFrame(dict(
        player_id=np.tile(np.array(player_ids, dtype=object), n).tolist(),
        metric=[metric] * (n * len(player_ids)),
        draw=np.repeat(np.arange(n), len(player_ids)).tolist(),
        value=a.reshape(-1).tolist(),
    ))


METRIC_SOURCES = {"xg": "xg"}  # player_match_stats.source of metrics not taken from FotMob (models.xg)

# Keepers: goals conceded against the goals expected from the shots on target faced (fitted as a count with
# that expectation as exposure), reported as goals prevented = 1 - conceded / expected, so higher is better.
SHOT_STOPPING = "shot_stopping"


def goals_prevented(ratio: np.ndarray) -> np.ndarray:
    """Goals conceded per expected goal -> share of the expected goals the keeper kept out."""
    return 1.0 - ratio


def on_target_goal_prob(xg: np.ndarray, goal: np.ndarray) -> np.ndarray:
    """P(goal | shot on target): logit p = a + b·logit(xG), fitted on the tournament's shots on target.
    Our xG is for every shot, so on target it underrates the chance of a goal. Falls back to the raw xG with
    too few shots or no goals (or only goals), and to a flat rate if the fit slopes the wrong way."""
    xg = np.clip(np.asarray(xg, dtype=float), 1e-4, 1 - 1e-4)
    y = np.asarray(goal, dtype=float)
    if len(y) < 5 or y.sum() == 0 or y.sum() == len(y):
        return xg
    x = np.column_stack([np.ones_like(xg), np.log(xg / (1 - xg))])
    beta = np.zeros(2)
    for _ in range(100):  # Newton / IRLS
        p = 1 / (1 + np.exp(-x @ beta))
        h = x.T @ (x * (p * (1 - p))[:, None]) + 1e-9 * np.eye(2)
        step = np.linalg.solve(h, x.T @ (y - p))
        beta += step
        if np.abs(step).max() < 1e-10:
            break
    if beta[1] < 0:
        return np.full_like(xg, y.mean())
    return 1 / (1 + np.exp(-x @ beta))


DERIVED_RATES = {
    # name: (successes metric, failures metric) -> attempts = successes + failures
    "save_rate": ("saves", "goals_conceded"),
}


def metric_frame(con: duckdb.DuckDBPyConnection, metric: str, roles: list[str], rate: bool,
                 covariate: str = "weakness", keep_match: bool = False) -> pl.DataFrame:
    """One row per player-match for players in `roles`, with minutes and a centered opponent covariate.

    covariate="weakness": −defense of the opponent (attacking volume is easier against weak defenses).
    covariate="attack": attack of the opponent (defensive volume grows under pressure from strong attacks).
    The column is called opp_weakness either way; it is what γ multiplies.
    keep_match keeps the match_id column (the tournament rating weighs matches by stage).
    """
    if metric == SHOT_STOPPING:
        return shot_stopping_frame(con, roles, keep_match)
    opp_expr = "-ts.defense" if covariate == "weakness" else "ts.attack"
    # Defensive volume is possession-adjusted: a defender gets chances to defend while the opponent has the ball,
    # so exposure = minutes / 90 × opponent possession / 50 (a team that keeps the ball is not penalised).
    padj = covariate == "attack" and not rate
    poss_join = ("left join team_match_stats tp on tp.match_id = mi.match_id and tp.team_id = l.team_id "
                 "and tp.metric = 'possession' and tp.source = 'fotmob' ") if padj else ""
    poss_col = ", mi.minutes / 90.0 * coalesce(100 - tp.value, 50) / 50.0 as exposure" if padj else ""
    source = METRIC_SOURCES.get(metric, "fotmob")
    if metric in DERIVED_RATES:
        succ, fail = DERIVED_RATES[metric]
        stat = f"""(select match_id, player_id, sum(case when metric = '{succ}' then value else 0 end) value,
                           sum(value) attempts
                    from player_match_stats where source = 'fotmob' and metric in ('{succ}', '{fail}')
                    group by 1, 2)"""
    else:
        stat = f"(select * from player_match_stats where metric = '{metric}' and source = '{source}')"
    value_cols = "s.value as successes, s.attempts as attempts" if rate else "coalesce(s.value, 0) as value"
    # FotMob lists every stat of a player who played, so a missing count is 0. Model metrics (xG) write their
    # own zeros and leave out matches they know nothing about, so a missing row stays unknown.
    join = "join" if rate or source != "fotmob" else "left join"
    role_list = ", ".join(f"'{r}'" for r in roles)
    df = con.sql(f"""
        with mins as (
            select match_id, player_id, value as minutes from player_match_stats
            where metric = 'minutes_played' and source = 'fotmob' and value > 0),
        opp as (
            select m.match_id, m.home_id team_id, {opp_expr} w from matches m join team_strength ts on ts.team_id = m.away_id
            union all
            select m.match_id, m.away_id, {opp_expr} from matches m join team_strength ts on ts.team_id = m.home_id)
        select mi.player_id, r.role, mi.minutes, {value_cols}, coalesce(o.w, 0) as opp_weakness, mi.match_id{poss_col}
        from mins mi
        join player_roles r using (player_id)
        join lineups l on l.match_id = mi.match_id and l.player_id = mi.player_id
        left join opp o on o.match_id = mi.match_id and o.team_id = l.team_id
        {poss_join}
        {join} {stat} s on s.match_id = mi.match_id and s.player_id = mi.player_id
        where r.role in ({role_list})
        order by mi.player_id, mi.match_id
    """).pl()
    if rate:
        df = df.filter(pl.col("attempts") > 0)
    if df.is_empty():
        return df
    # Center the opponent covariate across matches (one value per match-team), not across rows.
    center = df.unique(["match_id", "opp_weakness"])["opp_weakness"].mean()
    df = df.with_columns(pl.col("opp_weakness") - center)
    return df if keep_match else df.drop("match_id")


def shot_stopping_frame(con: duckdb.DuckDBPyConnection, roles: list[str], keep_match: bool = False) -> pl.DataFrame:
    """One row per keeper-match: goals conceded (value) and expected goals (exposure) = sum over the shots on target
    he faced (saved or scored) of P(goal | on target), see on_target_goal_prob. Shot difficulty is in the exposure,
    so the opponent covariate is 0. When two keepers played, the starter takes the shots up to his minutes and the
    substitute the rest."""
    have = {r[0] for r in con.execute("select table_name from information_schema.tables").fetchall()}
    if "shots" not in have:
        return pl.DataFrame()
    role_list = ", ".join(f"'{r}'" for r in roles)
    keepers = con.execute(f"""
        select l.match_id, l.team_id, l.player_id, coalesce(l.started, true), l.minutes
        from lineups l join player_roles r using (player_id)
        where r.role in ({role_list}) and l.minutes > 0""").fetchall()
    shots = con.execute("""
        select s.match_id, case when s.team_id = m.home_id then m.away_id else m.home_id end, s.minute, s.outcome, s.xg
        from shots s join matches m using (match_id)
        where s.outcome in ('save', 'goal') and s.xg is not null order by s.shot_id""").fetchall()
    probs = on_target_goal_prob(np.array([r[4] for r in shots]), np.array([r[3] == "goal" for r in shots]))
    by_side: dict[tuple, list] = {}
    for mid, tid, pid, started, mins in keepers:
        by_side.setdefault((mid, tid), []).append((pid, started, mins))
    rows: dict[tuple, dict] = {}
    for (mid, tid, minute, outcome, _), prob in zip(shots, probs):
        ks = by_side.get((mid, tid))
        if not ks:
            continue
        if len(ks) > 1:
            starter = max((k for k in ks if k[1]), key=lambda k: k[2], default=ks[0])
            subs = [k for k in ks if k is not starter]
            ks = [starter] if (minute or 0) <= starter[2] or not subs else [max(subs, key=lambda k: k[2])]
        pid, _, mins = ks[0]
        r = rows.setdefault((mid, pid), dict(player_id=pid, match_id=mid, minutes=float(mins), value=0.0, exposure=0.0))
        r["value"] += outcome == "goal"
        r["exposure"] += float(prob)
    role = dict(con.execute(f"select player_id, role from player_roles where role in ({role_list})").fetchall())
    out = [dict(player_id=r["player_id"], role=role[r["player_id"]], minutes=r["minutes"], value=r["value"],
                opp_weakness=0.0, exposure=r["exposure"], match_id=r["match_id"]) for r in rows.values() if r["exposure"] > 0]
    df = pl.DataFrame(out, schema=dict(player_id=pl.Utf8, role=pl.Utf8, minutes=pl.Float64, value=pl.Float64,
                                       opp_weakness=pl.Float64, exposure=pl.Float64, match_id=pl.Utf8)).sort("player_id")
    return df if keep_match else df.drop("match_id")


def run(con: duckdb.DuckDBPyConnection, method: str | None = None, draws_n: int | None = None) -> None:
    settings = load_settings()
    method = method or settings.model.method
    n_draws = draws_n or settings.model.draws
    cfg = load_config()
    posts, all_draws = [], []
    for metric in sorted(cfg.metrics()):
        roles = sorted(r for r, w in cfg.weights.items() if metric in w)
        rate = metric in cfg.rate_metrics
        cov = "attack" if metric in cfg.defensive_metrics else "weakness"
        df = metric_frame(con, metric, roles, rate, cov)
        if df.is_empty():
            log.warning("no data for metric %s", metric)
            continue
        log.info("fitting %s (%s, %d rows, roles %s)", metric, "rate" if rate else "count", df.height, roles)
        fit = fit_rate_metric if rate else fit_count_metric
        idata = fit(df, method=method, draws=n_draws, seed=settings.model.seed)
        ids = df["player_id"].unique(maintain_order=True).to_list()
        posts.append(summarize(idata, ids, metric))
        all_draws.append(draws(idata, ids, metric))
    if posts:
        db.replace(con, "player_metric_post", pl.concat(posts))
        db.replace(con, "player_metric_draws", pl.concat(all_draws))

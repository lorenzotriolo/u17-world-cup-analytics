"""In-house expected goals (xG) from the SofaScore shot maps.

P(goal | shot) = logit⁻¹(β · features), features = distance and angle to goal, header, situation
(set piece from a corner/throw-in/indirect free kick, direct free kick, fast break; open play is the base).
Fitted as an L2-regularised logistic regression on standardised features; the penalty strength is chosen by
cross-validation grouped by match (no match is ever in both the training and the test fold), so the reported
log loss and calibration are out-of-sample. Penalties get a fixed PENALTY_XG; shoot-out kicks and own goals
are not shots and are left out.

SofaScore coordinates: x = % of pitch length from the goal line being attacked, y = % of width (50 = centre).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import duckdb
import numpy as np
import polars as pl

from u17 import db
from u17.names import nation_key

PITCH_LENGTH = 105.0
PITCH_WIDTH = 68.0
GOAL_WIDTH = 7.32
PENALTY_XG = 0.76  # long-run conversion of penalties in senior football
SOURCE = "sofascore"
EXCLUDED_SITUATIONS = ("shootout",)
SET_PIECES = ("corner", "set-piece", "throw-in-set-piece")
FEATURES = ("distance", "angle", "header", "set_piece", "free_kick", "fast_break")
C_GRID = (0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0)


def geometry(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Distance (m) to the centre of the goal and the angle (rad) the goal mouth subtends."""
    dx = np.asarray(x, dtype=float) / 100 * PITCH_LENGTH
    dy = (np.asarray(y, dtype=float) - 50) / 100 * PITCH_WIDTH
    dist = np.hypot(dx, dy)
    half = GOAL_WIDTH / 2
    angle = np.arctan2(GOAL_WIDTH * dx, dx**2 + dy**2 - half**2)
    return dist, np.clip(angle, 0, np.pi)


def features(df: pl.DataFrame) -> np.ndarray:
    dist, angle = geometry(df["x"].to_numpy(), df["y"].to_numpy())
    sit = df["situation"].to_numpy()
    return np.column_stack([
        dist, angle, (df["body_part"].to_numpy() == "head").astype(float),
        np.isin(sit, SET_PIECES).astype(float), (sit == "free-kick").astype(float),
        (sit == "fast-break").astype(float),
    ])


def _is_penalty(df: pl.DataFrame) -> np.ndarray:
    return df["situation"].to_numpy() == "penalty"


@dataclass
class XGModel:
    C: float = 1.0
    pipeline: object = None

    def fit(self, df: pl.DataFrame) -> XGModel:
        """df: x, y, body_part, situation, goal (bool). Penalties are ignored in the fit."""
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler

        keep = ~_is_penalty(df)
        self.pipeline = make_pipeline(StandardScaler(), LogisticRegression(C=self.C, max_iter=1000))
        self.pipeline.fit(features(df.filter(pl.Series(keep))), df["goal"].to_numpy()[keep].astype(int))
        return self

    def predict(self, df: pl.DataFrame) -> np.ndarray:
        if df.is_empty():
            return np.zeros(0)
        p = self.pipeline.predict_proba(features(df))[:, 1]
        return np.where(_is_penalty(df), PENALTY_XG, p)

    def coefficients(self) -> dict[str, float]:
        """Per-feature coefficients on the original scale (per metre, per radian, per flag)."""
        sc, lr = self.pipeline[0], self.pipeline[-1]
        coef = lr.coef_[0] / sc.scale_
        return {"intercept": float(lr.intercept_[0] - (coef * sc.mean_).sum()),
                **{f: float(c) for f, c in zip(FEATURES, coef)}}


def _log_loss(y: np.ndarray, p: np.ndarray) -> float:
    p = np.clip(p, 1e-9, 1 - 1e-9)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def calibration_table(y: np.ndarray, p: np.ndarray, bins=(0, 0.05, 0.1, 0.2, 0.35, 0.5, 1.0001)) -> list[dict]:
    out = []
    for lo, hi in zip(bins[:-1], bins[1:]):
        m = (p >= lo) & (p < hi)
        if m.any():
            out.append(dict(lo=lo, hi=min(hi, 1.0), n=int(m.sum()), mean_xg=float(p[m].mean()),
                            goal_rate=float(y[m].mean())))
    return out


@dataclass
class CVReport:
    C: float
    oof: np.ndarray
    folds: list = field(default_factory=list)
    log_loss: float = 0.0
    baseline_log_loss: float = 0.0
    brier: float = 0.0
    calibration: list = field(default_factory=list)
    by_C: dict = field(default_factory=dict)
    n_shots: int = 0
    n_goals: int = 0


def cross_validate(df: pl.DataFrame, n_splits: int = 10, Cs=C_GRID) -> CVReport:
    """Grouped-by-match K-fold: pick C by out-of-fold log loss (non-penalty shots), report that C's
    out-of-fold predictions. Penalties keep PENALTY_XG and are not scored."""
    from sklearn.model_selection import GroupKFold

    df = df.filter(~pl.Series(_is_penalty(df)))
    y = df["goal"].to_numpy().astype(int)
    groups = df["match_id"].to_numpy()
    folds = list(GroupKFold(n_splits=min(n_splits, len(set(groups)))).split(df, y, groups))
    by_C, oofs = {}, {}
    for C in Cs:
        oof = np.zeros(df.height)
        for train, test in folds:
            oof[test] = XGModel(C=C).fit(df[train]).predict(df[test])
        by_C[C], oofs[C] = _log_loss(y, oof), oof
    best = min(by_C, key=by_C.get)
    oof = oofs[best]
    base = np.zeros(df.height)
    for train, test in folds:  # constant model, also out-of-fold
        base[test] = y[train].mean()
    return CVReport(C=best, oof=oof, folds=folds, log_loss=by_C[best], baseline_log_loss=_log_loss(y, base),
                    brier=float(((oof - y) ** 2).mean()), calibration=calibration_table(y, oof), by_C=by_C,
                    n_shots=df.height, n_goals=int(y.sum()))


def shot_frame(con: duckdb.DuckDBPyConnection) -> pl.DataFrame:
    """Tournament shots with the tournament match, shooting team and player; no shoot-outs, no own goals."""
    excluded = ", ".join(f"'{s}'" for s in EXCLUDED_SITUATIONS)
    df = con.sql(f"""
        select s.shot_id, e.match_id, l.player_id, s.is_home, e.home_name, th.name as m_home_name,
               m.home_id, m.away_id, s.minute, s.x, s.y, s.situation, s.body_part, s.outcome,
               s.outcome = 'goal' as goal
        from ss_shots s
        join ss_events e using (ss_event_id)
        join matches m on m.match_id = e.match_id
        left join teams th on th.team_id = m.home_id
        left join player_links l on l.ss_player_id = s.ss_player_id
        where s.situation not in ({excluded}) and coalesce(s.goal_type, '') <> 'own'
          and s.x is not null and s.y is not null
    """).pl()
    if df.is_empty():
        return df
    same = [nation_key(a or "") == nation_key(b or "") for a, b in zip(df["home_name"], df["m_home_name"])]
    home_side = np.array(same) == df["is_home"].to_numpy()  # shooter plays for the tournament's home team
    team = np.where(home_side, df["home_id"].to_numpy(), df["away_id"].to_numpy())
    opp = np.where(home_side, df["away_id"].to_numpy(), df["home_id"].to_numpy())
    return df.with_columns(pl.Series("team_id", team), pl.Series("opp_id", opp)).drop(
        "is_home", "home_name", "m_home_name", "home_id", "away_id")


def run(con: duckdb.DuckDBPyConnection, model: XGModel | None = None) -> CVReport | None:
    """Fit (unless a model is given), score every shot and write shots, player_xg, team_xg, team_match_xg and
    the per-match `xg` metric in player_match_stats (source 'xg')."""
    df = shot_frame(con)
    if df.is_empty():
        return None
    report = None
    if model is None:
        report = cross_validate(df)
        model = XGModel(C=report.C).fit(df)
    df = df.with_columns(pl.Series("xg", model.predict(df)), pl.Series("penalty", _is_penalty(df)))

    con.execute(f"delete from shots where source = '{SOURCE}'")
    db.upsert(con, "shots", df.select(
        pl.lit(SOURCE).alias("source"), "shot_id", "match_id", "player_id", "team_id", "minute", "x", "y",
        "situation", "body_part", "outcome", "xg"), ["source", "shot_id"])

    con.register("_xg_shots", df.to_arrow())
    try:
        # One row per linked player and match played: 0 when he did not shoot. Unlinked players get no rows, so
        # the player model treats them as unknown rather than as non-shooters.
        con.execute("delete from player_match_stats where source = 'xg'")
        con.execute("""
            insert into player_match_stats (match_id, player_id, source, metric, value, attempts)
            select mi.match_id, mi.player_id, 'xg', 'xg', coalesce(sum(s.xg), 0), count(s.shot_id)
            from player_match_stats mi
            join player_links k on k.player_id = mi.player_id and k.ss_player_id is not null
            join (select distinct match_id from _xg_shots) mm on mm.match_id = mi.match_id
            left join _xg_shots s on s.match_id = mi.match_id and s.player_id = mi.player_id
            where mi.source = 'fotmob' and mi.metric = 'minutes_played' and mi.value > 0
            group by 1, 2""")
        db.replace(con, "player_xg", con.sql("""
            with mins as (select player_id, sum(value) as played from player_match_stats
                          where source = 'fotmob' and metric = 'minutes_played' group by 1)
            select s.player_id, any_value(s.team_id) as team_id, count(*) as shots, sum(s.goal::int)::integer as goals,
                   sum(s.xg) as xg, sum(case when s.penalty then 0 else s.xg end) as npxg,
                   sum(s.goal::int) - sum(s.xg) as goals_minus_xg, coalesce(any_value(mi.played), 0) as "minutes",
                   case when any_value(mi.played) > 0 then sum(s.xg) * 90 / any_value(mi.played) end as xg_per90
            from _xg_shots s left join mins mi using (player_id)
            where s.player_id is not null group by 1""").pl())
        tm = con.sql("""
            with sides as (
                select match_id, home_id team_id, away_id opp_id, home_goals goals, away_goals goals_against
                from matches union all
                select match_id, away_id, home_id, away_goals, home_goals from matches),
            agg as (select match_id, team_id, sum(xg) xg from _xg_shots group by 1, 2)
            select s.match_id, s.team_id, coalesce(f.xg, 0) xg, coalesce(a.xg, 0) xg_against,
                   s.goals, s.goals_against
            from sides s
            left join agg f on f.match_id = s.match_id and f.team_id = s.team_id
            left join agg a on a.match_id = s.match_id and a.team_id = s.opp_id
            where s.match_id in (select distinct match_id from _xg_shots)""").pl()
    finally:
        con.unregister("_xg_shots")
    db.replace(con, "team_match_xg", tm)
    db.replace(con, "team_xg", tm.group_by("team_id").agg(
        pl.len().alias("matches"), pl.col("xg").sum().alias("xg_for"),
        pl.col("xg_against").sum().alias("xg_against"), pl.col("goals").sum().alias("goals_for"),
        pl.col("goals_against").sum().alias("goals_against"),
    ).with_columns((pl.col("xg_for") / pl.col("matches")).alias("xg_for_pm"),
                   (pl.col("xg_against") / pl.col("matches")).alias("xg_against_pm")))
    return report

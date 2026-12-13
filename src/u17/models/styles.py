"""Team tactical styles: per-match features averaged per team, a 2-D PCA map, GMM clusters and trends.

Features use what FotMob gives for this tournament (no xG, no recovery locations):
  possession, long_ball_share (accurate long balls / passes), territory (passes in opposition half / all passes),
  shots, box_shot_share (shots inside the box / shots), crosses (accurate), def_actions_per_opp_possession
  ((tackles + interceptions) per 10 points of opponent possession).
"""

from __future__ import annotations

import duckdb
import numpy as np
import polars as pl
from sklearn.decomposition import PCA
from sklearn.mixture import GaussianMixture
from sklearn.preprocessing import StandardScaler

from u17 import db

SEED = 17
MAX_MISSING_SHARE = 0.25
K_RANGE = range(3, 7)

FEATURE_SQL = """
with s as (
    select match_id, team_id,
        max(value) filter (where metric = 'possession') possession,
        max(value) filter (where metric = 'passes') passes,
        max(value) filter (where metric = 'long_balls_accurate') long_balls,
        max(value) filter (where metric = 'opposition_half_passes') opp_half,
        max(value) filter (where metric = 'own_half_passes') own_half,
        max(value) filter (where metric = 'total_shots') shots,
        max(value) filter (where metric = 'shots_inside_box') box_shots,
        max(value) filter (where metric = 'accurate_crosses') crosses,
        max(value) filter (where metric = 'tackles') tackles,
        max(value) filter (where metric = 'interceptions') interceptions
    from team_match_stats where source = 'fotmob' group by 1, 2)
select s.match_id, s.team_id, m.stage,
    s.possession,
    s.long_balls / nullif(s.passes, 0) as long_ball_share,
    s.opp_half / nullif(s.opp_half + s.own_half, 0) as territory,
    s.shots,
    s.box_shots / nullif(s.shots, 0) as box_shot_share,
    s.crosses,
    (s.tackles + s.interceptions) / nullif(o.possession / 10, 0) as def_actions_per_opp_possession
from s
join matches m using (match_id)
left join s o on o.match_id = s.match_id and o.team_id <> s.team_id
where m.status = 'finished'
"""
FEATURES = ["possession", "long_ball_share", "territory", "shots", "box_shot_share", "crosses",
            "def_actions_per_opp_possession"]


def match_features(con: duckdb.DuckDBPyConnection) -> pl.DataFrame:
    return con.sql(FEATURE_SQL).pl()


def advanced_groups(con) -> dict[str, str]:
    """Group of each team for the "advanced" style trend.

    During the knockouts: "alive" (in an unplayed knockout match) or "eliminated". Once the final is played a
    group of one (the champion) says nothing, so the four semi-finalists are compared with the others.
    """
    teams = [t for (t,) in con.execute("select team_id from teams").fetchall()]
    rows = con.execute("select home_id, away_id from matches where status <> 'finished' and stage <> 'group'").fetchall()
    alive = {t for r in rows for t in r if t}
    final_played = con.execute("select count(*) from matches where stage = 'final' and status = 'finished'").fetchall()[0][0]
    if not alive and final_played:
        semis = {t for r in con.execute("select home_id, away_id from matches where stage = 'sf'").fetchall() for t in r if t}
        return {t: "semifinalists" if t in semis else "others" for t in teams}
    return {t: "alive" if t in alive else "eliminated" for t in teams}


def canonical_labels(labels) -> np.ndarray:
    """Renumber clusters 0, 1, 2… by first appearance, so ids do not depend on the mixture's internal order."""
    order: dict[int, int] = {}
    return np.array([order.setdefault(int(l), len(order)) for l in labels], dtype=int)


def fit_clusters(z: np.ndarray) -> np.ndarray:
    """GMM with k chosen by BIC. Inputs are rounded first: parallel aggregation changes the last float bits
    between runs, and that alone could move a borderline team or reorder the components."""
    z = np.round(z, 8)
    best, best_bic = None, np.inf
    for k in K_RANGE:
        if k >= len(z):
            break
        gm = GaussianMixture(n_components=k, covariance_type="diag", random_state=SEED, n_init=5).fit(z)
        bic = gm.bic(z)
        if bic < best_bic:
            best, best_bic = gm, bic
    return canonical_labels(best.predict(z)) if best is not None else np.zeros(len(z), dtype=int)


def run(con: duckdb.DuckDBPyConnection) -> None:
    mf = match_features(con)
    team = mf.group_by("team_id").agg([pl.col(f).mean() for f in FEATURES]).sort("team_id")
    keep = [f for f in FEATURES if team[f].null_count() / max(team.height, 1) <= MAX_MISSING_SHARE]
    team = team.select(["team_id", *keep])
    x = team.select(keep).to_numpy().astype(float)
    col_mean = np.nanmean(x, axis=0)
    x = np.where(np.isnan(x), col_mean, x)  # the few teams missing a kept feature get the average
    z = StandardScaler().fit_transform(x)

    long = [dict(team_id=t, feature=f, value=float(x[i, j]), z=float(z[i, j]))
            for i, t in enumerate(team["team_id"].to_list()) for j, f in enumerate(keep)]
    db.replace(con, "team_style", pl.DataFrame(long, schema=dict(team_id=pl.Utf8, feature=pl.Utf8, value=pl.Float64,
                                                                  z=pl.Float64)))

    pcs = PCA(n_components=2, random_state=SEED).fit_transform(z)
    clusters = fit_clusters(z)
    db.replace(con, "team_style_map", pl.DataFrame(dict(
        team_id=team["team_id"].to_list(), pc1=pcs[:, 0], pc2=pcs[:, 1], cluster=clusters.astype(int)),
        schema=dict(team_id=pl.Utf8, pc1=pl.Float64, pc2=pl.Float64, cluster=pl.Int32)))

    conf = dict(con.execute("select team_id, confederation from nation_context").fetchall())
    advanced = advanced_groups(con)
    labelled = mf.with_columns(
        pl.col("team_id").replace_strict(conf, default=None).alias("confederation"),
        pl.when(pl.col("stage") == "group").then(pl.lit("group")).otherwise(pl.lit("knockout")).alias("stage_kind"),
        pl.col("team_id").replace_strict(advanced, default="eliminated").alias("advanced"),
    )
    trends = []
    for dim, col in (("confederation", "confederation"), ("stage", "stage_kind"), ("advanced", "advanced")):
        agg = labelled.filter(pl.col(col).is_not_null()).group_by(col).agg([pl.col(f).mean() for f in keep])
        for r in agg.iter_rows(named=True):
            trends += [dict(dimension=dim, group_value=r[col], feature=f, mean=r[f]) for f in keep]
    db.replace(con, "style_trends", pl.DataFrame(trends, schema=dict(
        dimension=pl.Utf8, group_value=pl.Utf8, feature=pl.Utf8, mean=pl.Float64)))

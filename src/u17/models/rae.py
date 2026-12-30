"""Relative age effect (RAE), measured from the start of the age band.

The tournament admits players born on or after 1 January 2009 (`ELIGIBLE_FROM`), so a squad mixes 2009, 2010 and a
few 2011 births: a player born in March 2010 is a full year younger than one born in March 2009. Age is therefore
counted from the cut-off, never inside the calendar year:

- age quarter: 1 = January-March 2009 (the oldest possible), 5 = January-March 2010, ..., 12 = October-December 2011
- relative age in months after the cut-off (used inside this module only)

The module measures how the squads are spread over the band, runs the classic quarter test inside each birth year
on its own (the only place where a uniform 25% per quarter is the right baseline), checks whether the score changes
with relative age, and lists players at least a year younger than the cut-off who already rank highly.

Birth dates come from the official FIFA squad list (complete for every player); SofaScore fills in only for ranked
players missing from it. No date leaves this module: only age quarters (and, per player, the calendar quarter).
Intervals are 90%, like the performance scores.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterable

import duckdb
import numpy as np
from scipy import stats

Z90 = 1.645
ELIGIBLE_FROM = dt.date(2009, 1, 1)  # FIFA U-17 World Cup 2026: born on or after 1 January 2009
YEARS = 3  # the band shown: 2009, 2010, 2011
RANK_MIN_MINUTES = 90  # the site's ranking floor (site/js/model.js RANK_MIN_MINUTES)
TOP_SHARE = 0.25  # "already at the top": the top quarter of the overall ranking
YOUNG_MONTHS = 12  # "a year younger": born at least 12 months after the cut-off
BY_YEAR_MIN_N = 40  # the within-year quarter test needs enough players


def birth_quarter(d: dt.date) -> int:
    """Calendar quarter (1-4): what players.json carries next to the birth year."""
    return (d.month - 1) // 3 + 1


def months_after(d: dt.date, cutoff: dt.date = ELIGIBLE_FROM) -> int:
    return (d.year - cutoff.year) * 12 + d.month - cutoff.month


def age_quarter(d: dt.date, cutoff: dt.date = ELIGIBLE_FROM) -> int:
    """1 = the oldest three months of the band; each later quarter is three months younger."""
    return months_after(d, cutoff) // 3 + 1


def wilson(k: int, n: int, z: float = Z90) -> tuple[float | None, float | None]:
    if n == 0:
        return None, None
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, mid - half), min(1.0, mid + half)


def quarter_summary(quarters: Iterable[int]) -> dict:
    """Inside one birth year: counts per calendar quarter, chi-square against 25% each, and the Q1:Q4 ratio."""
    qs = list(quarters)
    n = len(qs)
    counts = [sum(1 for q in qs if q == k) for k in (1, 2, 3, 4)]
    out: dict = dict(n=n, counts=counts)
    if n == 0:
        return out
    ci = [wilson(c, n) for c in counts]
    chi = stats.chisquare(counts)
    out.update(share=[c / n for c in counts], lo=[a for a, _ in ci], hi=[b for _, b in ci],
               chi2=float(chi.statistic), p_value=float(chi.pvalue),
               q1_q4_ratio=counts[0] / counts[3] if counts[3] else None)
    return out


def band_distribution(aqs: Iterable[int], years: int = YEARS) -> dict:
    """Counts and shares (Wilson intervals) over every age quarter of the band, oldest first. Players born after
    the last year shown are counted in the total but have no slot."""
    qs = list(aqs)
    n = len(qs)
    counts = [sum(1 for q in qs if q == k) for k in range(1, 4 * years + 1)]
    ci = [wilson(c, n) for c in counts]
    return dict(n=n, counts=counts, share=[c / n if n else None for c in counts],
                lo=[a for a, _ in ci], hi=[b for _, b in ci])


def by_year(aqs: Iterable[int], min_n: int = BY_YEAR_MIN_N, cutoff: dt.date = ELIGIBLE_FROM) -> list[dict]:
    """The classic quarter test, run inside each birth year with at least `min_n` players."""
    years: dict[int, list[int]] = {}
    for q in aqs:
        years.setdefault(cutoff.year + (q - 1) // 4, []).append((q - 1) % 4 + 1)
    return [dict(year=y, **quarter_summary(qs)) for y, qs in sorted(years.items()) if len(qs) >= min_n]


def mean_ci(values: Iterable[float]) -> dict:
    """Mean with a 90% t interval (None below two values)."""
    v = [float(x) for x in values]
    n = len(v)
    if n == 0:
        return dict(n=0, mean=None, lo=None, hi=None)
    m = sum(v) / n
    if n < 2:
        return dict(n=n, mean=m, lo=None, hi=None)
    sd = math.sqrt(sum((x - m) ** 2 for x in v) / (n - 1))
    half = stats.t.ppf(0.95, n - 1) * sd / math.sqrt(n)
    return dict(n=n, mean=m, lo=m - half, hi=m + half)


def _years(rows: list[dict]) -> list[int]:
    """Players born in each year of the band (2009, 2010, 2011+)."""
    idx = [min((r["aq"] - 1) // 4, YEARS - 1) for r in rows]
    return [idx.count(k) for k in range(YEARS)]


def by_group(rows: list[dict], key: str) -> list[dict]:
    """Per group: size, players per birth year, and mean relative age in months after the cut-off (90% interval)."""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        if r.get(key) is not None:
            groups.setdefault(r[key], []).append(r)
    out = []
    for g, mine in groups.items():
        m = mean_ci(r["months"] for r in mine)
        out.append(dict(group=g, n=len(mine), years=_years(mine), months=m["mean"], months_lo=m["lo"], months_hi=m["hi"]))
    return sorted(out, key=lambda r: (-r["n"], r["group"]))


def _welch(a: list[float], b: list[float]) -> dict:
    """Difference of means a - b with a 90% Welch interval."""
    if len(a) < 2 or len(b) < 2:
        return dict(diff=None, lo=None, hi=None, p_value=None)
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    va = sum((x - ma) ** 2 for x in a) / (len(a) - 1) / len(a)
    vb = sum((x - mb) ** 2 for x in b) / (len(b) - 1) / len(b)
    se = math.sqrt(va + vb)
    df = (va + vb) ** 2 / (va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1)) if se else 1
    half = stats.t.ppf(0.95, df) * se
    p = float(stats.ttest_ind(a, b, equal_var=False).pvalue) if se else None
    return dict(diff=ma - mb, lo=ma - mb - half, hi=ma - mb + half, p_value=p)


def band_of(aq: int) -> int:
    """Half-year bands: 0 = 2009 Jan-Jun, 1 = 2009 Jul-Dec, 2 = 2010 Jan-Jun, 3 = 2010 Jul-Dec, 4 = 2011 (few players)."""
    return min((aq - 1) // 2, 4)


def clustered_slope(x, y, groups) -> tuple[float, float]:
    """Least-squares slope of y on x and its standard error clustered by group (team-mates resemble each other)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    x, y = x - x.mean(), y - y.mean()
    b = (x @ y) / (x @ x)
    _, g = np.unique(groups, return_inverse=True)
    return float(b), math.sqrt((np.bincount(g, x * (y - b * x)) ** 2).sum()) / float(x @ x)


def performance(rows: list[dict]) -> dict:
    """rows: {role, aq, months, score, team}. Mean score per half-year band and per role x band, the score change per year
    younger (linear fit on months, interval clustered by team when the team is known), and players born in 2010 or later against those born in 2009."""
    bands = sorted({band_of(r["aq"]) for r in rows})
    by_band = [dict(band=b, **mean_ci(r["score"] for r in rows if band_of(r["aq"]) == b)) for b in bands]
    roles = sorted({r["role"] for r in rows if r.get("role")})
    by_role = [dict(role=role, band=b, **m) for role in roles for b in bands
               if (m := mean_ci(r["score"] for r in rows if r["role"] == role and band_of(r["aq"]) == b))["n"]]
    gap = _welch([r["score"] for r in rows if r["aq"] > 4], [r["score"] for r in rows if r["aq"] <= 4])
    slope = dict(value=None, lo=None, hi=None, p_value=None)
    if len(rows) > 2 and len({r["months"] for r in rows}) > 1:
        x, y, teams = [r["months"] / 12 for r in rows], [r["score"] for r in rows], [r.get("team") for r in rows]
        if all(teams) and len(set(teams)) > 2:
            value, se = clustered_slope(x, y, teams)
            df = len(set(teams)) - 1
        else:
            fit = stats.linregress(x, y)
            value, se, df = float(fit.slope), float(fit.stderr), len(rows) - 2
        half = float(stats.t.ppf(0.95, df) * se)
        slope = dict(value=value, lo=value - half, hi=value + half,
                     p_value=float(2 * stats.t.sf(abs(value) / se, df)) if se > 0 else 0.0)
    return dict(n=len(rows), by_band=by_band, by_role=by_role, slope_per_year=slope, younger_minus_2009=gap)


def young_stars(rows: list[dict], top_share: float = TOP_SHARE, young_months: int = YOUNG_MONTHS) -> list[dict]:
    """Players born at least `young_months` after the cut-off whose score ranks in the top `top_share`, best first."""
    ranked = sorted(rows, key=lambda r: -r["score"])
    n = len(ranked)
    out = []
    for i, r in enumerate(ranked):
        pct = (n - 1 - i) / (n - 1) if n > 1 else 1.0
        if r["months"] >= young_months and pct >= 1 - top_share:
            out.append(dict(player_id=r["player_id"], role=r["role"], aq=r["aq"], minutes=r["minutes"],
                            score=r["score"], lo=r["lo"], hi=r["hi"], rank=i + 1, pct_rank=pct))
    return out


def team_mix(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """rows: {team_code, height, aq, months, cluster}. Per team: size, average height, mean relative age; per style
    family (cluster): the same pooled over its players, with intervals, and the share born in 2009."""
    teams: dict[str, list[dict]] = {}
    for r in rows:
        teams.setdefault(r["team_code"], []).append(r)
    out = []
    for code, mine in sorted(teams.items()):
        h = [r["height"] for r in mine if r["height"]]
        out.append(dict(team_code=code, n=len(mine), avg_height=sum(h) / len(h) if h else None,
                        months=sum(r["months"] for r in mine) / len(mine), cluster=mine[0]["cluster"]))
    fams = []
    for cl in sorted({r["cluster"] for r in rows if r["cluster"] is not None}):
        mine = [r for r in rows if r["cluster"] == cl]
        old = sum(1 for r in mine if r["aq"] <= 4)
        lo, hi = wilson(old, len(mine))
        height, months = mean_ci(r["height"] for r in mine if r["height"]), mean_ci(r["months"] for r in mine)
        fams.append(dict(cluster=cl, teams=len({r["team_code"] for r in mine}), players=len(mine),
                         share_2009=old / len(mine), share_2009_lo=lo, share_2009_hi=hi,
                         months=months["mean"], months_lo=months["lo"], months_hi=months["hi"],
                         avg_height=height["mean"], height_lo=height["lo"], height_hi=height["hi"]))
    return out, fams


def _ranked(con, have: set[str], min_minutes: int) -> list[dict]:
    """Players with a score and at least `min_minutes`, like the site's ranking; date of birth from the FIFA list,
    else from SofaScore, else None (they still count in the ranking)."""
    if not {"player_performance", "lineups"} <= have:
        return []
    joins, dobs = "", []
    if {"squad_links", "squad_list"} <= have:
        joins += ("left join squad_links k on k.player_id = pp.player_id "
                  "left join squad_list s on s.team_code = k.team_code and s.number = k.number ")
        dobs.append("s.dob")
    if {"player_links", "ss_players"} <= have:
        joins += ("left join player_links l on l.player_id = pp.player_id "
                  "left join ss_players ss on ss.ss_player_id = l.ss_player_id ")
        dobs.append("ss.dob")
    born = f"coalesce({', '.join(dobs)})" if dobs else "null::date"
    team = "null::varchar"
    if "players" in have:
        joins += "left join players p on p.player_id = pp.player_id "
        team = "p.team_id"
    rows = con.execute(f"""
        select pp.player_id, pp.role, pp.score_mean, pp.score_lo90, pp.score_hi90, m.minutes, {born}, {team}
        from player_performance pp
        join (select player_id, sum(minutes) as minutes from lineups group by 1) m on m.player_id = pp.player_id
        {joins}
        where pp.score_mean is not null and m.minutes >= ?""", [min_minutes]).fetchall()
    return [dict(player_id=pid, role=role, score=score, lo=lo, hi=hi, minutes=float(mins), team=tid,
                 born=b, aq=age_quarter(b) if b else None, months=months_after(b) if b else None)
            for pid, role, score, lo, hi, mins, b, tid in rows]


def build(con: duckdb.DuckDBPyConnection, team_id_by_code: dict[str, str], confederation: dict[str, str],
          min_minutes: int = RANK_MIN_MINUTES) -> dict:
    """Everything the site's relative-age section needs. The distribution covers every player on the official squad
    lists; the performance part covers the ranked players (score and at least `min_minutes`)."""
    have = {r[0] for r in con.execute("select table_name from information_schema.tables").fetchall()}
    link = (("left join squad_links k on k.team_code = s.team_code and k.number = s.number", "k.player_id")
            if "squad_links" in have else ("", "null"))
    squad = con.execute(f"select s.team_code, s.dob, s.height, {link[1]} from squad_list s {link[0]} "
                        "where s.dob is not null").fetchall()
    cluster = (dict(con.execute("select team_id, cluster from team_style_map").fetchall())
               if "team_style_map" in have else {})
    people = [dict(team_code=code, aq=age_quarter(born), months=months_after(born), height=height, player_id=pid,
                   quarter=birth_quarter(born), confederation=confederation.get(code),
                   cluster=cluster.get(team_id_by_code.get(code)))
              for code, born, height, pid in squad if born >= ELIGIBLE_FROM]
    ranked = _ranked(con, have, min_minutes)
    dated = [r for r in ranked if r["aq"]]
    teams, fams = team_mix(people)
    quarters = {r["player_id"]: birth_quarter(r["born"]) for r in dated}
    quarters |= {p["player_id"]: p["quarter"] for p in people if p["player_id"]}
    return dict(
        min_minutes=min_minutes, top_share=TOP_SHARE, eligible_from_year=ELIGIBLE_FROM.year, years=YEARS,
        overall=band_distribution(p["aq"] for p in people),
        by_year=by_year(p["aq"] for p in people),
        by_confederation=by_group(people, "confederation"),
        by_team=by_group(people, "team_code"),
        performance=performance(dated),
        young_stars=young_stars(dated),
        teams=teams, families=fams,
        quarter_by_player=quarters,
    )

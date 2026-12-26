"""Write the report's chart data (report/csv/*.csv) from the local database: run after `u17 update`.

    uv run python report/make_data.py

Files with player names use ';' as separator (names never contain one); LaTeX special characters are escaped and
letters outside the T1 font encoding are reduced to their base letter, so pdflatex always compiles.
"""
import csv
import json
import math
import os
import subprocess
import unicodedata
from pathlib import Path

import duckdb

OUT = Path(__file__).parent / "csv"
MIN_FOREST = 180  # minutes for the ranking plot, like the report's role table
MIN_RADAR = 90    # minutes for the hidden-gems map, like the gem rule
N_FOREST = 15
N_LABELS = 6

MINUTES = """with m as (select player_id, sum(value) as minutes from player_match_stats
                        where metric = 'minutes_played' and source = 'fotmob' group by 1)"""


def tex(name: str) -> str:
    """Safe for pdflatex with T1: keep Latin-1 and Latin Extended-A, strip other diacritics, escape specials."""
    out = []
    for ch in name or "":
        if ord(ch) > 0x17F:
            ch = "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
        out.append(ch)
    s = "".join(out)
    for a, b in (("\\", ""), ("&", r"\&"), ("%", r"\%"), ("_", r"\_"), ("#", r"\#"), ("$", r"\$"), (";", ",")):
        s = s.replace(a, b)
    return s


def last_forecast(con) -> str:
    """'today' while the title is open; once it is decided, the last checkpoint that still had a contest."""
    if con.execute("select count(*) from sim_odds where checkpoint = 'today' and p_win > 0").fetchall()[0][0] > 1:
        return "today"
    rows = con.execute("""select checkpoint from sim_race group by checkpoint having count(*) filter (where p_win > 0) > 1
                          order by max(cutoff_utc) desc limit 1""").fetchall()
    return rows[0][0] if rows else "today"


def title_odds(con, n=8):
    """Up to n teams still able to win the title at the last real forecast (eliminated teams are left out)."""
    rows = con.execute("""
        with now as (select team_id, p_win from sim_odds where checkpoint = ?),
             pre as (select team_id, p_win from sim_odds where checkpoint = 'pre')
        select replace(t.name, ' U17', ''), 100 * coalesce(pre.p_win, 0), 100 * now.p_win
        from now join teams t using (team_id) left join pre using (team_id)
        where now.p_win > 0 order by now.p_win desc limit ?""", [last_forecast(con), n]).fetchall()
    return [dict(team=t, pre=round(a, 1), now=round(b, 1)) for t, a, b in reversed(rows)]  # top team drawn last = on top


def title_race(con, teams=("Italy", "Spain", "Senegal", "France", "Brazil")):
    """Title probability (%) of some teams at every checkpoint, in time order (step 0 = before kick-off)."""
    rows = con.execute("""select r.checkpoint, min(r.cutoff_utc) as t, replace(tm.name, ' U17', '') as team, 100 * r.p_win
                          from sim_race r join teams tm using (team_id) group by r.checkpoint, tm.name, r.p_win
                          order by t""").fetchall()
    steps = list(dict.fromkeys(cp for cp, *_ in rows))
    out = [dict(step=i, checkpoint=cp, **{tm: 0.0 for tm in teams}) for i, cp in enumerate(steps)]
    for cp, _, tm, p in rows:
        if tm in teams:
            out[steps.index(cp)][tm] = round(p, 1)
    return out


def level_rating(con, min_minutes=MIN_FOREST):
    """Role score (estimated level) against tournament rating; kind 1 = attacker (ST, AM/W), 2 = goalkeeper."""
    rows = con.execute(f"""{MINUTES}
        select pp.score_mean, r.rating, r.role from player_performance pp join player_rating r using (player_id)
        join m using (player_id) where m.minutes >= ?""", [min_minutes]).fetchall()
    kind = lambda role: 1 if role in ("ST", "AM_W") else 2 if role == "GK" else 0
    return [dict(score=round(s, 3), rating=round(r, 3), kind=kind(role)) for s, r, role in rows]


# players named on the level-against-rating chart, with the side their label goes (TikZ anchor of the label)
LEVEL_LABELS = {"Guillermo Trujillano": "west", "Carlo Galliera": "west", "Federico Croci": "south east",
                "Sega Mbodji": "east", "Jacopo Landi": "south", "Issa Chole": "south",
                "Besian Kutleshi": "north"}


def level_labels(con) -> str:
    """TikZ nodes for LEVEL_LABELS, \\input inside the axis of the level-against-rating chart."""
    rows = con.execute("""select p.name, pp.score_mean, r.rating from player_performance pp join player_rating r using (player_id)
                          join players p using (player_id) where p.name in ({})""".format(
                          ",".join("?" * len(LEVEL_LABELS))), list(LEVEL_LABELS)).fetchall()
    return "".join(f"\\node[gemlabel, anchor={LEVEL_LABELS[n]}] at (axis cs:{s:.3f},{r:.3f}) {{{tex(n.split()[-1])}}};\n"
                   for n, s, r in sorted(rows))


XI_CAP = 3  # as the site (site/js/pages/common.js XI_CAP)
XI_JS = """
import fs from "node:fs";
import { bestEleven, formationLines } from "./site/js/outcome.js";
const read = (n) => JSON.parse(fs.readFileSync(`site/data/${n}.json`, "utf8"));
const code = new Map(read("squads").map((s) => [s.team_id, s.team_code]));
const rate = new Map(read("player_rating").map((r) => [r.player_id, r]));
// as model.playerIndex: role and minutes of the player list, rating of the tournament rating
const people = read("players").map((p) => ({ ...p, role: p.role ?? rate.get(p.player_id)?.role,
  rating: rate.get(p.player_id)?.rating ?? null, minutes: p.minutes ?? 0 }));
const f = process.env.XI_FORMATION;
const xi = bestEleven(people, { formation: f, maxPerTeam: Number(process.env.XI_CAP), onePerRole: true });
console.log(JSON.stringify(formationLines(xi, f).map((l) => l.map((p) => ({ name: p.name, team: code.get(p.team_id), rating: p.rating })))));
"""


def team_of_tournament(formation="4-3-3"):
    """The site's team of the tournament (same code: site/js/outcome.js, run with node), line by line, attack first."""
    env = dict(os.environ, XI_FORMATION=formation, XI_CAP=str(XI_CAP))
    out = subprocess.run(["node", "--input-type=module", "-e", XI_JS], capture_output=True, text=True, encoding="utf-8",
                         env=env, check=True, cwd=Path(__file__).parents[1])
    return json.loads(out.stdout)


def xi_nodes(lines, width=3.0, height=2.0) -> str:
    """TikZ \\xiplayer(x,y){surname}{team}{rating} calls: lines from the top, each centred on x = 0."""
    out = []
    for i, line in enumerate(lines):
        y = (len(lines) - 1 - i) * height
        step = min(width, 10.0 / max(len(line), 1))
        for j, p in enumerate(line):
            x = (j - (len(line) - 1) / 2) * step
            surname = " ".join(p["name"].split()[1:]) or p["name"]
            out.append(f"\\xiplayer({x + 0:.2f},{y:.2f}){{{tex(surname)}}}{{{p['team']}}}{{{p['rating']:+.2f}}}\n")
    return "".join(out)


def birth_quarters():
    r = json.load(open(Path("site/data/rae.json"), encoding="utf-8"))
    counts, n, y0 = r["overall"]["counts"], r["overall"]["n"], r["eligible_from_year"]
    rows = [dict(q=f"Q{i % 4 + 1} {y0 + i // 4}", share=round(100 * counts[i] / n, 1)) for i in range(8)]
    rows.append(dict(q=f"{y0 + 2}", share=round(100 * sum(counts[8:]) / n, 1)))
    return rows


def forest(con, n=N_FOREST, min_minutes=MIN_FOREST):
    """Best players overall with their 90% interval; best drawn last (on top)."""
    rows = con.execute(f"""{MINUTES}
        select p.name, replace(t.name, ' U17', ''), pp.role, pp.score_mean, pp.score_lo90, pp.score_hi90
        from player_performance pp join players p using (player_id) join m using (player_id)
        join teams t on t.team_id = p.team_id
        where m.minutes >= ? order by pp.score_mean desc limit ?""", [min_minutes, n]).fetchall()
    return [dict(label=f"{tex(nm)} ({code}, {role.replace('_', '/')})", score=round(s, 2), lo=round(lo, 2),
                 hi=round(hi, 2)) for nm, code, role, s, lo, hi in reversed(rows)]


def radar(con, min_minutes=MIN_RADAR):
    rows = con.execute(f"""{MINUTES}
        select g.obscurity, pp.score_mean, g.gem::int
        from hidden_gems g join player_performance pp using (player_id) join m using (player_id)
        where m.minutes >= ?""", [min_minutes]).fetchall()
    return [dict(radar=round(r, 3), score=round(s, 3), gem=g) for r, s, g in rows]


def radar_labels(con, n=N_LABELS):
    rows = con.execute("""
        select p.name, g.obscurity, pp.score_mean from hidden_gems g join player_performance pp using (player_id)
        join players p using (player_id) where g.gem order by pp.score_mean desc limit ?""", [n]).fetchall()
    return place_labels([(tex(nm.split()[-1]), r, s) for nm, r, s in rows])


# label size in axis units of the hidden-gems map, measured on the compiled PDF (scriptsize labels)
CHAR_W, LABEL_H, GAP = 0.0155, 0.17, 0.006
ANCHORS = ("west", "east", "north west", "south west", "north east", "south east")
# when every side of a crowded point is taken, the label moves up or down by whole label heights (with a leader line)
SHIFTS = tuple((a, k * LABEL_H) for k in (1, -1, 2, -2) for a in ("west", "east"))


def place_labels(points) -> list[dict]:
    """Labels for (label, x, y) points in order: the first position whose box overlaps no label already placed."""
    out, boxes = [], []
    for label, r, s in points:
        options = [(a, dy, label_box(a, r, s + dy, label)) for a, dy in tuple((a, 0.0) for a in ANCHORS) + SHIFTS]
        anchor, dy, box = next((o for o in options if not any(overlap(o[2], b) for b in boxes)), options[0])
        boxes.append(box)
        out.append(dict(radar=round(r, 3), score=round(s, 3), label=label, anchor=anchor, dy=round(dy, 3)))
    return out


def label_box(anchor: str, x: float, y: float, label: str) -> tuple[float, float, float, float]:
    """(x0, x1, y0, y1) covered by a TikZ node with this anchor at (x, y)."""
    w = CHAR_W * len(label) + 2 * GAP
    x0 = x + GAP if "west" in anchor else x - GAP - w
    if anchor in ("west", "east"):
        y0 = y - LABEL_H / 2
    else:
        y0 = y - LABEL_H if anchor.startswith("north") else y
    return (x0, x0 + w, y0, y0 + LABEL_H)


def overlap(a, b) -> bool:
    return a[0] < b[1] and b[0] < a[1] and a[2] < b[3] and b[2] < a[3]


def radar_nodes(labels) -> str:
    """TikZ nodes for the labelled gems, \\input inside the axis of the report's hidden-gems map."""
    out = []
    for d in labels:
        x, y, ly = d["radar"], d["score"], round(d["score"] + d.get("dy", 0), 3)
        if ly != y:
            out.append(f"\\draw[black!35] (axis cs:{x},{y}) -- (axis cs:{x},{ly});\n")
        out.append(f"\\node[gemlabel, anchor={d['anchor']}] at (axis cs:{x},{ly}) {{{d['label']}}};\n")
    return "".join(out)


def forecast_games(con, cache=Path("data/sim_cache")):
    """Every match with the 90-minute probabilities (home, draw, away) of the last fit made before it was played:
    the cached posteriors of `u17 simulate`, one per checkpoint, each fitted on earlier matches only."""
    from u17.models import team_bayes as tb

    cps = tb.checkpoints(con)
    games = con.execute("""select home_id, away_id, home_goals, away_goals, pens_home, pens_away, stage, kickoff_utc
                           from matches where status = 'finished' and home_goals is not null""").fetchall()
    out = []
    for cp, nxt in zip(cps, [c.cutoff_utc for c in cps[1:]] + [None]):
        window = [g for g in games if tb._ts(g[7]) >= cp.cutoff_utc and (nxt is None or tb._ts(g[7]) < nxt)]
        if not window:
            continue
        post = tb.load(next(cache.glob(f"{cp.key}-*.npz")))  # simulate keeps one fit per checkpoint
        out += [dict(p=tb.outcome_probs(post, h, a), home_goals=hg, away_goals=ag,
                     pens=None if ph is None else (ph, pa), stage=stage)
                for h, a, hg, ag, ph, pa, stage, _ in window]
    return out


def forecast_score(games) -> dict:
    """How the match forecasts did: favourites that won (matches with a winner in 90 minutes), favourites that
    advanced (knockout matches, shoot-outs included), and log loss against knowing only how often matches are drawn."""
    result = [0 if g["home_goals"] > g["away_goals"] else 1 if g["home_goals"] == g["away_goals"] else 2 for g in games]
    draw = result.count(1) / len(games)
    base = ((1 - draw) / 2, draw, (1 - draw) / 2)
    fav = [0 if g["p"][0] >= g["p"][2] else 2 for g in games]
    through = [r if r != 1 else None if not g["pens"] else 0 if g["pens"][0] > g["pens"][1] else 2
               for g, r in zip(games, result)]
    ko = [i for i, g in enumerate(games) if g["stage"] != "group"]
    return dict(n=len(games), decided=len(games) - result.count(1),
                called=sum(f == r for f, r in zip(fav, result)),
                ko_n=len(ko), ko_called=sum(fav[i] == through[i] for i in ko),
                log_loss=round(-sum(math.log(g["p"][r]) for g, r in zip(games, result)) / len(games), 4),
                base_log_loss=round(-sum(math.log(base[r]) for r in result) / len(games), 4))


def p_strongest(con, cache=Path("data/sim_cache")) -> dict:
    """Share of the draws of the last fit in which each tournament team has the highest overall strength."""
    from u17.models import team_bayes as tb

    post = tb.load(next(cache.glob(f"{tb.checkpoints(con)[-1].key}-*.npz")))
    names = {t: n.replace(" U17", "") for t, n in con.execute("select team_id, name from teams").fetchall()}
    cols = [i for i, t in enumerate(post.team_ids) if t in names]
    best = (post.att + post.de)[:, cols].argmax(axis=1).tolist()
    share = {names[post.team_ids[c]]: best.count(j) / len(best) for j, c in enumerate(cols)}
    return {t: round(v, 3) for t, v in sorted(share.items(), key=lambda x: -x[1]) if v >= 0.01}


def write(name, rows, sep=","):
    with open(OUT / name, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter=sep)
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    con = duckdb.connect("data/u17.duckdb", read_only=True)
    write("title_odds.csv", title_odds(con))
    write("birth_quarters.csv", birth_quarters())
    write("top_players.csv", forest(con), sep=";")
    write("radar.csv", radar(con))
    write("title_race.csv", title_race(con))
    write("level_rating.csv", level_rating(con))
    (OUT / "level_labels.tex").write_text(level_labels(con), encoding="utf-8")
    (OUT / "xi.tex").write_text(xi_nodes(team_of_tournament()), encoding="utf-8")
    (OUT / "radar_labels.tex").write_text(radar_nodes(radar_labels(con)), encoding="utf-8")
    checks = dict(forecast_score(forecast_games(con)), p_strongest=p_strongest(con))
    (OUT / "forecast.json").write_text(json.dumps(checks, indent=1, ensure_ascii=False), encoding="utf-8")
    for old in OUT.glob("radar_labels.csv"):
        old.unlink()
    print("wrote", *sorted(p.name for p in OUT.iterdir()))

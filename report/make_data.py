"""Write the report's chart data (report/csv/*.csv) from the local database: run after `u17 update`.

    uv run python report/make_data.py

Files with player names use ';' as separator (names never contain one); LaTeX special characters are escaped and
letters outside the T1 font encoding are reduced to their base letter, so pdflatex always compiles.
"""
import csv
import json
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


def title_odds(con, n=8):
    rows = con.execute("""
        with now as (select team_id, p_win from sim_odds where checkpoint = 'today'),
             pre as (select team_id, p_win from sim_odds where checkpoint = 'pre')
        select replace(t.name, ' U17', ''), 100 * coalesce(pre.p_win, 0), 100 * now.p_win
        from now join teams t using (team_id) left join pre using (team_id)
        order by now.p_win desc limit ?""", [n]).fetchall()
    return [dict(team=t, pre=round(a, 1), now=round(b, 1)) for t, a, b in reversed(rows)]  # top team drawn last = on top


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
    out = []
    for nm, r, s in rows:  # label on the right; on the left if it would sit on a label already placed
        clash = any(abs(o["radar"] - r) < 0.12 and abs(o["score"] - s) < 0.12 and o["anchor"] == "west" for o in out)
        out.append(dict(radar=round(r, 3), score=round(s, 3), label=tex(nm.split()[-1]),
                        anchor="east" if clash else "west"))
    return out


def radar_nodes(labels) -> str:
    """TikZ nodes for the labelled gems, \\input inside the axis of the report's hidden-gems map."""
    return "".join(f"\\node[gemlabel, anchor={d['anchor']}] at (axis cs:{d['radar']},{d['score']}) {{{d['label']}}};\n"
                   for d in labels)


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
    (OUT / "radar_labels.tex").write_text(radar_nodes(radar_labels(con)), encoding="utf-8")
    for old in OUT.glob("radar_labels.csv"):
        old.unlink()
    print("wrote", *sorted(p.name for p in OUT.iterdir()))

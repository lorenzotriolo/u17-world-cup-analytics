"""Command line: `u17 update`, `u17 simulate`, `u17 export-site`, `u17 export-public`, `u17 serve`.

The models run on a DuckDB database of match data (data/u17.duckdb). Data collection is not part of this
repository: see the README.
"""

from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path

from u17.config import Settings, load_settings

log = logging.getLogger("u17")


def update(settings: Settings | None = None, method: str | None = None) -> int:
    """Refit every model on the database, in dependency order, and simulate the tournament. Returns an exit code."""
    from u17 import db, quality
    from u17.models import (gems, lineups, obscurity, opponent, performance, rating, roles, scouting, shrinkage,
                            styles, xg)

    settings = settings or load_settings()
    if not Path(settings.db_path).exists():
        print(f"no database at {settings.db_path}: see the README, section 'Data'")
        return 1
    t0 = time.monotonic()
    con = db.connect(settings.db_path)
    try:
        db.init_schema(con)
        for issue in quality.run(con):
            if issue.severity == "error":
                log.error("quality: %s", issue.detail)
        roles.assign(con)
        rep = xg.run(con)  # before shrinkage: the player model reads the per-match xg metric
        if rep is not None:
            print(f"[xg] {rep.n_shots} shots, out-of-fold log loss {rep.log_loss:.3f} "
                  f"(constant rate {rep.baseline_log_loss:.3f}), C={rep.C}")
        opponent.fit(con, beta=settings.model.opp_prior_beta, ridge=settings.model.opp_ridge)
        shrinkage.run(con, method=method or settings.model.method)
        performance.run(con)
        rating.run(con)
        lineups.run(con)  # after the rating: the best XI per team picks players by tournament rating
        obscurity.run(con)
        gems.run(con)
        scouting.run(con)
        styles.run(con)
        _simulate(con, settings)
    finally:
        con.close()
    print(f"update done in {time.monotonic() - t0:.0f}s")
    return 0


def _simulate(con, settings: Settings) -> None:
    """Tournament simulation; a failure must not stop the rest of the update."""
    from u17.models import simulate

    try:
        runs = simulate.run(con, settings, cache_dir=settings.data_dir / "sim_cache")
    except Exception as e:
        log.exception("simulation failed")
        print(f"[sim] skipped: {type(e).__name__}: {e}")
        return
    print(f"[sim] checkpoints simulated: {', '.join(runs) or 'none'}")


def simulate_cmd(settings: Settings | None = None) -> int:
    from u17 import db

    settings = settings or load_settings()
    t0 = time.monotonic()
    con = db.connect(settings.db_path)
    try:
        _simulate(con, settings)
        names = dict(con.execute("select team_id, name from teams").fetchall())
        top = con.execute("select team_id, p_win from sim_odds where checkpoint = 'today' and p_qf > 0 "
                          "order by p_win desc limit 8").fetchall()
        print("title odds today:", ", ".join(f"{names.get(t, t)} {p:.1%}" for t, p in top))
        sur = con.execute("select team_id, reached_stage - expected_stage as d from sim_surprise "
                          "order by d desc limit 6").fetchall()
        print("biggest surprises:", ", ".join(f"{names.get(t, t)} {d:+.1f}" for t, d in sur))
    finally:
        con.close()
    print(f"simulate done in {time.monotonic() - t0:.0f}s")
    return 0


def serve(port: int, root: Path = Path("site")) -> None:
    import functools
    import http.server

    class Handler(http.server.SimpleHTTPRequestHandler):
        protocol_version = "HTTP/1.1"  # keep-alive: fewer sockets, avoids resets seen on Windows with HTTP/1.0

        def end_headers(self):
            self.send_header("Cache-Control", "no-cache")
            super().end_headers()

    handler = functools.partial(Handler, directory=str(root))
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        print(f"site on http://127.0.0.1:{port}/ (Ctrl+C to stop)")
        httpd.serve_forever()


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="u17")
    sub = p.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("update", help="refit every model on the database and simulate the tournament")
    u.add_argument("--method", choices=["nuts", "advi"], default=None, help="default: settings.toml [model].method")
    sub.add_parser("simulate", help="refit the team model and simulate the tournament")
    w = sub.add_parser("export-site", help="write the site's JSON (derived data only) to site/data")
    w.add_argument("--out", default="site/data")
    e = sub.add_parser("export-public", help="write only derived tables to a separate database")
    e.add_argument("--out", default="public/derived.duckdb")
    v = sub.add_parser("serve", help="open the site on a local server")
    v.add_argument("--port", type=int, default=8600)
    args = p.parse_args(argv)
    if args.cmd == "update":
        raise SystemExit(update(method=args.method))
    elif args.cmd == "simulate":
        raise SystemExit(simulate_cmd())
    elif args.cmd == "export-site":
        from u17.site_export import export_site

        st = load_settings()
        m = st.model
        files = export_site(st.db_path, Path(args.out), gem_rule={
            "min_minutes": m.gem_min_minutes, "min_p_top20": m.gem_min_p_top20, "min_obscurity": m.gem_min_obscurity})
        print(f"wrote {len(files)} files to {args.out}")
    elif args.cmd == "export-public":
        from u17.export import export_public

        tables = export_public(load_settings().db_path, Path(args.out))
        print(f"exported {len(tables)} tables to {args.out}: {', '.join(tables)}")
    elif args.cmd == "serve":
        serve(args.port)

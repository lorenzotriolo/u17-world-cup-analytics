import pytest

from u17 import cli, db
from u17.models import gems, lineups, obscurity, opponent, performance, rating, roles, scouting, shrinkage, styles, xg


def test_update_without_database_explains_and_fails(settings, capsys):
    assert cli.update(settings) == 1
    assert "no database" in capsys.readouterr().out


def test_update_refits_models_in_dependency_order(settings, monkeypatch):
    con = db.connect(settings.db_path)
    db.init_schema(con)
    con.close()
    calls = []
    for name, mod, fn in [("roles", roles, "assign"), ("xg", xg, "run"), ("opponent", opponent, "fit"),
                          ("shrinkage", shrinkage, "run"), ("performance", performance, "run"),
                          ("rating", rating, "run"), ("lineups", lineups, "run"),
                          ("obscurity", obscurity, "run"), ("gems", gems, "run"), ("scouting", scouting, "run"),
                          ("styles", styles, "run")]:
        monkeypatch.setattr(mod, fn, lambda *a, _n=name, **k: calls.append(_n))
    monkeypatch.setattr(cli, "_simulate", lambda con, s: calls.append("simulate"))
    assert cli.update(settings) == 0
    assert calls == ["roles", "xg", "opponent", "shrinkage", "performance", "rating", "lineups", "obscurity", "gems", "scouting",
                     "styles", "simulate"]


def test_main_has_no_collection_command():
    with pytest.raises(SystemExit):
        cli.main(["collect"])

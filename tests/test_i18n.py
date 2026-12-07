import csv
import json
import re
import tomllib
from pathlib import Path

LANGS = ("it", "en", "es")
I18N = Path("site/js/i18n")


def strings(lang: str) -> dict:
    src = (I18N / f"{lang}.js").read_text(encoding="utf-8")
    m = re.search(r"/\*T\*/(.*)/\*end\*/", src, re.S)
    assert m, f"{lang}.js: strings must sit between /*T*/ and /*end*/"
    return json.loads(m.group(1))


def flat(d: dict, prefix: str = "") -> dict[str, str]:
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out |= flat(v, f"{prefix}{k}.")
        else:
            out[f"{prefix}{k}"] = v
    return out


def test_string_files_have_identical_keys():
    keys = {lang: set(flat(strings(lang))) for lang in LANGS}
    assert keys["en"] == keys["it"], sorted(keys["en"] ^ keys["it"])
    assert keys["es"] == keys["it"], sorted(keys["es"] ^ keys["it"])


def test_placeholders_match_across_languages():
    it = flat(strings("it"))
    for lang in ("en", "es"):
        other = flat(strings(lang))
        for k, v in it.items():
            assert set(re.findall(r"\{(\w+)\}", v)) == set(re.findall(r"\{(\w+)\}", other[k])), (lang, k)


def test_glossaries_same_keys_all_languages():
    def keys(lang):
        g = tomllib.loads(Path(f"config/glossary_{lang}.toml").read_text("utf-8"))
        return {(s, n, f) for s, sec in g.items() for n, e in sec.items() for f in e if e[f].strip()}

    it = keys("it")
    assert keys("en") == it
    assert keys("es") == it


def test_codes_have_spanish_names():
    rows = list(csv.DictReader(Path("config/fifa_codes.csv").open(encoding="utf-8")))
    assert rows and all(r.get("name_es", "").strip() for r in rows)


def test_no_hardcoded_italian_in_pages():
    words = [" su ", "giocatori", "stranieri", "primi", "ogni 90'", "it-IT", "più", "meno",
             "Cos'è", "Come leggerlo", "Un esempio", "Attenzione", "Chiudi"]
    hits = []
    for f in [*sorted(Path("site/js/pages").glob("*.js")), *(Path("site/js") / n for n in ("model.js", "charts.js", "ui.js", "shell.js"))]:
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            code = re.sub(r"\bt\(\"[^\"]*\"|page\(\"\w+\"|[\w-]+\.html", "", line)  # t("key") and page links are fine
            if code.lstrip().startswith(("//", "*", "/*", "const NAV")):  # NAV holds page ids
                continue
            for w in words:
                for lit in re.findall(r"\"[^\"]*\"|`[^`]*`|'[^']*'", code):
                    if w in lit:
                        hits.append(f"{f.name}:{n}: {w.strip()}")
    assert not hits, hits


JS = [p for p in Path("site/js").rglob("*.js") if "i18n" not in p.parts and "vendor" not in p.parts]
# keys built at runtime from a prefix, e.g. t(`stage.${s}`): their family must exist
DYNAMIC = re.compile(r"\bt\(`(\w+)\.\$\{")


def test_every_used_string_key_exists():
    it = flat(strings("it"))
    missing = []
    for f in JS:
        src = f.read_text(encoding="utf-8")
        for k in re.findall(r"\bt\(\"([\w.]+)\"", src):
            if k not in it:
                missing.append(f"{f.name}: {k}")
        for fam in DYNAMIC.findall(src):
            if not any(x.startswith(fam + ".") for x in it):
                missing.append(f"{f.name}: {fam}.*")
    assert not missing, missing


def test_every_used_glossary_key_exists():
    g = tomllib.loads(Path("config/glossary_it.toml").read_text("utf-8"))
    have = {f"{s}.{n}" for s, sec in g.items() for n in sec}
    missing = []
    for f in JS:
        src = f.read_text(encoding="utf-8")
        for a, b in re.findall(r"\bgi\(\"([\w.]+)\"\)|\bg: \"([\w.]+)\"", src):
            if (a or b) not in have:
                missing.append(f"{f.name}: {a or b}")
    assert not missing, missing


def test_pizza_legend_escapes_names():
    src = Path("site/js/charts.js").read_text(encoding="utf-8")
    body = src[src.index("export function pizza("):]
    body = body[:body.index("\nexport function", 1)]
    for expr in ("compare.name", "groups[g]", "${median}"):
        for m in re.finditer(re.escape(expr), body):
            assert "esc(" in body[max(0, m.start() - 6):m.start() + 2], f"{expr} reaches HTML unescaped"


def test_pages_use_the_shared_winner_rule():
    """A level match with no shoot-out stored has no winner; only model.winner() knows that."""
    hits = [f"{f.name}:{n}" for f in JS if f.name != "model.js"
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if "pens_home >" in line]
    assert not hits, hits


def test_one_minutes_floor_for_rankings():
    """The score is already shrunk towards the role mean; rankings add only a one-match floor, defined once."""
    model = Path("site/js/model.js").read_text(encoding="utf-8")
    assert "export const RANK_MIN_MINUTES = 90;" in model
    hits = [f"{f.name}:{n}" for f in JS for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
            if re.search(r"minutes >= 180|const MIN = 180|m: 180\b", line)]
    assert not hits, hits

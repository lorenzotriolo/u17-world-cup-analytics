# U17 World Cup Qatar 2026: level or luck?

Bayesian models and a scouting website for the FIFA U-17 World Cup 2026: who was going to win, how each team
plays, and which young players really stood out once you account for the minutes they played and the opponents
they faced. It was updated after every matchday. The tournament is over and **Italy are the champions**.

**[Open the site](https://lorenzotriolo.github.io/u17-world-cup-analytics/)** ·
**[Read the paper (PDF)](U17_World_Cup_2026_paper.pdf)** · [Highlights](#highlights) ·
[What the site shows](#what-the-site-shows) · [How it works](#how-it-works) · [Run it](#run-it)

![Title odds from 20,000 simulated tournaments](docs/img/simulation.jpg)

## Highlights

The paper asks one question: **how much of what a single youth tournament shows reflects real level, and how
much is chance and context?** One tournament shows who played well, but it ranks teams and players only
within wide intervals.

| | |
|---|---|
| Champions | **Italy**, 3–1 against Spain in the final (13 December); Senegal third |
| Italy's odds | 5.9% before kick-off (fifth favourite), 41% before the final |
| Strongest team for the model | Brazil, out in the quarter-finals on penalties against Italy; Italy third |
| Match forecasts, each from earlier matches only | the favourite advanced in 24 of 32 knockout matches and won 61 of the 86 matches with a winner; the better team in the senior FIFA ranking did so in 23 and 66 |
| What players did vs how good they are | rank correlation 0.88, but on the same matches: equally good players would already give about 0.73, and group-stage ratings say little about knockout ones (0.28) |
| Hidden gems | 22, 13 of them from African teams |
| Born in 2009, the first eligible year | 79%, yet the younger players perform almost as well once selected |

**The model's team of the tournament** (4-3-3, tournament rating, at most three players per nation):

```
          Driessen BEL      Trujillano ESP      Rafa Cruz ESP
          Diawara MLI       Amaaouch FRA        Kutleshi AUS
   Pesquer ESP     Coulibaly MLI     Thior SEN      Sacko MLI
                            Galliera ITA
```

A statistical pick, not an official award. On the site you can switch formation (six of them) and phase
(whole tournament, group stage, knockout stage), and see one team per continent.

## What the site shows

The site is in Italian, English and Spanish, works on phone and desktop, and every number has an "i" card that
explains it in plain language.

| Page | What you get |
|---|---|
| **Home** | The champion and the podium, the best player slice by slice (outfield player or goalkeeper), the team of the tournament on a pitch in six formations and three phases, and how the pre-tournament odds compare with what happened. |
| **Simulation** | The odds before kick-off, how they moved after each round, and which teams went further than expected. You can also replay the bracket yourself. |
| **Groups and bracket** | Standings, results and the knockout path. |
| **Teams** | Attack and defence strength with their uncertainty, playing style, the best XI in the most used formation, squad and clubs. |
| **Players** | Two measures: a score per role (estimated level, with a 90% interval and the chance of being in the top 20% of the role) and a tournament rating that counts goals and assists in full. Rankings per role and per team, and the five most similar players. |
| **Talents** | Hidden gems from small national teams and little-known clubs, a team of the tournament per continent, the relative age effect and the youngest players who already rank highly. |
| **Where they play** | The clubs and leagues behind each squad. |
| **Playing styles** | Teams placed on a map by how they press, keep the ball and attack, grouped into style families. |
| **Watchlist** | Follow players and export them to CSV. The list stays in your browser. |

![Teams on the map of playing styles](docs/img/styles.jpg)

## How it works

```mermaid
flowchart LR
  A[(Match data<br/>DuckDB)] --> B[Models<br/>PyMC, scikit-learn]
  B --> C[Derived numbers<br/>site/data/*.json]
  C --> D[Static site<br/>HTML + JS modules]
  B --> E[Paper<br/>report/]
```

| Model | What it does |
|---|---|
| Team strength | Hierarchical Bayesian Poisson model of attack and defence, centred on senior FIFA ranking, U-17 history and club level. Refitted after every round. |
| Tournament simulation | 20,000 runs of the remaining fixtures, one posterior draw per run, so the uncertainty about each team is carried into the odds. |
| Expected goals (xG) | Regularised logistic regression on shot maps (distance, angle, header, set piece, fast break), validated by match. |
| Player metrics | Hierarchical shrinkage per role: few minutes keep the estimate near the role average, and a metric that varies more from match to match gets a wider interval. Counts are adjusted for the opponent's strength, defensive counts for the opponent's possession. |
| Goalkeepers | Goals prevented: goals conceded against the goals expected from the shots on target faced. |
| Tournament rating | What a player did: per-90 production and totals, with two matches of role average added, goals and assists counted in full, knockout matches weighted a little more. Also computed per phase. |
| Similar players | Cosine similarity between standardised role profiles, built from the shrunk estimates. |
| Hidden gems | Role score combined with an under-the-radar index (nation, club, media visibility). |
| Playing styles | Seven team statistics, a PCA map and a Gaussian mixture with the number of families chosen by BIC. |

## Run it

Needs [uv](https://docs.astral.sh/uv/) and Python 3.13.

```powershell
uv sync
uv run pytest            # the test suite needs no data
uv run u17 update        # refit every model on data/u17.duckdb and simulate the tournament
uv run u17 export-site   # write site/data/*.json
uv run u17 serve         # open http://127.0.0.1:8600
```

`uv run u17 simulate` re-runs only the simulation and prints the title odds.
`uv run python report/make_data.py` refreshes the paper's charts after an update, and
`uv run python report/checks.py` recomputes the numbers behind its caveats.

## Data

The match data come from FotMob (line-ups and match statistics), SofaScore (shot maps, pre-tournament results),
Transfermarkt (senior FIFA ranking, U-17 history) and the official FIFA squad list (clubs, heights). Data
collection and the database itself are not part of this repository: the models expect a DuckDB file at
`data/u17.duckdb` with the tables described in [`src/u17/db.py`](src/u17/db.py). `data/` and `site/data/` are
git-ignored on this branch; the [live site](https://lorenzotriolo.github.io/u17-world-cup-analytics/) is served
from the `gh-pages` branch, which holds the site with the numbers it shows (model outputs and per-player and
per-team aggregates, no raw source data).

Not affiliated with FIFA, FotMob, SofaScore or Transfermarkt. Their names and data belong to them.

## Project layout

```
src/u17/
  models/       team strength, simulation, xG, player metrics, similar players, styles, gems, relative age
  transform/    group standings and bracket logic
  db.py         database schema
  site_export.py
config/         role weights, glossaries (it/en/es), club and country tiers
site/           the static site, no build step; d3, Observable Plot and flag-icons vendored with licences
report/         the paper (LaTeX) and the script that writes its chart data
tests/
docs/img/       screenshots
```

## Windows notes

- If `uv` fails with certificate errors, set `$env:UV_NATIVE_TLS = "1"`.
- PyMC compiles models with Numba, whose DLLs fail to load when a path is longer than 260 characters. If the
  project sits in a deeply nested folder, keep the virtual environment somewhere short:

  ```powershell
  $env:UV_PROJECT_ENVIRONMENT = "$HOME\.venvs\u17-world-cup-analytics"
  uv sync
  ```

## Licence

Code under the [MIT licence](LICENSE). The vendored libraries in `site/vendor/` keep their own licences.

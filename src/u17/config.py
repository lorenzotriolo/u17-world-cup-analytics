"""Settings loaded from config/settings.toml (all fields have defaults)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

@dataclass
class ModelSettings:
    method: str = "nuts"  # nuts | advi
    draws: int = 1000
    seed: int = 17
    opp_prior_beta: float = 0.3
    opp_ridge: float = 2.0
    gem_min_minutes: int = 90
    gem_min_p_top20: float = 0.5
    gem_min_obscurity: float = 0.6
    obscurity_weights: dict = field(default_factory=lambda: {"nation": 0.4, "club": 0.4, "media": 0.2})
    sim_half_life_months: float = 12
    sim_friendly_weight: float = 0.5
    sim_n: int = 20000
    sim_draws: int = 1000
    sim_samples: int = 500


@dataclass
class Settings:
    data_dir: Path = Path("data")
    model: ModelSettings = field(default_factory=ModelSettings)

    @property
    def db_path(self) -> Path:
        return Path(self.data_dir) / "u17.duckdb"


def load_settings(path: Path = Path("config/settings.toml")) -> Settings:
    path = Path(path)
    if not path.exists():
        return Settings()
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    model_raw = raw.pop("model", {})
    known = {f.name for f in fields(Settings)}
    kwargs = {k: v for k, v in raw.items() if k in known}
    if "data_dir" in kwargs:
        kwargs["data_dir"] = Path(kwargs["data_dir"])
    mknown = {f.name for f in fields(ModelSettings)}
    model = ModelSettings(**{k: v for k, v in model_raw.items() if k in mknown})
    return Settings(**kwargs, model=model)

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import yaml

def _find_root() -> Path:
    """The repo the user is standing in (RTQ_ROOT, else the nearest parent of the working directory with
    config/pipeline.yaml), falling back to the source checkout. Using the working directory first means a second
    clone never reads or writes the outputs of the checkout the package happens to be installed from."""
    import os

    if os.environ.get("RTQ_ROOT"):
        return Path(os.environ["RTQ_ROOT"]).resolve()
    for d in [Path.cwd().resolve(), *Path.cwd().resolve().parents]:
        if (d / "config" / "pipeline.yaml").exists():
            return d
    return Path(__file__).resolve().parents[2]


ROOT = _find_root()


@dataclass
class Config:
    raw: dict
    root: Path = ROOT

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        p = Path(path) if path else ROOT / "config" / "pipeline.yaml"
        return cls(yaml.safe_load(p.read_text()))

    def path(self, key: str) -> Path:
        return self.root / self.raw["paths"][key]

    def __getitem__(self, key):
        return self.raw[key]

    def get(self, key, default=None):
        return self.raw.get(key, default)

    @property
    def seed(self) -> int:
        return int(self.raw["seed"])

    @property
    def fresh(self) -> bool:
        """A fresh run: a new seed, one pass over a new plan, and no hand review (that was done on the committed
        dataset only)."""
        return bool(self.raw.get("fresh"))

    def use_seed(self, seed: int) -> None:
        self.raw["seed"] = int(seed)
        self.raw["fresh"] = True


def derived_seed(global_seed: int, *parts: str) -> int:
    """Stable per-item seed: sha256(global_seed:part1:part2...) mod 2**31."""
    h = hashlib.sha256(":".join([str(global_seed), *parts]).encode()).hexdigest()
    return int(h, 16) % (2**31)

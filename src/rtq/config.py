from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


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

    @property
    def seed(self) -> int:
        return int(self.raw["seed"])


def derived_seed(global_seed: int, *parts: str) -> int:
    """Stable per-item seed: sha256(global_seed:part1:part2...) mod 2**31."""
    h = hashlib.sha256(":".join([str(global_seed), *parts]).encode()).hexdigest()
    return int(h, 16) % (2**31)

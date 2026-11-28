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

    @property
    def eval_dataset(self) -> Path:
        """The JSONL the judge and the report grade: --dataset, else the file generate last wrote."""
        return Path(self.raw.get("eval_dataset") or self.path("out_dir") / "dataset.jsonl")

    @property
    def reviewed(self) -> bool:
        """True only when the graded JSONL is the file my hand review in analysis/ was done on (same sha256)."""
        p, ds = self.root / "analysis" / "reviewed_dataset.sha256", self.eval_dataset
        return p.exists() and ds.exists() and hashlib.sha256(ds.read_bytes()).hexdigest() == p.read_text().split()[0]

    @property
    def with_generation_records(self) -> bool:
        """Generation's own records in out/ (plan, attempts, re-check rounds) describe the graded JSONL only when it
        is the file generate just wrote. Grading any other JSONL leaves them out."""
        gen, ds = self.path("out_dir") / "dataset.jsonl", self.eval_dataset
        return gen.exists() and ds.exists() and gen.read_bytes() == ds.read_bytes()


def derived_seed(global_seed: int, *parts: str) -> int:
    """Stable per-item seed: sha256(global_seed:part1:part2...) mod 2**31."""
    h = hashlib.sha256(":".join([str(global_seed), *parts]).encode()).hexdigest()
    return int(h, 16) % (2**31)

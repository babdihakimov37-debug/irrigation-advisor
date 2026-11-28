"""Approved study design (config/study.json): collection window, chronological split, statistical settings."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from .config import REPO_ROOT

STUDY_FILE = Path(os.environ.get("STUDY_CONFIG") or REPO_ROOT / "config" / "study.json")


def _d(text: str) -> date:
    return date.fromisoformat(text)


@dataclass(frozen=True)
class StudyConfig:
    start: date
    end: date
    train: tuple[date, date]
    embargo: tuple[date, ...]            # individual embargo days (excluded from every partition)
    validation: tuple[date, date]
    test: tuple[date, date]
    min_dates_per_site: int = 24
    min_usable_site_days: int = 96
    bootstrap_block_days: int = 3
    bootstrap_resamples: int = 5000
    bootstrap_seed: int = 20261116

    @property
    def target_dates(self) -> list[date]:
        return [self.start + timedelta(days=i) for i in range((self.end - self.start).days + 1)]

    def split_of(self, d: date) -> str:
        """'train' | 'validation' | 'test' | 'embargo' | 'outside' - chronological, never by site."""
        if d in self.embargo:
            return "embargo"
        for name, (lo, hi) in (("train", self.train), ("validation", self.validation), ("test", self.test)):
            if lo <= d <= hi:
                return name
        return "outside"

    @classmethod
    def from_dict(cls, raw: dict) -> "StudyConfig":
        embargo = tuple(_d(x) for x in raw["embargo"])
        cfg = cls(
            start=_d(raw["start"]), end=_d(raw["end"]),
            train=(_d(raw["train"][0]), _d(raw["train"][1])),
            embargo=embargo,
            validation=(_d(raw["validation"][0]), _d(raw["validation"][1])),
            test=(_d(raw["test"][0]), _d(raw["test"][1])),
            min_dates_per_site=int(raw.get("min_dates_per_site", 24)),
            min_usable_site_days=int(raw.get("min_usable_site_days", 96)),
            bootstrap_block_days=int(raw.get("bootstrap_block_days", 3)),
            bootstrap_resamples=int(raw.get("bootstrap_resamples", 5000)),
            bootstrap_seed=int(raw.get("bootstrap_seed", 20261116)),
        )
        cfg.validate()
        return cfg

    def validate(self) -> None:
        parts = [("train", self.train), ("validation", self.validation), ("test", self.test)]
        for name, (lo, hi) in parts:
            if lo > hi:
                raise ValueError(f"{name} range is reversed")
        ordered = sorted(parts, key=lambda p: p[1][0])
        for (n1, (_, h1)), (n2, (l2, _)) in zip(ordered, ordered[1:]):
            if h1 >= l2:
                raise ValueError(f"{n1} and {n2} overlap")
            if (l2 - h1).days < 2:
                raise ValueError(f"no embargo day between {n1} and {n2}")
        if [p[0] for p in ordered] != ["train", "validation", "test"]:
            raise ValueError("split must be chronological: train < validation < test")
        if self.start > self.end:
            raise ValueError("start after end")


def load_study(path: Path | str = STUDY_FILE) -> StudyConfig:
    return StudyConfig.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

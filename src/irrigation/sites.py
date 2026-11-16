"""The four study sites from the approved proposal (Section 3)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Site:
    name: str
    region: str
    latitude: float
    longitude: float
    timezone: str = "Asia/Tashkent"


SITES: tuple[Site, ...] = (
    Site("Fergana", "Fergana Valley", 40.38, 71.78),
    Site("Gulistan", "Syrdarya", 40.49, 68.78),
    Site("Samarkand", "Samarkand", 39.65, 66.96),
    Site("Urgench", "Khorezm", 41.55, 60.63),
)

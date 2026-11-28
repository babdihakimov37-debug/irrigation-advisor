"""Runtime configuration (environment variables, optional .env file)."""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

ATTRIBUTION = (
    "Weather data by Open-Meteo.com (https://open-meteo.com), licensed CC BY 4.0. "
    "Values are processed (stored per forecast snapshot; aggregated to local days later)."
)
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
ATTRIBUTION_ERA5 = (
    "Weather data by Open-Meteo.com (https://open-meteo.com), CC BY 4.0; ERA5 reanalysis (Hersbach et al., 2023): Copernicus "
    "Climate Change Service / ECMWF (generated using Copernicus Climate Change Service information). Values are processed."
)
DEFAULT_DATABASE_URL = "postgresql://irrigation:irrigation_local_pw@localhost:5432/irrigation"
REPO_ROOT = Path(__file__).resolve().parents[2]


def load_dotenv(path: str | Path = ".env") -> None:
    """Minimal .env loader: KEY=VALUE lines, never overrides real environment variables."""
    p = Path(path)
    if not p.is_file():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def detect_code_version() -> str:
    """Git commit hash of the running code ('-dirty' if tracked files are modified)."""
    env = os.getenv("CODE_VERSION")
    if env:
        return env
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=5, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=REPO_ROOT, capture_output=True, text=True, timeout=5, check=True,
        ).stdout.strip()
        return head + ("-dirty" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return "unknown"


@dataclass(frozen=True)
class Settings:
    database_url: str = DEFAULT_DATABASE_URL
    forecast_url: str = FORECAST_URL
    archive_url: str = ARCHIVE_URL
    archive_lookback_days: int = 10
    model: str = ""  # "" = provider default (best_match)
    past_days: int = 1
    forecast_days: int = 3
    http_timeout_s: float = 30.0
    max_retries: int = 3
    backoff_base_s: float = 2.0
    request_delay_s: float = 1.0
    raw_dir: Path = Path("data/raw")
    code_version: str = "unknown"

    @property
    def model_label(self) -> str:
        return self.model or "best_match"

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        env = os.environ
        return cls(
            database_url=env.get("DATABASE_URL", DEFAULT_DATABASE_URL),
            forecast_url=env.get("OPEN_METEO_URL", FORECAST_URL),
            archive_url=env.get("OPEN_METEO_ARCHIVE_URL", ARCHIVE_URL),
            archive_lookback_days=int(env.get("ARCHIVE_LOOKBACK_DAYS", "10")),
            model=env.get("OPEN_METEO_MODEL", "").strip(),
            past_days=int(env.get("OPEN_METEO_PAST_DAYS", "1")),
            forecast_days=int(env.get("OPEN_METEO_FORECAST_DAYS", "3")),
            http_timeout_s=float(env.get("HTTP_TIMEOUT_S", "30")),
            max_retries=int(env.get("HTTP_MAX_RETRIES", "3")),
            backoff_base_s=float(env.get("HTTP_BACKOFF_BASE_S", "2")),
            request_delay_s=float(env.get("REQUEST_DELAY_S", "1.0")),
            raw_dir=Path(env.get("RAW_DIR", "data/raw")),
            code_version=detect_code_version(),
        )

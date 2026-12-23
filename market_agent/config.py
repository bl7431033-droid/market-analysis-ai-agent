"""Load config.yaml + .env."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
ET = ZoneInfo("America/New_York")


@dataclass
class Config:
    watchlist: list[str]
    major_tickers: list[str]
    provider: str = "openai"
    model: str = "gpt-5.5"
    effort: str = "medium"
    research_max_searches: int = 8
    reports_dir: Path = field(default_factory=lambda: ROOT / "reports")
    finnhub_key: str | None = None

    @property
    def tracked(self) -> set[str]:
        return set(self.watchlist) | set(self.major_tickers)


def load_config() -> Config:
    load_dotenv(ROOT / ".env")
    raw = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    llm = raw.get("llm", {})
    return Config(
        watchlist=[t.upper() for t in raw.get("watchlist", [])],
        major_tickers=[str(t).upper() for t in raw.get("major_tickers", [])],
        provider=(provider := llm.get("provider", "openai").lower()),
        model=llm.get(f"{provider}_model") or llm.get("model") or
              ("gpt-5.5" if provider == "openai" else "claude-opus-5-5"),
        effort=llm.get("effort", "medium"),
        research_max_searches=int(llm.get("research_max_searches", 8)),
        reports_dir=ROOT / raw.get("reports_dir", "reports"),
        finnhub_key=os.getenv("FINNHUB_API_KEY") or None,
    )

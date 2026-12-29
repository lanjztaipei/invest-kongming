"""Bundled historical daily OHLC snapshots for Demo mode rate-limit fallback."""

from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Final

from app.core.atr import OHLCBar
from app.core.decimal_utils import to_decimal

_SNAPSHOT_FILE: Final[Path] = Path(__file__).with_name("demo_ohlc_snapshots.json")


@lru_cache(maxsize=1)
def _load_snapshot_bars() -> dict[str, tuple[OHLCBar, ...]]:
    raw = json.loads(_SNAPSHOT_FILE.read_text(encoding="utf-8"))
    parsed: dict[str, tuple[OHLCBar, ...]] = {}
    for symbol, rows in raw.items():
        bars = tuple(
            OHLCBar(
                date=date.fromisoformat(str(entry[0])),
                high=to_decimal(entry[1], "High"),
                low=to_decimal(entry[2], "Low"),
                close=to_decimal(entry[3], "Close"),
            )
            for entry in rows
        )
        parsed[str(symbol).upper()] = bars
    return parsed


class DemoSnapshotFetcher:
    """MarketDataFetcher serving bundled historical OHLC bars for the 5 demo tickers."""

    def fetch_daily_bars(self, symbol: str) -> list[OHLCBar]:
        bars = _load_snapshot_bars().get(symbol.upper())
        return list(bars) if bars is not None else []

from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))


def today() -> date:
    return date.fromisoformat(os.environ.get("LIBRARY_TODAY", "2026-12-15"))


def to_iso_datetime(day: str) -> str:
    """'2019-05-01' -> '2019-05-01T00:00:00+08:00'"""
    return datetime.combine(date.fromisoformat(day), datetime.min.time(), CST).isoformat()


def to_epoch_ms(day: str) -> int:
    """'2026-12-20' -> 东八区零点的毫秒时间戳"""
    return int(datetime.combine(date.fromisoformat(day), datetime.min.time(), CST).timestamp() * 1000)

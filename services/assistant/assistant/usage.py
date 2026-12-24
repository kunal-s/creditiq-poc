"""The model call log as the engine's Model usage section reads it (GET /v1/model-log/summary and /calls, the same
parameters and shapes as the document-processing service's): a summary by day, service, task and model, and a
filtered list of calls, newest first. Days are calendar days in the zone the caller names."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable
from zoneinfo import ZoneInfo

SERVICE = "assistant"
LIMIT_MAX = 500


def _zone(tz: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(tz or "UTC")
    except Exception:  # noqa: BLE001 - an unknown zone reads as UTC
        return ZoneInfo("UTC")


def window(start: date, end: date) -> tuple[str, str]:
    """A UTC window wide enough for any zone, to narrow the rows read before the exact day filter."""
    lo = datetime.combine(start - timedelta(days=1), time.min, timezone.utc)
    hi = datetime.combine(end + timedelta(days=2), time.min, timezone.utc)
    return lo.isoformat(timespec="milliseconds"), hi.isoformat(timespec="milliseconds")


def _at(row: dict) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(row["at"]))
    except (TypeError, ValueError, KeyError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def in_range(rows: Iterable[dict], start: date, end: date, tz: str | None) -> list[tuple[datetime, dict]]:
    zone = _zone(tz)
    lo = datetime.combine(start, time.min, zone)
    hi = datetime.combine(end + timedelta(days=1), time.min, zone)
    return [(at, r) for r in rows if (at := _at(r)) is not None and lo <= at < hi]


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 1)


def as_call(row: dict) -> dict:
    """One model_calls row in the engine's ModelCall shape."""
    return {"id": row["id"], "at": row["at"], "service": SERVICE, "task": row.get("task"), "provider": row.get("provider"),
            "model": row.get("model"), "mode": row.get("mode"), "source": row.get("source") or "live",
            "case_ref": row.get("case_ref"), "run_id": row.get("message_id"), "request_key": row.get("request_key"),
            "attempt": row.get("attempt"), "status": row.get("status"), "error_code": row.get("error_code"),
            "kind": row.get("kind"), "http_status": row.get("http_status"), "latency_ms": row.get("latency_ms"),
            "input_tokens": row.get("input_tokens"), "output_tokens": row.get("output_tokens"),
            "total_tokens": row.get("total_tokens"), "cached_tokens": row.get("cached_tokens"),
            "ratelimit_remaining_tokens": None, "ratelimit_remaining_requests": None,
            "retry_after_s": row.get("retry_after_s"), "message": None}


def summary(rows: Iterable[dict], start: date, end: date, tz: str | None) -> list[dict]:
    zone = _zone(tz)
    groups: dict[tuple, dict] = {}
    latencies: dict[tuple, list[float]] = {}
    for at, r in in_range(rows, start, end, tz):
        key = (at.astimezone(zone).date().isoformat(), SERVICE, r.get("task"), r.get("model"))
        g = groups.setdefault(key, {"day": key[0], "service": SERVICE, "task": key[2], "model": key[3], "calls": 0, "ok": 0,
                                    "errors": {}, "input_tokens": 0, "output_tokens": 0, "cached_tokens": 0,
                                    "live_calls": 0, "replay_hits": 0, "replay_misses": 0})
        g["calls"] += 1
        if r.get("status") == "ok":
            g["ok"] += 1
        else:
            name = r.get("kind") or r.get("error_code") or "unknown"
            g["errors"][name] = g["errors"].get(name, 0) + 1
        for f in ("input_tokens", "output_tokens", "cached_tokens"):
            g[f] += int(r.get(f) or 0)
        if r.get("source") == "replay_hit":
            g["replay_hits"] += 1
        elif r.get("source") == "replay_miss":
            g["replay_misses"] += 1
        else:
            g["live_calls"] += 1
            if r.get("latency_ms") is not None:
                latencies.setdefault(key, []).append(float(r["latency_ms"]))
    return [{**g, "latency_ms_p50": _pct(latencies.get(k, []), 0.5), "latency_ms_p95": _pct(latencies.get(k, []), 0.95)}
            for k, g in sorted(groups.items(), key=lambda kv: tuple(str(x) for x in kv[0]))]


def calls(rows: Iterable[dict], start: date, end: date, tz: str | None, *, status: str | None = None,
          kind: str | None = None, task: str | None = None, case_ref: str | None = None, limit: int = 50,
          offset: int = 0) -> dict:
    picked = []
    for at, r in in_range(rows, start, end, tz):
        if status and r.get("status") != status:
            continue
        if kind and (r.get("kind") or r.get("error_code")) != kind:
            continue
        if task and r.get("task") != task:
            continue
        if case_ref and r.get("case_ref") != case_ref:
            continue
        picked.append((at, r))
    picked.sort(key=lambda x: x[0], reverse=True)
    limit = max(1, min(int(limit), LIMIT_MAX))
    offset = max(0, int(offset))
    return {"total": len(picked), "rows": [as_call(r) for _, r in picked[offset:offset + limit]]}

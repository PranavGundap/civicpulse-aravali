"""Single source of truth for service-request closure metrics.

Expected row fields:
    created_at: ISO date/datetime string or datetime
    closed_at: ISO date/datetime string or None
    status: status text; "closed" identifies a closed row

All durations are returned in hours. The allowed closure time (SLA) is
provided to calculate_metrics() as a timedelta.
"""
from datetime import datetime, timedelta
from typing import Iterable, Mapping, Any


def _as_datetime(value: Any):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _percentile_90(values):
    """Nearest-rank 90th percentile (documented, deterministic definition)."""
    ordered = sorted(values)
    if not ordered:
        return None
    index = max(0, int((0.90 * len(ordered) + 0.999999999)) - 1)
    return ordered[index]


def calculate_metrics(
    rows: Iterable[Mapping[str, Any]],
    allowed_time: timedelta,
):
    """Calculate all five measures in one place.

    Definitions:
- volume: number of rows supplied.
- median_time_to_close_hours: median elapsed time for closed rows.
- p90_time_to_close_hours: nearest-rank 90th percentile elapsed time
      for closed rows.
- open_backlog: rows whose status is not "closed" (case-insensitive).
- share_closed_within_allowed_time: closed rows completed within
      allowed_time divided by all closed rows. Returned as a percentage.

    Rows without a valid created_at/closed_at pair are excluded from
    duration and SLA calculations, but remain included in volume/backlog.
    """
    rows = list(rows)
    closed_durations = []
    closed_within_allowed = 0

    for row in rows:
        is_closed = str(row.get("status", "")).strip().lower() == "closed"
        if not is_closed:
            continue

        created = _as_datetime(row.get("created_at"))
        closed = _as_datetime(row.get("closed_at"))
        if created is None or closed is None or closed < created:
            continue

        duration = closed - created
        closed_durations.append(duration.total_seconds() / 3600)
        if duration <= allowed_time:
            closed_within_allowed += 1

    closed_count = len(closed_durations)
    sorted_durations = sorted(closed_durations)

    if closed_count:
        middle = closed_count // 2
        if closed_count % 2:
            median = sorted_durations[middle]
        else:
            median = (sorted_durations[middle - 1] + sorted_durations[middle]) / 2
        p90 = _percentile_90(sorted_durations)
        within_share = (closed_within_allowed / closed_count) * 100
    else:
        median = None
        p90 = None
        within_share = None

    return {
        "volume": len(rows),
        "median_time_to_close_hours": median,
        "p90_time_to_close_hours": p90,
        "open_backlog": sum(
            1 for row in rows
            if str(row.get("status", "")).strip().lower() != "closed"
        ),
        "share_closed_within_allowed_time_pct": within_share,
    }

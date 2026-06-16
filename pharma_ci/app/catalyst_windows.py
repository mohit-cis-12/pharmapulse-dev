"""Catalyst readout-window helpers (D05 P033 S010 — date precision & windows).

A pharma catalyst date is almost never a real day: CT.gov completion dates come
as ``2026-03-15`` / ``2026-03`` / ``2026`` with an ACTUAL/ESTIMATED flag, and
corpus phrases as "Q3 2026" or "H2 2026". These pure helpers turn an
``event_date`` + ``date_precision`` into an honest ``(window_start, window_end)``
band, map a CT.gov date struct to precision + confidence, and roll the lifecycle
status (scheduled → occurred) without ever overriding slipped/cancelled.

No DB access — callers (landscape sync, corpus extraction, the backfill script)
persist the results on the ``Catalyst`` model.
"""
from __future__ import annotations

import calendar
from datetime import date


def derive_window(event_date: date, precision: str) -> tuple[date, date]:
    """The (window_start, window_end) band ``event_date`` falls in at ``precision``.

    day → the day itself; month → calendar month; quarter → calendar quarter;
    half → Jan1–Jun30 / Jul1–Dec31; year → calendar year. Unknown precisions are
    treated as month (the model's default) rather than silently collapsing to a
    fake point.
    """
    p = (precision or "").strip().lower()
    year = event_date.year
    if p == "day":
        return event_date, event_date
    if p == "quarter":
        start_month = 3 * ((event_date.month - 1) // 3) + 1
        end_month = start_month + 2
        return (
            date(year, start_month, 1),
            date(year, end_month, calendar.monthrange(year, end_month)[1]),
        )
    if p == "half":
        if event_date.month <= 6:
            return date(year, 1, 1), date(year, 6, 30)
        return date(year, 7, 1), date(year, 12, 31)
    if p == "year":
        return date(year, 1, 1), date(year, 12, 31)
    # "month" — and the fallback for any unknown precision string.
    last = calendar.monthrange(year, event_date.month)[1]
    return date(year, event_date.month, 1), date(year, event_date.month, last)


def precision_from_ctgov(date_str: str, date_type: str | None) -> tuple[str, float]:
    """Map a CT.gov date struct ('2026-03-03'|'2026-03'|'2026' + ACTUAL/ESTIMATED)
    to ``(precision, confidence)``. ACTUAL dates are near-certain (0.95); the
    default ESTIMATED/missing flag keeps the historic estimate confidence (0.6).
    """
    parts = (date_str or "").strip().split("-")
    if len(parts) >= 3:
        precision = "day"
    elif len(parts) == 2:
        precision = "month"
    else:
        precision = "year"
    confidence = 0.95 if (date_type or "").upper() == "ACTUAL" else 0.6
    return precision, confidence


def lifecycle_status(today: date, window_end: date, current_status: str) -> str:
    """Roll a catalyst's lifecycle status forward.

    slipped/cancelled are sticky (set by slip detection / curation — never
    auto-overridden); otherwise a window fully in the past means 'occurred',
    else the catalyst stays 'scheduled'.
    """
    if current_status in ("cancelled", "slipped"):
        return current_status
    if window_end < today:
        return "occurred"
    return "scheduled"

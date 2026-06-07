"""Trial diff engine (Phase 3) — pure, testable functions that turn two CT.gov
study versions into graded, interpreted changes.

Three steps, all side-effect-free so they unit-test offline:
  * ``normalize_snapshot(study_json)`` — pull the competitively-meaningful fields
    out of a CT.gov v2 ``protocolSection`` (works on current OR historical version
    docs — same shape).
  * ``diff_snapshots(old, new)`` — field-by-field comparison → raw changes with
    magnitude + direction.
  * ``grade(change, indication)`` — transparent materiality 0-100 + a competitive
    "so-what" sentence (rules-based; no black box).
"""
from __future__ import annotations

from typing import Any

# --- field → base materiality (how big this KIND of change is) -------------
_FIELD_BASE: dict[str, int] = {
    "status": 70,
    "primary_completion": 65,
    "completion": 50,
    "enrollment": 60,
    "phase": 75,
    "sites": 45,
    "start": 40,
    "sponsor": 70,
    "primary_outcomes": 60,
    "eligibility": 40,
}

# Status transitions that are loud regardless of field weight.
_TERMINAL = {"TERMINATED", "WITHDRAWN", "SUSPENDED"}
_POSITIVE_END = {"COMPLETED"}


def _partial_date(struct: dict | None) -> str | None:
    """CT.gov partial-date struct → 'YYYY-MM-DD' / 'YYYY-MM' string."""
    if not isinstance(struct, dict):
        return None
    return (struct.get("date") or "").strip() or None


def normalize_snapshot(study: dict) -> dict:
    """Extract the diff-relevant fields from a CT.gov study record."""
    proto = study.get("protocolSection", {}) if isinstance(study, dict) else {}
    ident = proto.get("identificationModule", {})
    status_mod = proto.get("statusModule", {})
    design = proto.get("designModule", {})
    sponsor_mod = proto.get("sponsorCollaboratorsModule", {})
    contacts = proto.get("contactsLocationsModule", {}) or {}
    outcomes = proto.get("outcomesModule", {}) or {}
    elig = proto.get("eligibilityModule", {}) or {}

    locations = contacts.get("locations") or []
    sites = [
        {
            "city": (loc.get("city") or "").strip(),
            "country": (loc.get("country") or "").strip(),
            "facility": (loc.get("facility") or "").strip(),
        }
        for loc in locations
    ]
    phases = design.get("phases") or []
    enroll = (design.get("enrollmentInfo") or {}).get("count")
    primaries = [
        (o.get("measure") or "").strip()
        for o in (outcomes.get("primaryOutcomes") or [])
        if (o.get("measure") or "").strip()
    ]
    return {
        "nct_id": ident.get("nctId"),
        "title": ident.get("briefTitle") or ident.get("officialTitle"),
        "status": status_mod.get("overallStatus"),
        "phase": "/".join(phases) if phases else None,
        "enrollment": int(enroll) if isinstance(enroll, int) else None,
        "start": _partial_date(status_mod.get("startDateStruct")),
        "primary_completion": _partial_date(status_mod.get("primaryCompletionDateStruct")),
        "completion": _partial_date(status_mod.get("completionDateStruct")),
        "sponsor": (sponsor_mod.get("leadSponsor") or {}).get("name"),
        "sites": sites,
        "sites_count": len(sites),
        "primary_outcomes": primaries,
        "min_age": elig.get("minimumAge"),
        "max_age": elig.get("maximumAge"),
    }


def _date_to_months(d: str | None) -> int | None:
    """'YYYY-MM[-DD]' → absolute month index, for slip/accel magnitude."""
    if not d:
        return None
    parts = d.split("-")
    try:
        y = int(parts[0]); m = int(parts[1]) if len(parts) > 1 else 1
        return y * 12 + m
    except (ValueError, IndexError):
        return None


def _site_label(site: dict) -> str:
    return ", ".join(p for p in (site.get("city"), site.get("country")) if p) or (
        site.get("facility") or "site"
    )


def diff_snapshots(old: dict, new: dict) -> list[dict]:
    """Return raw field changes between two normalized snapshots."""
    changes: list[dict] = []

    def add(field, o, n, magnitude=None, direction="none"):
        changes.append({
            "field": field, "old_value": o, "new_value": n,
            "magnitude": magnitude, "direction": direction,
        })

    # Scalar fields
    if old.get("status") != new.get("status"):
        add("status", old.get("status"), new.get("status"),
            magnitude=None, direction="flip")
    if old.get("phase") != new.get("phase"):
        add("phase", old.get("phase"), new.get("phase"), direction="flip")
    if old.get("sponsor") != new.get("sponsor"):
        add("sponsor", old.get("sponsor"), new.get("sponsor"), direction="flip")

    # Enrollment — signed magnitude
    oe, ne = old.get("enrollment"), new.get("enrollment")
    if oe != ne and (oe is not None or ne is not None):
        mag = None
        direction = "up" if (ne or 0) > (oe or 0) else "down"
        if oe:
            pct = round((ne - oe) / oe * 100)
            mag = f"{'+' if pct >= 0 else ''}{pct}%"
        add("enrollment", oe, ne, magnitude=mag, direction=direction)

    # Date fields — slip / accel by months
    for field in ("primary_completion", "completion", "start"):
        o, n = old.get(field), new.get(field)
        if o != n and (o or n):
            om, nm = _date_to_months(o), _date_to_months(n)
            mag, direction = None, "none"
            if om is not None and nm is not None:
                delta = nm - om
                if delta:
                    direction = "slip" if delta > 0 else "accel"
                    mag = f"{'slipped' if delta > 0 else 'pulled in'} {abs(delta)} mo"
            add(field, o, n, magnitude=mag, direction=direction)

    # Sites — added / removed
    def keyset(sites):
        return {f"{s.get('city','')}|{s.get('country','')}|{s.get('facility','')}" for s in (sites or [])}
    o_sites, n_sites = old.get("sites") or [], new.get("sites") or []
    ok, nk = keyset(o_sites), keyset(n_sites)
    added = [s for s in n_sites if f"{s.get('city','')}|{s.get('country','')}|{s.get('facility','')}" in (nk - ok)]
    removed = [s for s in o_sites if f"{s.get('city','')}|{s.get('country','')}|{s.get('facility','')}" in (ok - nk)]
    if added or removed:
        bits = []
        if added:
            bits.append("+" + str(len(added)) + " (" + "; ".join(_site_label(s) for s in added[:3]) + ")")
        if removed:
            bits.append("-" + str(len(removed)) + " (" + "; ".join(_site_label(s) for s in removed[:3]) + ")")
        add("sites", str(len(o_sites)), str(len(n_sites)),
            magnitude=" ".join(bits),
            direction="add" if len(n_sites) >= len(o_sites) else "remove")

    # Primary outcomes — changed set
    if (old.get("primary_outcomes") or []) != (new.get("primary_outcomes") or []):
        add("primary_outcomes",
            "; ".join(old.get("primary_outcomes") or [])[:300],
            "; ".join(new.get("primary_outcomes") or [])[:300],
            direction="flip")

    # Eligibility age band
    if old.get("min_age") != new.get("min_age") or old.get("max_age") != new.get("max_age"):
        add("eligibility",
            f"{old.get('min_age') or '?'}–{old.get('max_age') or '?'}",
            f"{new.get('min_age') or '?'}–{new.get('max_age') or '?'}",
            direction="flip")
    return changes


def grade(change: dict, indication: str | None = None) -> dict:
    """Add materiality (0-100) + a competitive so-what to a raw change."""
    field = change["field"]
    base = _FIELD_BASE.get(field, 40)
    direction = change.get("direction")
    old, new = change.get("old_value"), change.get("new_value")
    mat = base
    so_what = None

    if field == "status":
        nv = (new or "").upper()
        if nv in _TERMINAL:
            mat = 95
            so_what = f"Program halted ({new}) — likely whitespace opening in {indication or 'the indication'}."
        elif nv in _POSITIVE_END:
            mat = 80
            so_what = "Trial completed — watch for a topline readout/publication next."
        elif "RECRUITING" in nv and "NOT" not in nv:
            mat = 65
            so_what = "Recruitment opened — competitor program is progressing."
        else:
            mat = 70
            so_what = f"Status moved {old} → {new}."
    elif field == "enrollment":
        oe = int(old) if str(old or "").isdigit() else None
        ne = int(new) if str(new or "").isdigit() else None
        if oe and ne and ne < oe * 0.7:
            mat = 75
            so_what = f"Enrollment cut {change.get('magnitude')} ({old}→{new}) — recruitment trouble or protocol change."
        elif oe and ne and ne > oe * 1.3:
            mat = 60
            so_what = f"Enrollment expanded {change.get('magnitude')} — scaled ambition."
        else:
            mat = 50
            so_what = f"Enrollment {old}→{new}."
    elif field == "primary_completion":
        if direction == "slip":
            mat = 78
            so_what = f"Primary completion {change.get('magnitude')} ({old}→{new}) — readout delayed; timing window opens."
        elif direction == "accel":
            mat = 72
            so_what = f"Primary completion {change.get('magnitude')} ({old}→{new}) — readout pulled forward."
        else:
            mat = 60
            so_what = f"Primary completion {old}→{new}."
    elif field == "phase":
        mat = 80
        so_what = f"Phase changed {old} → {new} — pipeline advance/realignment."
    elif field == "sites":
        mat = 50
        so_what = f"Sites {old}→{new} ({change.get('magnitude')}) — geographic footprint shift."
    elif field == "sponsor":
        mat = 70
        so_what = f"Lead sponsor changed {old} → {new} — possible deal/transfer."
    elif field == "primary_outcomes":
        mat = 62
        so_what = "Primary endpoint(s) amended — interpret readout comparability carefully."
    elif field == "eligibility":
        mat = 42
        so_what = f"Eligibility age band {old} → {new}."
    else:
        so_what = f"{field} changed {old} → {new}."

    out = dict(change)
    out["materiality"] = max(0, min(100, mat))
    out["so_what"] = so_what
    return out


def diff_and_grade(old: dict, new: dict, indication: str | None = None) -> list[dict]:
    """Convenience: diff then grade, sorted by materiality desc."""
    graded = [grade(c, indication) for c in diff_snapshots(old, new)]
    graded.sort(key=lambda c: c["materiality"], reverse=True)
    return graded

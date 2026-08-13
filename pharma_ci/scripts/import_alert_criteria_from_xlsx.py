"""Import a CLIENT-TICKED Key Intelligence Topics workbook into a feed's alert matrix.

Closes the loop the tracker is designed for: send the client the workbook, they tick one Priority
column per topic they care about, and this reads the returned file straight into
``feed_alert_criteria``. No retyping 230 rows into the UI, and no chance of a transcription slip
between what the client agreed and what the platform will alert on.

Expected sheet shape (the shipped tracker):

    row 1   Key Intelligence Topics | What triggers an alert | Priority
    row 2                                                    | High Priority | Medium Priority | Low Priority
    row 3   1. Corporate Strategy & Financial Performance          <- section (single filled cell)
    row 4   <topic label>          | <trigger>             | ☐ | ☑ | ☐

Reads with the stdlib only (zipfile + ElementTree). openpyxl/pandas are not installed in the app
image and this must run there.

    python scripts/import_alert_criteria_from_xlsx.py <FEED_KEY> <path.xlsx> [--replace] [--apply]

Dry-run by DEFAULT. Nothing is written until you pass ``--apply``, because the failure mode that
matters here is silent: a renamed topic simply would not match, and you would find out weeks later
by not receiving an alert. The dry run prints every unmatched label.
"""
from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import delete, select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.feed_config import AlertTopic, FeedAlertCriterion  # noqa: E402

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

#: Anything an analyst might leave in a ticked cell. Excel checkbox fonts, a typed x, a yes.
_TICKED = {"☑", "☒", "x", "X", "yes", "y", "true", "1", "✓", "✔"}
#: The explicit "not ticked" glyph — listed so an unrecognised value is reported rather than
#: silently read as untucked.
_UNTICKED = {"☐", "", "-", "n", "no", "false", "0", "□"}

BANDS = ("high", "medium", "low")


def _col(ref: str) -> int:
    n = 0
    for ch in re.match(r"([A-Z]+)", ref).group(1):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def read_rows(path: str) -> list[list[str]]:
    """Every row as a list of cell strings — stdlib xlsx reader."""
    z = zipfile.ZipFile(path)
    shared: list[str] = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(f"{_NS}si"):
            shared.append("".join(t.text or "" for t in si.iter(f"{_NS}t")))
    sheet = next(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))
    rows: list[list[str]] = []
    for row in ET.fromstring(z.read(sheet)).iter(f"{_NS}row"):
        cells: dict[int, str] = {}
        for c in row.findall(f"{_NS}c"):
            v, isel = c.find(f"{_NS}v"), c.find(f"{_NS}is")
            if c.get("t") == "s" and v is not None:
                val = shared[int(v.text)]
            elif isel is not None:
                val = "".join(t.text or "" for t in isel.iter(f"{_NS}t"))
            elif v is not None:
                val = v.text or ""
            else:
                val = ""
            if val.strip():
                cells[_col(c.get("r"))] = val.strip()
        rows.append([cells.get(i, "") for i in range(max(cells) + 1 if cells else 0)])
    return rows


def parse(path: str) -> tuple[dict[str, list[str]], list[str]]:
    """``({topic label: [bands ticked]}, [unrecognised cell values])``."""
    picks: dict[str, list[str]] = {}
    odd: list[str] = []
    for r in read_rows(path):
        if not r or not r[0].strip():
            continue
        filled = [c for c in r if c.strip()]
        if len(filled) <= 1:          # section header or an instruction line
            continue
        label = r[0].strip()
        if label.lower().startswith("key intelligence topics"):
            continue          # the header row, which also has three filled cells
        ticked: list[str] = []
        for i, band in enumerate(BANDS):
            cell = (r[2 + i] if len(r) > 2 + i else "").strip()
            if cell in _TICKED:
                ticked.append(band)
            elif cell.lower() not in _UNTICKED:
                odd.append(f"{label!r} / {band}: {cell!r}")
        if ticked:
            picks[label] = ticked
    return picks, odd


def run(feed_key: str, path: str, replace: bool, apply: bool) -> int:
    picks, odd = parse(path)
    if odd:
        print(f"  {len(odd)} cell value(s) not recognised as ticked or unticked "
              f"— treated as UNTICKED, check these:")
        for o in odd[:15]:
            print(f"    {o}")

    with SessionLocal() as db:
        by_label = {label: tid for label, tid in db.execute(
            select(AlertTopic.label, AlertTopic.id)
        ).all()}
        matched = {label: bands for label, bands in picks.items() if label in by_label}
        missing = sorted(set(picks) - set(matched))

        print(f"\nimport_alert_criteria: {feed_key} <- {Path(path).name}")
        print(f"  {len(picks)} ticked topic(s) in the workbook, {len(matched)} matched the "
              f"catalogue, {len(missing)} unmatched")
        if missing:
            # Loud. An unmatched label is a topic the client asked for that the platform will
            # never alert on, and nothing else in the system would ever surface that.
            print("  UNMATCHED — these will NOT be imported. Either the label was edited in the\n"
                  "  workbook or the topic is not in the catalogue (add it on the screen first):")
            for m in missing:
                print(f"    - {m}")

        counts = {b: 0 for b in BANDS}
        for bands in matched.values():
            for b in bands:
                counts[b] += 1
        print("  cells to write: " + ", ".join(f"{b}={counts[b]}" for b in BANDS))

        if not apply:
            print("\n  DRY RUN — nothing written. Re-run with --apply to commit.")
            return 0

        if replace:
            db.execute(delete(FeedAlertCriterion).where(
                FeedAlertCriterion.feed_key == feed_key,
                FeedAlertCriterion.band.isnot(None),
            ))
        existing = {
            (tid, band) for tid, band in db.execute(
                select(FeedAlertCriterion.topic_id, FeedAlertCriterion.band).where(
                    FeedAlertCriterion.feed_key == feed_key,
                    FeedAlertCriterion.band.isnot(None),
                )
            ).all()
        }
        written = 0
        for label, bands in matched.items():
            for band in bands:
                if (by_label[label], band) in existing:
                    continue
                db.add(FeedAlertCriterion(
                    feed_key=feed_key, topic_id=by_label[label], band=band,
                ))
                written += 1
        db.commit()
        print(f"\n  WROTE {written} new cell(s)"
              + (" (existing band cells were replaced first)" if replace
                 else " (existing ticks kept; pass --replace to mirror the workbook exactly)"))
    return 0


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    if len(args) < 2:
        print(__doc__)
        return 2
    return run(args[0].upper(), args[1], "--replace" in flags, "--apply" in flags)


if __name__ == "__main__":
    sys.exit(main())

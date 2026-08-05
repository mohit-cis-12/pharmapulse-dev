"""P4-C3/C10 acceptance — signal detection + position-watch stay GLOBAL, not per-indication.

* **C3** — run_detectors is ONE corpus-wide pass: its 4 detectors each run exactly once per call,
  invariant to indication count (re-running detectors per indication would be 3,000× redundant).
* **C10** — position_watch is asset-driven: it calls emit_position_signals exactly ONCE over the
  union of Watchlist.products, never iterating indications. Adding indications doesn't change it.

Spied (no heavy real detection). Regression guards, mirroring P4-A3.
    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_signals_position_global.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

import app.foresight as FS
import app.signals as SIG
from app.database import SessionLocal
from app.models.therapy_area import TherapyArea
from workers import intelligence_tasks as IT

FAILURES: list[str] = []
_PREFIX = "ZZSIGC"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    # seed many indications — neither global pass should scale with them
    try:
        pos = 920
        for i in range(20):
            db.add(TherapyArea(key=f"{_PREFIX}{i}", label=f"zz sig {i}", position=pos, enabled=True,
                               activity_tier="hot"))
            pos += 1
        db.commit()

        # ── C3: run_detectors = 4 detectors, each once ──
        det = {"ne": 0, "vs": 0, "hi": 0, "ts": 0}
        orig_det = (SIG._detect_new_entrants, SIG._detect_volume_spikes,
                    SIG._detect_high_impact, SIG._detect_trial_status)
        SIG._detect_new_entrants = lambda *a, **k: det.__setitem__("ne", det["ne"] + 1) or 0
        SIG._detect_volume_spikes = lambda *a, **k: det.__setitem__("vs", det["vs"] + 1) or 0
        SIG._detect_high_impact = lambda *a, **k: det.__setitem__("hi", det["hi"] + 1) or 0
        SIG._detect_trial_status = lambda *a, **k: det.__setitem__("ts", det["ts"] + 1) or 0
        try:
            SIG.run_detectors(db, days=7)
            check("run_detectors: each of the 4 detectors ran exactly once (not per indication)",
                  det == {"ne": 1, "vs": 1, "hi": 1, "ts": 1}, str(det))
        finally:
            (SIG._detect_new_entrants, SIG._detect_volume_spikes,
             SIG._detect_high_impact, SIG._detect_trial_status) = orig_det

        # ── C10: position_watch calls emit_position_signals ONCE (asset-driven) ──
        seen = {"n": 0, "assets": None}
        orig_emit = FS.emit_position_signals

        def _spy_emit(db, assets, **kw):
            seen["n"] += 1
            seen["assets"] = list(assets)
            return {"signals": 0}
        FS.emit_position_signals = _spy_emit
        # position_watch early-returns {"emitted": 0} when the union of Watchlist.products
        # is empty, so without a watchlist row the spy is never called and this asserts
        # nothing. The test used to depend on whatever watchlists happened to exist in the
        # environment; seed our own so the assertion is about the code, not the data.
        _uid = db.execute(text("SELECT id FROM users LIMIT 1")).scalar()
        _seeded_wl = False
        if _uid is not None:
            db.execute(
                text(# NB: the product must not contain _PREFIX -- the assertion below checks the
            # assets did NOT come from the seeded ZZSIGC* therapy areas.
            "INSERT INTO watchlists (id, user_id, name, products) "
                     "VALUES (gen_random_uuid(), :u, :n, ARRAY['ZZWLPRODUCT'])"),
                {"u": _uid, "n": f"{_PREFIX}-wl"},
            )
            db.commit()
            _seeded_wl = True
        try:
            IT.position_watch(lead_days=120)
            check("position_watch: emit_position_signals called exactly once (one global pass)",
                  seen["n"] == 1, str(seen["n"]))
            check("position_watch: assets are watchlist-derived (a list), not the 20 indications",
                  isinstance(seen["assets"], list) and _PREFIX not in str(seen["assets"]),
                  str(seen["assets"])[:80])
        finally:
            FS.emit_position_signals = orig_emit
            if _seeded_wl:
                db.execute(text("DELETE FROM watchlists WHERE name = :n"), {"n": f"{_PREFIX}-wl"})
                db.commit()
    finally:
        db.execute(text("DELETE FROM therapy_areas WHERE key LIKE :p"), {"p": f"{_PREFIX}%"})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — run_detectors is one global pass (4 detectors ×1, C3); position_watch is "
          "asset-driven, one emit pass (C10) — both invariant to indication count (P4-C3/C10)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

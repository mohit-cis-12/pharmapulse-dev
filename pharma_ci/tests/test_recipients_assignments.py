"""P3-C1 acceptance — alert recipients additively sourced from user_indication_assignment.

review._recipients_for_alert keeps reading the email-keyed feed_recipients rows; when
RECIPIENTS_FROM_ASSIGNMENTS is on it UNIONs in the user_indication_assignment recipients
(role='recipient', channel to|bcc, joined to users). Proves:
* **zero-diff / no-op** — with the assignment table empty, flag on == flag off (so flipping is safe);
* **additive union** — a registered-user assignment is added to (to/bcc) WITHOUT dropping a legacy
  external-email feed_recipient; channel maps to|bcc; per-article alerts are indication-scoped.

Toggles the in-process flag; seeds + cleans a throwaway user / feed / recipient / assignment / alert.
    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_recipients_assignments.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app.api.review import _recipients_for_alert
from app.config import settings
from app.database import SessionLocal
from app.models.alert import Alert, AlertType
from app.models.article import Article
from app.models.feed_config import FeedRecipient
from app.models.therapy_area import TherapyArea
from app.models.user import User
from app.models.user_indication_assignment import UserIndicationAssignment

FAILURES: list[str] = []
_FEED = "ZZRCP"
_EXTERNAL = "external-stakeholder@example.com"
_USER = "zz-rcp-user@example.com"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    original = settings.recipients_from_assignments
    db = SessionLocal()
    art_id = None
    try:
        # ── 1: live no-op (assignment table empty today) on a real digest alert ──
        sample = db.execute(
            text("SELECT id FROM alerts ORDER BY created_at DESC LIMIT 1")
        ).first()
        if sample:
            alert = db.get(Alert, sample[0])
            settings.recipients_from_assignments = False
            off = _recipients_for_alert(db, alert)
            settings.recipients_from_assignments = True
            on = _recipients_for_alert(db, alert)
            check("live: flag on == off while assignment table is empty (no-op / zero-diff)",
                  on == off, f"on={on} off={off}")

        # ── 2: synthetic additive union ──
        db.add(TherapyArea(key=_FEED, label="ZZ rcp feed", position=995, enabled=False))
        user = User(email=_USER, name="ZZ Rcp")
        db.add(user)
        db.flush()
        # a legacy EXTERNAL (non-user) recipient on the feed — must never be dropped
        db.add(FeedRecipient(feed_key=_FEED, email=_EXTERNAL, hidden=False))
        # an assignment recipient (registered user) on the same indication, channel=bcc
        db.add(UserIndicationAssignment(user_id=user.id, indication=_FEED,
                                        role="recipient", channel="bcc"))
        # an access-only assignment (channel NULL) must be ignored as a recipient
        db.add(UserIndicationAssignment(user_id=user.id, indication=_FEED,
                                        role="analyst", channel=None))
        # a per-article alert pointing at this feed
        art = Article(title="zz", url="https://example.com/zz-rcp", feed_key=_FEED)
        db.add(art)
        db.flush()
        art_id = art.id
        alert = Alert(article_id=art.id, alert_type=AlertType.real_time, subject="zz")
        db.add(alert)
        db.flush()

        settings.recipients_from_assignments = False
        leg_to, leg_bcc = _recipients_for_alert(db, alert)
        check("synthetic: legacy keeps only the external feed_recipient in 'to'",
              leg_to == [_EXTERNAL] and leg_bcc == [], f"to={leg_to} bcc={leg_bcc}")

        settings.recipients_from_assignments = True
        to, bcc = _recipients_for_alert(db, alert)
        check("synthetic: union keeps external 'to' AND adds the user as bcc (channel-mapped)",
              to == [_EXTERNAL] and bcc == [_USER], f"to={to} bcc={bcc}")

        # digest spans every indication — same union applies
        digest = Alert(alert_type=AlertType.digest, subject="zz-digest")
        db.add(digest)
        db.flush()
        settings.recipients_from_assignments = True
        d_to, d_bcc = _recipients_for_alert(db, digest)
        check("synthetic: digest union includes the assignment user as bcc",
              _USER in d_bcc and _EXTERNAL in d_to, f"to={d_to} bcc={d_bcc}")
    finally:
        settings.recipients_from_assignments = original
        db.rollback()
        db.execute(text("DELETE FROM alerts WHERE article_id = :a"), {"a": art_id})
        db.execute(text("DELETE FROM alerts WHERE subject = 'zz-digest'"))
        db.execute(text("DELETE FROM articles WHERE feed_key = :f"), {"f": _FEED})
        db.execute(text("DELETE FROM user_indication_assignment WHERE indication = :f"), {"f": _FEED})
        db.execute(text("DELETE FROM feed_recipients WHERE feed_key = :f"), {"f": _FEED})
        db.execute(text("DELETE FROM users WHERE email = :e"), {"e": _USER})
        db.execute(text("DELETE FROM therapy_areas WHERE key = :f"), {"f": _FEED})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — recipients additively unioned from user_indication_assignment "
          "(no-op while empty; external feed_recipients never dropped; channel→to/bcc; "
          "indication-scoped) (P3-C1)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

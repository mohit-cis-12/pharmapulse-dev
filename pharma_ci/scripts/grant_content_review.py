"""One-time backfill: grant ``content.review`` to the analysts who already work the queue.

Idempotent — safe to re-run on every ``docker compose up`` (it runs in the init chain,
which completes BEFORE the app starts, so the key exists the first time the new code
serves a request).

WHY THIS EXISTS
---------------
``POST /review/{alert_id}/action`` used to require nothing but a valid login. Approving
runs the delivery path, so any member could edit an alert's subject/body and send it to
the feed's recipient list — the only member-reachable action whose effect leaves the firm.
It is now gated by the new ``content.review`` permission.

Because the key is new, nobody holds it, and on deploy day the review queue would be dead
for everyone until an admin ticked five boxes. This grants it to the accounts that were
already trusted with the alert pipeline, so the lockdown does not become an outage.

WHO GETS IT
-----------
Active members holding ``config.recipients`` or ``config.alert_criteria`` — i.e. people who
already control who receives alerts and what triggers them. Anyone able to do that could
already shape outbound alerts; adding the ability to approve one is not an escalation.

Admins are skipped: ``User.has_permission`` returns True for them unconditionally, so a
stored key would be dead weight (and ``api/admin.py`` wipes admin permission lists anyway).

Nobody else is touched. A member without those keys stays without ``content.review`` —
that is the intended new boundary, and an admin can grant it in the Team tab.

Run with:  python scripts/grant_content_review.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402
from app.permissions import sanitize  # noqa: E402

GRANT = "content.review"
# Holding either of these already means shaping what goes out to recipients.
QUALIFYING = ("config.recipients", "config.alert_criteria")


def apply() -> None:
    db = SessionLocal()
    granted, already, skipped = [], [], []
    try:
        for user in db.query(User).filter(User.role == UserRole.member).all():
            perms = list(user.permissions or [])
            if not user.is_active:
                skipped.append(user.email)
                continue
            if GRANT in perms:
                already.append(user.email)
                continue
            if not any(q in perms for q in QUALIFYING):
                skipped.append(user.email)
                continue
            # sanitize() drops unknown keys and restores catalogue order, so the stored
            # list stays canonical rather than gaining an entry on the end.
            user.permissions = sanitize(perms + [GRANT])
            granted.append(user.email)
        if granted:
            db.commit()
    finally:
        db.close()

    print(
        f"grant_content_review: granted to {len(granted)} "
        f"(already had it: {len(already)}, not qualifying/inactive: {len(skipped)})"
    )
    for email in granted:
        print(f"  + {email}")


if __name__ == "__main__":
    apply()

"""A crawl failure is charged to whoever actually caused it.

`crawl_source` caught every exception and treated them alike: it incremented
`sources.consecutive_failures` and, at 5, set `SourceStatus.failed`. A crash in OUR code was
therefore indistinguishable from a publisher's site being down, and the cost compounded — the
source left the active rotation, `_recovery_backoff_hours` pushed it to a weekly probe, and
`source_repair` burned LLM calls trying to fix something that was never broken.

Measured on production 2026-08-17, that is how a working newsroom was retired:

    AbbVie News Center (allergan)   status=failed    consecutive_failures=14   feed SCZ
    Investors | Amgen Inc.          status=degraded  consecutive_failures=4    BC_HRP ES_SCLC

from `Type 'NoneType' cannot be serialized.` — raised by lxml on the listing path.

The fixtures below pin BOTH directions, because only one of them is the safe one to get wrong:

* an internal fault must not touch the publisher's health — but must still be recorded, loudly;
* a remote failure must count EXACTLY as it always has, including still reaching `failed` at 5.
  If that regressed, genuinely dead sites would look healthy forever, which is far worse than the
  bug being fixed.

Static + unit: no database, no network, no Celery. That is the only reason a task's error path
can be guarded at all.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_crawl_error_attribution.py
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

from sqlalchemy.exc import DataError, SQLAlchemyError

from workers.crawl_tasks import _INTERNAL_EXC, _recovery_backoff_hours

_ROOT = Path(__file__).resolve().parent.parent
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    print("-- the internal set covers what actually bit us --")
    check("lxml's TypeError is internal", isinstance(TypeError("x"), _INTERNAL_EXC),
          "\"Type 'NoneType' cannot be serialized.\" — 29 runs in 30 days on production")
    check("a DB DataError is internal", issubclass(DataError, _INTERNAL_EXC),
          "StringDataRightTruncation from a url past raw_documents.url's 2048 chars")
    check("SQLAlchemyError generally is internal", issubclass(SQLAlchemyError, _INTERNAL_EXC))
    for exc in (AttributeError, KeyError, IndexError, NameError):
        check(f"{exc.__name__} is internal", issubclass(exc, _INTERNAL_EXC))

    print("\n-- a REMOTE failure is still the publisher's, and still counts --")
    check("the listing spider's RuntimeError is NOT internal",
          not isinstance(RuntimeError("listing fetch failed (status=404)"), _INTERNAL_EXC),
          "this is the one exception the spider raises on purpose about the remote site")
    check("a socket/DNS error is NOT internal", not isinstance(OSError("name resolution"),
          _INTERNAL_EXC), "'[Errno -3] Temporary failure in name resolution' seen on production")
    check("a timeout is NOT internal", not isinstance(TimeoutError("read timed out"),
          _INTERNAL_EXC))
    check("the set is CLOSED, so anything unrecognised keeps today's behaviour",
          not isinstance(ValueError("?"), _INTERNAL_EXC),
          "this change may only ever REDUCE false failure marks, never hide a dead site")

    print("\n-- the handler branches on that, and only that --")
    src = (_ROOT / "workers/crawl_tasks.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.FunctionDef) and n.name == "crawl_source")
    handler = next(h for h in ast.walk(fn) if isinstance(h, ast.ExceptHandler))
    body = ast.get_source_segment(src, handler)
    check("it tests membership of the internal set", "_INTERNAL_EXC" in body)
    check("the internal branch records an INTERNAL-prefixed error", 'f"INTERNAL' in body,
          "the prefix is what makes the fault findable, and what the healer keys on")
    check("the internal branch is still logged with a traceback",
          body.count("logger.exception") >= 2, "silencing our own bug would be worse")
    # The health writes must appear exactly once each — in the remote branch only.
    for field in ("consecutive_failures += 1", "failure_count += 1"):
        check(f"'{field}' happens once, in the remote branch only",
              body.count(field) == 1, f"{body.count(field)} occurrence(s)")
    check("SourceStatus.failed is still reachable at the threshold",
          "SourceStatus.failed" in body and ">= 5" in body,
          "a genuinely dead site must still be marked dead")
    check("retry behaviour is unchanged for both branches",
          body.count("self.retry") == 1, "no scheduling change was intended")

    print("\n-- why this mattered: the compounding cost --")
    check("14 consecutive failures backs a source off to a WEEKLY probe",
          _recovery_backoff_hours(14) == 168, f"{_recovery_backoff_hours(14)}h")
    check("a healthy source is probed on the normal cadence",
          _recovery_backoff_hours(0) == 6, f"{_recovery_backoff_hours(0)}h")

    print("\n-- an over-long link is skipped, not truncated, and not fatal --")
    ls = (_ROOT / "crawler/spiders/listing_spider.py").read_text(encoding="utf-8")
    check("the listing spider caps url length", "_MAX_URL_CHARS" in ls)
    check("the cap matches the column width", "_MAX_URL_CHARS = 2048" in ls,
          "raw_documents.url is VARCHAR(2048)")
    check("an over-long link is SKIPPED, never truncated",
          "urls_too_long" in ls and "link[:2048]" not in ls and "link[:_MAX_URL_CHARS]" not in ls,
          "a cut url is a DIFFERENT url: it 404s forever and steals the real link's url_hash")
    check("the skip is counted so it is never silent", "urls_too_long" in ls)

    print("\n-- the healer refuses to resurrect a genuinely dead site --")
    from scripts.heal_internal_failures import _is_internal
    check("an lxml error is recognised as ours",
          _is_internal("Type 'NoneType' cannot be serialized."))
    check("a truncation error is recognised as ours",
          _is_internal("(psycopg2.errors.StringDataRightTruncation) value too long"))
    check("the new INTERNAL prefix is recognised", _is_internal("INTERNAL TypeError: boom"))
    check("a 404 from the publisher is NOT ours",
          not _is_internal("listing fetch failed (status=404, tier=browser, blocked=False)"))
    check("a DNS failure is NOT ours",
          not _is_internal("[Errno -3] Temporary failure in name resolution"))
    check("no error text at all is NOT ours", not _is_internal(None))

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'blame lands where it belongs'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

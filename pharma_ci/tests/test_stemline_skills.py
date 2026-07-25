"""The Stemline (breast-cancer) skill family: seven skills load, scope, repair and render.

The four ORIGINAL skills each ship their OWN builder — four forks, four spec shapes, no two alike:

  stemline-news-flash            build_newsflash.py    {"blocks":[typed blocks]}
  stemline-earnings-call-summary build_newsflash.py    {"framed":true,"blocks":[...]}  (fork: `priority`
                                                       DELETED, `table`/`spacer` ADDED, own masthead)
  stemline-regulatory-approvals  build_boxed_alert.py  {"category","program","headline","cis":[],
                                                       "detailed":[]} — no "blocks", no "type" key;
                                                       `category` MANDATORY (it raises without one)
  stemline-clinical-data-readouts build_boxed_alert.py same shape, DIFFERENT fork: `category` optional
                                                       (its gold format has NO teal banner), data
                                                       TABLES supported, no Background auto-sort

The three LATER arrivals add NO engine — they are siblings of the two shapes above, so onboarding
them was frontmatter-only:

  stemline-conference-congress   `boxed`   (+ category "Conference & Congress")
  stemline-partnerships-deals    `boxed`   (+ category "Partnerships & Deals")
  stemline-social-media-alert    `blocks`  (a channel, not a category — no banner, manual-only)

Each of those three ALSO shipped a builder, but an older fork of its sibling's — and the social-media
one predates the bordered-box layout entirely, emitting no <w:tbl>, which the house gate rejects (it
in fact crashes outright on a current spec). They therefore run the newer sibling builder; these tests
pin that, so a future re-copy of the stale script fails loudly here rather than silently shipping a
malformed alert to a client.

Most of these builders exit 0 on a document with no content in it — hand the boxed builder a News-Flash
spec and it renders a banner, two bars and nothing else. So this proves, per skill: the SKILL.md
parses onto the right engine, the corpus resolves, a malformed LLM spec is repaired rather than
shipped, the REAL builder renders, and the bytes are a branded alert with actual content in it —
plus the scoping rule that keeps the MASH alerts off a breast-cancer article entirely.

    docker compose run --rm --no-deps api python tests/test_stemline_skills.py
"""
from __future__ import annotations

import io
import sys
import zipfile
from xml.sax.saxutils import escape

from app import skills_runtime as SR

FAILURES: list[str] = []
FAMILY = ("stemline-news-flash", "stemline-regulatory-approvals", "stemline-earnings-call-summary",
          "stemline-clinical-data-readouts",
          # Onboarded later, and REUSING the engines above rather than adding new ones:
          # conference/partnerships are the `boxed` shape, social-media the `blocks` shape.
          # Their own shipped builders were older forks (the social one predated the bordered
          # -box layout entirely and renders no <w:tbl>, so it fails the house gate) — each
          # therefore runs the newer sibling builder, which is what these tests pin.
          "stemline-conference-congress", "stemline-partnerships-deals",
          "stemline-social-media-alert")


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def docx_facts(data: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        body = z.read("word/document.xml").decode("utf-8", "replace")
    return {
        "banner": [n for n in names if n.startswith("word/media/")],
        "tables": body.count("<w:tbl>"),
        "chars": sum(len(t) for t in __import__("re").findall(r"<w:t[^>]*>([^<]*)</w:t>", body)),
        "red": 'w:val="C00000"' in body,
        "blue": 'w:val="0070C0"' in body,
        "teal": "1F6F6F" in body or "008080" in body or "теal" in body,
        "highlight": "w:highlight" in body,
        "links": body.count("w:hyperlink"),
        "body": body,
    }


# ── Deliberately messy specs: what an LLM returns on a bad day ────────────────
_MESSY_BLOCKS = {  # news flash: no header, no backtop, unbookmarked bar, junk type, empty bullet
    "blocks": [
        {"type": "bar", "text": "Index"},
        {"type": "program", "text": "Stemline's Program: ORSERDU (Elacestrant) (SERD)"},
        {"type": "headline", "red": "Gedatolisib / Celcuity:", "rest": "VIKTORIA-1 meets its primary endpoint", "click": True},
        {"type": "label", "text": "CIS Commentary:"},
        {"type": "cbullet", "text": "- **Clinical efficacy:** a `meaningful` PFS benefit"},
        {"type": "cbullet", "text": ""},
        {"type": "nonsense", "text": "not a block type"},
        {"type": "priority", "level": "high"},
        {"type": "drugline", "text": "Gedatolisib / Celcuity: HR+, HER2-, PIK3CA a/mBC"},
        {"type": "datehead", "date": "1 May 2026", "rest": "Topline results reported"},
        {"type": "dbullet", "lvl": 9, "text": "Celcuity reported ==**positive topline results**== from "
                                              "[[VIKTORIA-1|https://clinicaltrials.gov/study/NCT05501886]] "
                                              "in the PIK3CA-mutant cohort, with a statistically significant PFS benefit."},
        {"type": "source", "text": "[[Celcuity press release|https://example.org/pr]] (1 May 2026)"},
    ],
}

_MESSY_EARNINGS = {  # framed: ragged table with no colw, a priority block the fork DELETED
    "blocks": [
        {"type": "bar", "text": "Index"},
        {"type": "program", "text": "Stemline's Program: ORSERDU (Elacestrant) (SERD)"},
        {"type": "headline", "rest": "AstraZeneca reports Q3 2026 results: Camizestrant launch accelerates", "click": True},
        {"type": "label", "text": "CIS Commentary:"},
        {"type": "cbullet", "text": "**Launch trajectory:** camizestrant uptake is running ahead of consensus."},
        {"type": "priority", "level": "H"},           # deleted in this fork → must be dropped
        {"type": "spacer"},
        {"type": "drugline", "text": "Camizestrant / AstraZeneca: HR+, HER2- mBC"},
        {"type": "dbullet", "text": "Oncology revenue grew ==**14% at CER**== in the quarter, with the "
                                    "breast-cancer franchise the largest contributor."},
        {"type": "table", "rows": [["Asset", "Q3 2026", "Q3 2025", "% change"],
                                   ["Camizestrant", "$210 m", "$0 m"],       # ragged → must be padded
                                   ["Enhertu", "$1,180 m", "$920 m", "+28%"]],
         "header_fill": "#224870", "green_pct": True},
        {"type": "source", "label": "Sources: ", "text": "[[AZ Q3 release|https://example.org/az]]"},
    ],
}

_MESSY_BOXED = {  # boxed: string headline, bogus colour, empty block, a stray "type" key
    "program": "ORSERDU (Elacestrant) (SERD) - [[Approved|https://example.org/label]] ER+/HER2- ESR1m mBC",
    "headline": {"red": "VEPPANU (vepdegestrant; PROTAC ER degrader) / Arvinas-Pfizer:",
                 "rest": "FDA approves for ESR1-mutated ER+/HER2- advanced breast cancer", "click": True},
    "cis": [
        {"type": "cbullet", "color": "#0070C0", "italic": True,
         "text": "**Modality validation:** the first PROTAC degrader approved in oncology, validating "
                 "targeted protein degradation as a platform."},
        {"color": "not-a-colour", "text": "**Direct competitor:** an oral ER degrader landing squarely "
                                          "in ORSERDU's ESR1-mutated lane — a direct read-through."},
        {"text": ""},
    ],
    "detailed": [
        {"marker": False, "color": "C00000", "bold": True,
         "text": "VEPPANU (vepdegestrant) / Arvinas-Pfizer: ER+, HER2-, ESR1-mutated mBC"},
        {"marker": False, "label": "1 May 2026:", "text": "FDA approved VEPPANU following prior endocrine therapy."},
        {"text": "The approval was based on ==**VERITAC-2**==, which met its primary PFS endpoint in the "
                 "ESR1-mutated population.", "lvl": 0},
        {"marker": False, "bold": True, "text": "Background:"},
        {"label": "12 Mar 2025:", "text": "VERITAC-2 topline reported [[source|https://example.org/v2]]"},
        {"label": "5 Jan 2024:", "text": "Fast Track granted [[source|https://example.org/ft]]"},
        {"marker": False, "text": "Source: [[Arvinas press release|https://example.org/pr]] (1 May 2026)"},
    ],
}

_MESSY_READOUT = {  # boxed_readout: NO category (gold has no teal banner), plus a data table
    "category": "Clinical Data & Trial Readouts",   # model volunteered one → must be DROPPED
    "program": "ORSERDU (Elacestrant) (SERD) - [[Approved|https://example.org/label]] ER+/HER2- ESR1m mBC",
    "headline": {"red": "Camizestrant (oral SERD) / AstraZeneca:",
                 "rest": "SERENA-6 meets its primary PFS endpoint on ctDNA-guided switching", "click": True},
    "cis": [
        {"color": "0070C0", "italic": True,
         "text": "**Practice-changing design:** ctDNA-guided switching at molecular progression could "
                 "reset the 1L endocrine paradigm before radiographic progression."},
        {"color": "0070C0", "italic": True,
         "text": "**Direct read-through:** camizestrant is an oral SERD landing in ORSERDU's ESR1-mutated "
                 "lane — a direct competitive threat."},
    ],
    "detailed": [
        {"marker": False, "color": "C00000", "bold": True,
         "text": "Camizestrant (AZD9833; oral SERD) / AstraZeneca: HR+, HER2- mBC"},
        {"marker": False, "label": "1 Jun 2026:", "text": "SERENA-6 topline reported"},
        {"text": "SERENA-6 met its primary endpoint, with a ==**statistically significant and clinically "
                 "meaningful PFS benefit**== for switching to camizestrant on ctDNA-detected ESR1 mutation.",
         "lvl": 0},
        {"rows": [["Endpoint", "Camizestrant + CDK4/6i", "AI + CDK4/6i", "HR (95% CI)"],
                  ["Median PFS", "16.0 mo", "9.2 mo"],                       # ragged → padded
                  ["ORR", "56%", "41%", "-"]]},
        {"marker": False, "bold": True, "text": "Background:"},
        {"label": "12 Mar 2025:", "text": "SERENA-6 fully enrolled [[source|https://example.org/s6]]"},
        {"marker": False, "text": "Source: [[AstraZeneca press release|https://example.org/pr]] (1 Jun 2026)"},
    ],
}

_SPECS = {
    "stemline-news-flash": _MESSY_BLOCKS,
    "stemline-earnings-call-summary": _MESSY_EARNINGS,
    "stemline-regulatory-approvals": _MESSY_BOXED,
    "stemline-clinical-data-readouts": _MESSY_READOUT,
    # The three later arrivals share their sibling's ENGINE, so they share its messy
    # spec too — which is the point: the same repair path has to carry them. Each
    # skill's own `alert_category` is injected by normalize_boxed_spec from the
    # SKILL.md, so the boxed fixture is not regulatory-specific.
    "stemline-conference-congress": _MESSY_BOXED,
    "stemline-partnerships-deals": _MESSY_BOXED,
    "stemline-social-media-alert": _MESSY_BLOCKS,
}


def main() -> int:
    print(f"\nStemline skill family (SKILLS_DIR={SR._SKILLS_DIR})\n")
    skills = SR.load_skills(force=True)

    # ── 1. all three load, on the right engine ───────────────────────────────
    print("LOADING")
    for sid in FAMILY:
        sk = skills.get(sid)
        check(f"{sid}: loads", sk is not None, ", ".join(sorted(skills)))
    if any(skills.get(s) is None for s in FAMILY):
        return 1
    check("news-flash → blocks engine", skills["stemline-news-flash"].spec_format == "blocks")
    check("earnings → blocks_framed engine",
          skills["stemline-earnings-call-summary"].spec_format == "blocks_framed")
    check("regulatory → boxed engine",
          skills["stemline-regulatory-approvals"].spec_format == "boxed")
    check("clinical readouts → boxed_readout engine",
          skills["stemline-clinical-data-readouts"].spec_format == "boxed_readout")
    check("clinical readouts declares NO category (its gold format has no teal banner)",
          skills["stemline-clinical-data-readouts"].alert_category == "",
          repr(skills["stemline-clinical-data-readouts"].alert_category))
    check("regulatory declares its mandatory teal category (the builder RAISES without it)",
          skills["stemline-regulatory-approvals"].alert_category == "Regulatory Approvals & Designations",
          skills["stemline-regulatory-approvals"].alert_category)
    # The three later arrivals add NO engine — they are siblings of the two above.
    check("conference-congress → boxed engine (reuses regulatory's, no new engine)",
          skills["stemline-conference-congress"].spec_format == "boxed")
    check("partnerships-deals → boxed engine (reuses regulatory's, no new engine)",
          skills["stemline-partnerships-deals"].spec_format == "boxed")
    check("social-media → blocks engine (reuses news-flash's, no new engine)",
          skills["stemline-social-media-alert"].spec_format == "blocks")
    check("conference-congress declares its mandatory teal category",
          skills["stemline-conference-congress"].alert_category == "Conference & Congress",
          skills["stemline-conference-congress"].alert_category)
    check("partnerships-deals declares its mandatory teal category",
          skills["stemline-partnerships-deals"].alert_category == "Partnerships & Deals",
          skills["stemline-partnerships-deals"].alert_category)
    for sid in FAMILY:
        sk = skills[sid]
        check(f"{sid}: builder + corpus on disk",
              sk.build_script.is_file() and (sk.companies_dir / "_index.md").is_file(),
              sk.build_script_rel)
    check("only renderable skills are offered at all",
          all(s.build_script.is_file() for s in skills.values()))

    # ── 2. THE ACCEPTANCE RULE: a BC article sees Stemline only, never MASH ───
    print("\nSCOPING — breast cancer is a Stemline-only lane")
    bc = SR.skills_for(["BC_HRP"])
    bc_ids = sorted(s.id for s in bc)
    check(f"BC offers exactly the {len(FAMILY)} Stemline skills", bc_ids == sorted(FAMILY), ", ".join(bc_ids))
    # The digest skill is deliberately NOT onboarded: its spec is a date-range roundup
    # (sections[].rows[]) across MANY articles, so on a single article it would render a
    # one-row table. It needs its own multi-article entry point, not this dropdown.
    check("BC does NOT offer the multi-article digest skill",
          "stemline-medium-priority-updates" not in bc_ids)
    check("BC offers NO MASH skill", not any(s.id.startswith("mash-") for s in bc),
          ", ".join(s.id for s in bc if s.id.startswith("mash-")) or "none")
    mash = sorted(s.id for s in SR.skills_for(["MASH"]))
    check("MASH still offers its six generic skills", len(mash) == 6 and all(m.startswith("mash-") for m in mash),
          ", ".join(mash))
    check("MASH offers NO Stemline skill", not any(m.startswith("stemline-") for m in mash))
    pbc = sorted(s.id for s in SR.skills_for(["PBC"]))
    check("a new indication still gets the generic category skills (P5-A unchanged)",
          len(pbc) == 6 and all(p.startswith("mash-") for p in pbc), ", ".join(pbc))
    check("serves() agrees with skills_for()",
          SR.serves(skills["stemline-news-flash"], ["BC_HRP"])
          and not SR.serves(skills["mash-earnings-alert"], ["BC_HRP"]))

    # ── 3. auto-routing on BC can only ever land on a Stemline skill ──────────
    print("\nAUTO-ROUTING — a BC article can never auto-fire a MASH alert")
    cases = [
        ("stemline-regulatory-approvals", "regulatory_approval",
         "FDA approves vepdegestrant for ESR1-mutated advanced breast cancer; PDUFA date met"),
        ("stemline-earnings-call-summary", None,
         "AstraZeneca reports Q3 2026 earnings: net sales up, raises full-year revenue guidance on its earnings call"),
    ]
    for expected, et, headline in cases:
        hit = SR.route_skill(headline, event_type=et, indications=["BC_HRP"])
        check(f"BC {expected.split('-', 1)[1]} item → {expected}",
              hit is not None and hit.id == expected, hit.id if hit else "None")
    for _, et, headline in cases:
        hit = SR.route_skill(headline, event_type=et, indications=["BC_HRP"])
        check("  …and never a MASH skill", hit is None or not hit.id.startswith("mash-"),
              hit.id if hit else "None")
    readout = SR.route_skill(
        "Celcuity reports positive topline phase 3 results, met the primary endpoint in HR+, HER2- breast cancer",
        event_type="clinical_readout", indications=["BC_HRP"])
    check("BC clinical readout → stemline-clinical-data-readouts",
          readout is not None and readout.id == "stemline-clinical-data-readouts",
          readout.id if readout else "None")
    check("  …and never a MASH skill", readout is None or not readout.id.startswith("mash-"),
          readout.id if readout else "None")
    check("News Flash stays manual-only (the catch-all never auto-fires)",
          all((SR.route_skill(h, event_type=e, indications=["BC_HRP"]) or SR.get_skill("mash-earnings-alert")).id
              != "stemline-news-flash" for _, e, h in cases))
    # MASH routing is untouched
    m = SR.route_skill("Madrigal reports Q3 earnings: net revenue up, raises full-year guidance",
                       indications=["MASH"])
    check("MASH earnings still routes to mash-earnings-alert",
          m is not None and m.id == "mash-earnings-alert", m.id if m else "None")

    # ── 4. spec repair + REAL render, per engine ─────────────────────────────
    for sid in FAMILY:
        sk = skills[sid]
        print(f"\n{sid.upper()} — repair + render ({sk.spec_format})")
        engine = SR._ENGINES[sk.spec_format]
        spec = engine["normalize"](_SPECS[sid], sk)
        check("normalizes a messy LLM spec", spec is not None)
        if spec is None:
            continue

        # engine-specific repair guarantees
        if sk.spec_format in ("blocks", "blocks_framed"):
            types = [b["type"] for b in spec["blocks"]]
            check("re-issues the banner header + back-to-top",
                  types[0] == "header" and types[-1] == "backtop", f"{types[0]}..{types[-1]}")
            bars = {b.get("bookmark") for b in spec["blocks"] if b["type"] == "bar"}
            check("bookmarks both house bars", {"top", "detailed"} <= bars, str(sorted(x for x in bars if x)))
            check("drops the unknown block type", "nonsense" not in types)
            check("drops the empty bullet", types.count("cbullet") == 1, str(types.count("cbullet")))
        if sk.spec_format == "blocks":
            check("keeps the priority block (this builder HAS it)", "priority" in types)
        if sk.spec_format == "blocks_framed":
            check("sets framed:true (else it silently renders the flat News Flash layout)",
                  spec.get("framed") is True)
            check("DROPS the priority block (deleted from this fork — it would render nothing)",
                  "priority" not in types)
            tbl = next(b for b in spec["blocks"] if b["type"] == "table")
            check("synthesises the column widths the builder KeyErrors without",
                  len(tbl["colw"]) == 4 and all(isinstance(w, int) for w in tbl["colw"]), str(tbl["colw"]))
            check("pads the ragged table row", all(len(r) == 4 for r in tbl["rows"]),
                  str([len(r) for r in tbl["rows"]]))
            check("normalises header_fill (strips the '#')", tbl.get("header_fill") == "224870")
        if sk.spec_format == "boxed_readout":
            check("DROPS the category (this fork's gold format has NO teal banner)",
                  "category" not in spec, repr(spec.get("category")))
            check("uses the readout CIS label", spec.get("cis_label") == "CIS Commentary:",
                  str(spec.get("cis_label")))
            tbl = next((b for b in spec["detailed"] if b.get("rows")), None)
            check("keeps the data table (this fork renders one; the regulatory one cannot)",
                  tbl is not None)
            if tbl:
                check("pads the ragged table row", all(len(r) == 4 for r in tbl["rows"]),
                      str([len(r) for r in tbl["rows"]]))
                check("synthesises the column widths", len(tbl["colw"]) == 4, str(tbl["colw"]))
            check("REFUSES a blocks-shaped spec", SR.normalize_boxed_spec(
                _MESSY_BLOCKS, require_category=False, tables=True) is None)
        if sk.spec_format == "boxed":
            check("a table block is DROPPED (this fork has no table path — it would render empty)",
                  not any(b.get("rows") for b in spec["detailed"]))
            # Each boxed skill injects ITS OWN declared category, not a shared constant —
            # that is what makes one engine serve three different teal banners.
            check("injects the MANDATORY teal category from frontmatter",
                  spec.get("category") == sk.alert_category,
                  f"{spec.get('category')!r} vs frontmatter {sk.alert_category!r}")
            check("keeps cis + detailed (the only two content lists)",
                  len(spec["cis"]) == 2 and len(spec["detailed"]) == 7,
                  f"cis={len(spec['cis'])} detailed={len(spec['detailed'])}")
            check("drops the empty cis block", all(b.get("text") or b.get("label") for b in spec["cis"]))
            check("drops the bogus colour", all(SR._HEX_RE.match(b["color"])
                                                for b in spec["cis"] + spec["detailed"] if "color" in b))
            check("keeps the load-bearing 'Background:' header (the builder sorts on it)",
                  any(b.get("text") == "Background:" for b in spec["detailed"]))
            # the killer: a News-Flash-shaped spec must be REFUSED, not rendered empty
            check("REFUSES a blocks-shaped spec (it would render a content-empty alert, exit 0)",
                  SR.normalize_boxed_spec(_MESSY_BLOCKS, category="X") is None)

        data, _pdf = SR._render_docx(sk, spec)
        check("the REAL builder renders a .docx", bool(data) and data[:2] == b"PK",
              f"{len(data) if data else 0} bytes")
        if not data:
            continue
        f = docx_facts(data)
        check("embeds the branded banner", bool(f["banner"]), str(f["banner"]))
        check("renders the bordered house container (not flat prose)", f["tables"] >= 1, f"{f['tables']} tables")
        check("has real content in it (not an empty frame)", f["chars"] >= 300, f"{f['chars']} chars")
        check("keeps the house blue", f["blue"])
        check("renders the live hyperlinks", f["links"] >= 1, str(f["links"]))
        if sk.spec_format != "blocks_framed":
            check("renders the yellow key-data highlight", f["highlight"])
        if sk.spec_format == "boxed":
            # f["body"] is the raw word/document.xml, so "&" is there as "&amp;" —
            # escape the category the same way rather than truncating it before the
            # ampersand, which would stop the check ever seeing the full banner text.
            check("renders the teal category banner text",
                  escape(sk.alert_category) in f["body"], sk.alert_category)
            check("reverse-chron sorts Background (2026 milestone before the 2024 one)",
                  f["body"].index("12 Mar 2025") < f["body"].index("5 Jan 2024"))
        if sk.spec_format == "blocks_framed":
            check("renders the results table", f["tables"] >= 2, f"{f['tables']} tables")

        # the runtime's own house-format gate must accept this
        check("passes the runtime house-format gate", SR._house_format_problem(data) is None,
              SR._house_format_problem(data) or "")

        # plain-text body (email / review queue)
        text = engine["to_text"](spec)
        check("flattens to plain text with the markup stripped",
              len(text) > 120 and "==" not in text and "[[" not in text and "**" not in text,
              text[:60].replace("\n", " "))
        check("extracts a headline for the alert subject", len(engine["headline"](spec)) > 10,
              engine["headline"](spec)[:60])

    # ── 5. the gate itself rejects a content-empty alert ─────────────────────
    print("\nHOUSE-FORMAT GATE")
    reg = skills["stemline-regulatory-approvals"]
    empty = {"category": "Regulatory Approvals & Designations", "banner": True,
             "program": "", "cis": [], "detailed": []}
    data, _ = SR._render_docx(reg, empty)
    check("an empty-frame render is REJECTED, not stored (the builder itself exits 0 on it)",
          data is None, "rendered anyway" if data else "rejected")

    print(f"\n{'ALL PASS' if not FAILURES else f'{len(FAILURES)} FAILURES: ' + ', '.join(FAILURES)}\n")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

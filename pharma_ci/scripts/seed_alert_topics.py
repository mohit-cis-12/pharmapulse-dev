"""Seed the Key-Intelligence-Topics catalogue used by the Alert-criteria screen.

Idempotent, and idempotent the *careful* way: the non-custom catalogue is UPSERTED in place so a
topic keeps its id across runs. It used to delete-and-reinsert, which — because
``feed_alert_criteria.topic_id`` cascades on delete and this script sits in the compose init chain —
silently wiped every checkbox an analyst had ticked, on every deploy. User-added ("custom") topics
are left untouched apart from a slug that collides with a seeded one.

Run with:  python scripts/seed_alert_topics.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal  # noqa: E402
from app.models.feed_config import AlertTopic  # noqa: E402


def _slugify(label: str) -> str:
    """A stable, readable slug from a topic label (lowercase, non-alnum → hyphen, ≤64)."""
    s = re.sub(r"[^a-z0-9]+", "-", (label or "").lower()).strip("-")
    return (s[:64].rstrip("-")) or "topic"


def _unique(slug: str, taken: set[str]) -> str:
    """``slug`` unless already taken, then ``slug-2`` / ``slug-3`` … Records the winner in ``taken``."""
    out, n = slug, 2
    while out in taken:
        out, n = f"{slug[:60]}-{n}", n + 1
    taken.add(out)
    return out

# section -> ordered [(topic label, what triggers an alert), …]
#
# Sourced verbatim from the client-facing Key Intelligence Topics tracker so the
# platform's catalogue and the workbook an analyst ticks are the same list, in the
# same order, with the same wording. Section names keep their numbering for exactly
# that reason: reconciling a returned workbook against the screen has to be trivial.
#
# The trigger sentence is not decoration. It is the definition of scope the criteria
# matcher is given at decision time — a bare label like "Supply chain updates" is
# far too loose for a model to apply consistently, and it is what the analyst and the
# client agreed the topic MEANS.
TOPICS: dict[str, list[tuple[str, str]]] = {
    "1. Corporate Strategy & Financial Performance": [
        ("Quarterly / annual earnings and product-level revenue",
         "Earnings release or call disclosing revenue, volume, price or demand commentary for a tracked brand."),
        ("Financial guidance change (raise, cut or withdrawal)",
         "Company revises full-year, franchise-level or peak-sales guidance for a tracked asset."),
        ("Analyst consensus or peak-sales forecast revision",
         "Sell-side initiation, rating change or material model revision on a tracked asset or company."),
        ("Investor day, R&D day or strategy day disclosure",
         "New strategic priorities, pipeline reveals or long-range targets presented to investors."),
        ("Corporate restructuring, layoffs or site closure",
         "Reorganisation, workforce reduction, therapy-area exit or facility closure affecting a tracked franchise."),
        ("Merger, acquisition or takeover of a competitor",
         "Company-level M&A, reverse merger, takeover approach or rumoured bid reshaping the landscape."),
        ("Divestiture, spin-off or business unit carve-out",
         "Sale or separation of a product, franchise or business unit relevant to the scoped market."),
        ("Capital raise, credit event or financial distress",
         "Equity/debt raise, royalty monetisation, rating change, covenant breach, going-concern warning or insolvency."),
        ("Joint venture or new corporate entity formation",
         "Newco, JV or spin-out created around a tracked asset, platform or geography."),
        ("Update on corporate structure",
         "Change to legal entity, reporting segments, franchise groupings or operating model."),
    ],
    "2. Business Development, Licensing & Alliances": [
        ("In-licensing or out-licensing deal",
         "Rights to a competing or adjacent asset licensed in or out, any stage, any geography."),
        ("Co-development or co-commercialisation agreement",
         "Shared development or commercial rights agreement between two or more parties."),
        ("New co-marketing activities",
         "Joint promotional, field-force or brand activity between partners for a tracked product."),
        ("Regional or ex-territory licensing (China, Japan, EM)",
         "Territory-specific rights deal, including out-licensing of China- or Asia-origin assets into Western markets."),
        ("Option exercise, ROFR or disclosed milestone payment",
         "Option taken up, right of first refusal/negotiation triggered, or development/commercial milestone disclosed."),
        ("Deal termination, opt-out or returned rights",
         "Partner terminates a collaboration, opts out of funding, or returns rights to an asset."),
        ("Single-asset or product acquisition",
         "Purchase of an individual product, programme, priority review voucher or marketed brand."),
        ("Asset changes sponsor or ownership chain",
         "A monitored asset transfers between companies via acquisition, divestment or licensing, changing who executes it and at what pace."),
        ("Academic, consortium or venture-stage collaboration",
         "Research alliance with a university, institute, foundation or corporate VC investment signalling strategic interest."),
        ("CRO, CDMO or service-provider agreement",
         "Outsourcing or supply agreement signalling development scale-up or launch preparation."),
        ("Deals and collaborations",
         "Any other partnership, alliance or agreement involving a tracked competitor."),
    ],
    "3. Pipeline & Portfolio Strategy": [
        ("New asset entering the scoped indication",
         "Any company, including non-traditional entrants, disclosing a programme newly targeting the tracked indication."),
        ("Pipeline addition or first public disclosure of a programme",
         "Asset appears for the first time in a pipeline chart, registry, patent filing or corporate deck."),
        ("Pipeline deprioritisation, discontinuation or termination",
         "Asset removed from the pipeline, shelved, partnered out, or development formally halted."),
        ("Prior or failed programme against the same target or class",
         "A competitor discontinues, withdraws or reports deaths on an asset hitting the same target as a monitored asset — including historical precedent for the target."),
        ("New mechanism of action, modality or platform in the class",
         "First-in-class MoA or new modality (ADC, bispecific, cell/gene, siRNA, oral peptide) entering the space."),
        ("Preclinical or discovery-stage disclosure",
         "Preclinical data, poster or publication signalling a future competitor 3+ years out."),
        ("Label expansion or new indication pursued",
         "Competitor pursues an additional indication, earlier line of therapy, or new patient population."),
        ("Lifecycle management: new formulation, dose or route",
         "Subcutaneous conversion, long-acting depot, oral switch, fixed-dose combination or dosing-frequency change."),
        ("Trial with new formulation / device",
         "Clinical study evaluating a new presentation, delivery device or drug-device combination."),
        ("Paediatric or special-population programme",
         "PIP/PSP agreement, paediatric study, or programme in pregnancy, elderly, renal or hepatic impairment."),
        ("Geographic expansion of a competing asset",
         "Competitor takes an asset into a new region, or initiates a bridging or local registration study."),
    ],
    "4. Clinical Development — Trials & Operations": [
        ("Trial update for high-priority trials",
         "Any change to a study on the designated watch list, however minor."),
        ("Phase 3 trial initiation",
         "New Phase 3 study registered, announced or first-site-activated in the scoped indication."),
        ("Phase 3 trial initiation - in any indication",
         "New Phase 3 study for a tracked competitor asset in any indication, in or out of scope."),
        ("Phase 2 trial initiation",
         "New Phase 2 study registered or announced in the scoped indication."),
        ("Phase 2 trial initiation - in any indication",
         "New Phase 2 study for a tracked competitor asset in any indication."),
        ("Phase 1 trial initiation",
         "New Phase 1 or first-in-human study entered into a registry or announced."),
        ("Phase 4 trial initiation",
         "New post-marketing, interventional Phase 4 or commitment study initiated."),
        ("Investigator-initiated or cooperative-group trial initiation",
         "IIT, academic or cooperative-group study evaluating a competing agent."),
        ("Master protocol, platform, basket or umbrella trial activity",
         "New or amended platform study, or a new arm added to an existing platform trial."),
        ("Phase 3 trial major update",
         "Material change to design, endpoints, population, sample size or timing of a Phase 3 study."),
        ("Phase 2 trial major update",
         "Material change to design, endpoints, population, sample size or timing of a Phase 2 study."),
        ("Phase 1 trial major update",
         "Material change to design, dosing, cohorts or timing of a Phase 1 study."),
        ("Trial management and other updates for Phase 3 trials",
         "Operational or administrative registry changes to a Phase 3 study — sponsor, contacts, locations."),
        ("Protocol amendment: endpoint, population or sample-size change",
         "Registry amendment altering the primary endpoint, eligibility criteria, N or statistical analysis plan."),
        ("Dose selection, RP2D determination or dose-comparison outcome",
         "A sponsor selects a go-forward dose, declares an RP2D, or reports one dose level outperforming another."),
        ("Enrolment status change or recruitment milestone",
         "Status moves between not-yet-recruiting, recruiting, active-not-recruiting or completed; FPI/LPI announced."),
        ("Primary completion or readout date change",
         "Estimated primary completion or study completion date is brought forward or pushed back."),
        ("Trial suspension, termination or withdrawal",
         "Study halted, terminated early, or withdrawn before enrolling a patient — with or without stated reason."),
        ("Clinical hold or DSMB / IDMC recommendation",
         "Regulatory clinical or partial hold imposed or lifted; independent monitoring committee recommends change."),
        ("Trial site, country or geography expansion",
         "New sites or countries added, signalling enrolment pressure or commercial-market intent."),
        ("Enrolment competition for the same patient population",
         "A competing trial opens that recruits the same patients as one of our priority studies."),
        ("Head-to-head study update for scoped indication",
         "Any change to a comparative study directly pitting competing agents against each other."),
        ("Phase 4, observational and real-world evidence trial updates",
         "Update to a non-interventional, registry, chart-review or observational study."),
        ("Trial update - biosimilars / generic",
         "Any development-stage update to a biosimilar, generic or follow-on programme."),
        ("Expanded access, compassionate use or patient registry programme",
         "EAP, named-patient, managed-access or disease-registry programme opened or expanded."),
    ],
    "5. Clinical Results & Data Readouts": [
        ("Trial results for high-priority trials",
         "Any efficacy, safety or exploratory result from a study on the designated watch list."),
        ("Phase 3 trial results",
         "Topline or detailed Phase 3 efficacy results disclosed via press release, congress or publication."),
        ("Phase 2 trial results",
         "Topline or detailed Phase 2 efficacy results, including dose-ranging and proof-of-concept."),
        ("Phase 1 trial results",
         "Phase 1 safety, PK/PD, dose-escalation or early signal-of-activity data."),
        ("Safety and tolerability results",
         "New adverse event, discontinuation, immunogenicity or tolerability data from any study."),
        ("Real-world evidence results",
         "Outcomes from claims, EMR, registry or chart-review data sources."),
        ("Negative, failed or missed-endpoint readout",
         "Trial misses its primary endpoint, is stopped for futility, or reports a disappointing result."),
        ("Head-to-head or comparative effectiveness results",
         "Direct comparative data between competing agents, including active-comparator arms."),
        ("Indirect treatment comparison or network meta-analysis",
         "ITC, MAIC or NMA positioning one agent against another without head-to-head data."),
        ("Long-term follow-up, extension or durability data",
         "Extended follow-up, open-label extension, or durability-of-response readout."),
        ("Subgroup, biomarker-defined or post-hoc analysis",
         "New analysis carving out a subpopulation, biomarker segment or responder group."),
        ("Patient-reported outcomes and quality-of-life data",
         "PRO, HRQoL, symptom-burden or patient-preference results."),
        ("Meta-analysis, pooled analysis or systematic review",
         "Pooled or systematic evidence synthesis affecting perception of the class."),
    ],
    "6. Scientific Communications, Congresses & Publications": [
        ("Congress abstract titles released",
         "Abstract titles posted ahead of a priority congress, revealing what data is coming."),
        ("Late-breaking abstract or oral presentation slot",
         "Competitor secures a late-breaker, plenary or oral session — a signal of data significance."),
        ("Data presented at a priority congress",
         "Any poster, oral or plenary presentation at a congress on the tracking list."),
        ("Company-sponsored symposium or satellite session",
         "Industry-sponsored session, satellite symposium or product theatre at a congress."),
        ("Peer-reviewed publication in a key journal",
         "Full publication of trial data, review or editorial in a target journal."),
        ("Preprint, early-online or embargo-lift publication",
         "Preprint server posting or ahead-of-print release before formal journal publication."),
        ("New KOL / analyst opinion reports",
         "Published expert commentary, analyst note or opinion piece on a tracked asset or the class."),
        ("KOL advisory board or expert panel activity",
         "Competitor convenes an advisory board, steering committee or expert panel."),
        ("Share of voice and podium presence at congress",
         "Relative volume of competitor presentations, sessions and speakers versus our own."),
        ("Medical education, CME grant or disease-education programme",
         "Sponsored education, CME grant or disease-state programme shaping the treatment narrative."),
    ],
    "7. Regulatory — Submissions, Reviews & Approvals": [
        ("Regulatory submission or filing (NDA / BLA / MAA / sNDA / sBLA)",
         "New or supplemental marketing application submitted to any major regulatory agency."),
        ("Filing acceptance, validation or refuse-to-file",
         "Agency accepts, validates or refuses to file a submission; review clock starts."),
        ("Priority review, accelerated assessment, PDUFA or CHMP date set",
         "Review pathway granted or target action date disclosed."),
        ("Regulatory approval in the US",
         "FDA approval of a new product, indication, formulation or label expansion."),
        ("Regulatory approval in Europe (EU)",
         "European Commission marketing authorisation, including conditional or exceptional-circumstances approval."),
        ("Regulatory approval in other key markets",
         "Approval by PMDA, NMPA, MHRA, Health Canada, TGA, ANVISA, CDSCO or other tracked authority."),
        ("CHMP opinion or EC decision",
         "Positive or negative CHMP opinion, re-examination request, or subsequent Commission decision."),
        ("Advisory committee outcome",
         "AdComm scheduled, briefing documents published, or committee vote and FDA response."),
        ("Complete Response Letter or rejection",
         "CRL, negative opinion, refusal or non-approvable decision from any agency."),
        ("Regulatory designation (Breakthrough / Fast Track / Orphan)",
         "BTD, Fast Track, Orphan Drug, RMAT, PRIME, Sakigake, QIDP or equivalent designation granted or rescinded."),
        ("Designation granted on a narrower population than the asset's data",
         "A regulator grants a designation or approval scoped to an enriched or histology-defined subgroup rather than the broad indication."),
        ("Priority review voucher award, purchase or redemption",
         "PRV granted, sold, bought or used to accelerate a review."),
        ("Accelerated / conditional approval and confirmatory obligations",
         "Approval granted on surrogate endpoints, with confirmatory trial obligations and deadlines."),
        ("Withdrawal of approval, indication or marketing authorisation",
         "Voluntary or agency-mandated withdrawal of a product or a specific indication."),
        ("Application withdrawal before decision",
         "Sponsor pulls a submission ahead of an agency decision, in any market."),
        ("Data, orphan or paediatric exclusivity determination",
         "Exclusivity period granted, contested, extended or expiring."),
        ("Biosimilar or interchangeability designation",
         "Biosimilarity or interchangeability status granted, denied or challenged."),
        ("Regulatory guidance, workshop or precedent affecting the class",
         "New draft/final guidance, agency workshop or precedent decision changing the approval bar."),
    ],
    "8. Regulatory — Safety, Compliance & Post-Marketing": [
        ("Label change or safety communication",
         "Prescribing information updated, or agency issues a drug safety communication."),
        ("Boxed warning added, modified or removed",
         "Black box warning change on a tracked or competing product."),
        ("Emerging safety signal, PRAC review or EMA referral",
         "New signal under evaluation, PRAC assessment, or Article 20/31 referral procedure opened."),
        ("Dear Healthcare Professional letter or field safety notice",
         "DHCP letter, DHPC or field safety notice issued to prescribers."),
        ("REMS or risk management plan change",
         "REMS/RMP introduced, modified, or requirements eased or removed."),
        ("Product recall, batch withdrawal or quarantine",
         "Class I/II/III recall, lot withdrawal or market quarantine action."),
        ("Post-marketing requirement or commitment update",
         "PMR/PMC added, fulfilled, delayed or breached."),
        ("Inspection outcome (Form 483, Warning Letter, EIR, OAI)",
         "Agency inspection findings, warning letter, import alert or non-compliance statement."),
        ("Promotional compliance action (OPDP, ASA, PMCPA)",
         "Untitled or warning letter on promotion, or industry code ruling against a competitor."),
        ("Pharmacovigilance database signal (FAERS / EudraVigilance)",
         "Disproportionality signal or adverse-event trend emerging in public safety databases."),
    ],
    "9. Market Access, Pricing & HTA": [
        ("Reimbursement or patient access in the US",
         "Any change to US coverage, access conditions or reimbursement status."),
        ("Reimbursement or patient access in Europe (EU)",
         "Any change to EU national coverage, access conditions or reimbursement status."),
        ("Reimbursement or patient access in other markets",
         "Coverage or access change in Japan, China, Canada, Australia, LATAM, MEA or other tracked market."),
        ("Launch price, WAC set, or list price change",
         "Launch price announced, or list price increase/decrease taken on a marketed product."),
        ("Net price, rebate, discount or gross-to-net disclosure",
         "Any disclosure or estimate of net pricing, rebate levels or gross-to-net erosion."),
        ("Formulary win, loss, tier change or exclusion",
         "Addition to or removal from a national, PBM or plan formulary; tier or co-pay change."),
        ("PBM or payer contracting strategy change",
         "New contracting approach, exclusion-list change, or PBM policy shift affecting the class."),
        ("Prior authorisation, step therapy or utilisation management change",
         "Payer imposes, eases or removes PA, step edits or quantity limits."),
        ("HTA outcome — NICE / SMC (UK)",
         "Technology appraisal, guidance, managed access agreement or rejection."),
        ("HTA outcome — G-BA / IQWiG and AMNOG price negotiation",
         "Additional-benefit rating, IQWiG assessment or negotiated reimbursement price."),
        ("HTA outcome — HAS, CADTH-CDA, PBAC and other national bodies",
         "ASMR/SMR rating, recommendation, deferral or rejection by a national HTA body."),
        ("EU HTA Regulation Joint Clinical Assessment outcome",
         "JCA scope, dossier or published assessment under the EU HTA Regulation."),
        ("ICER or independent value assessment",
         "Value assessment, cost-effectiveness threshold or price benchmark published by an independent body."),
        ("IRA Medicare drug price negotiation",
         "Selection for negotiation, maximum fair price set, exclusion, or small-molecule/biologic timing implications."),
        ("Medicare, Medicaid or 340B policy affecting a tracked brand",
         "Part B/D coverage, NCD/LCD, Medicaid rebate or 340B change with brand-level impact."),
        ("Value-based, outcomes-based or managed-entry agreement",
         "Risk-sharing, pay-for-performance, instalment or managed-entry deal signed with a payer."),
        ("Tender, procurement or national purchasing outcome",
         "Tender won or lost, or national/regional procurement decision in a tracked market."),
        ("China NRDL listing or price negotiation outcome",
         "Inclusion in, exclusion from, or price agreed for the National Reimbursement Drug List."),
        ("Japan NHI pricing, listing or price revision",
         "NHI price listing, premium award, repricing or biennial/annual price revision."),
        ("Cost-effectiveness, budget-impact or HEOR publication",
         "Economic model, budget-impact analysis or HEOR study shaping the value narrative."),
        ("Co-pay support, patient assistance or free-goods programme change",
         "Launch or change to co-pay cards, bridge programmes, PAP or free-goods policy."),
    ],
    "10. Commercial Strategy & Brand Execution": [
        ("Sales performance update",
         "Reported or estimated sales, volume, demand or inventory movement for a tracked brand."),
        ("Change in drug positioning and messaging from key competitors",
         "Shift in claims, target patient, sequencing narrative or value proposition."),
        ("Marketing and disease-awareness campaigns from key competitors",
         "New or refreshed unbranded or branded campaign from a designated key competitor."),
        ("Marketing and disease-awareness campaigns from any company",
         "Any company running a disease-awareness or market-shaping campaign in the space."),
        ("Field force changes",
         "Sales force expansion, reduction, restructuring or territory realignment."),
        ("Launch readiness signals ahead of approval",
         "Pre-launch hiring, market shaping, payer pre-engagement or supply build-up before a decision."),
        ("Product launch and first commercial availability",
         "Product becomes commercially available in a tracked market; launch date confirmed or slipped."),
        ("DTC advertising launch or media spend shift",
         "New consumer campaign, TV/digital flight, or material change in measured media spend."),
        ("HCP promotional campaign, digital tactic or omnichannel programme",
         "New rep materials, email/digital programme, HCP portal or omnichannel activation."),
        ("Brand website, prescribing information or ISI update",
         "Change to brand site content, safety information or claims presentation."),
        ("Congress booth, sponsorship or exhibit presence",
         "Scale and nature of competitor commercial presence at congresses."),
        ("Key account, IDN, GPO or integrated-network contracting",
         "Contract, pilot or preferred-status arrangement with a large provider system."),
        ("Patient support, hub services or nurse-educator programme change",
         "New or modified patient support services, adherence programmes or field-nurse teams."),
        ("Specialty pharmacy, distribution or channel model change",
         "Change to distribution network, limited-distribution model, direct-to-patient or telehealth channel."),
        ("Sampling, starter or bridge programme change",
         "Introduction or withdrawal of sampling, starter packs or bridging supply."),
        ("Pre-approval market shaping and diagnosis drives",
         "Disease education, screening pushes or referral-pathway work ahead of a competitor launch."),
    ],
    "11. Market Performance & Demand Signals": [
        ("Prescription volume trend (TRx / NRx / claims)",
         "Movement in prescription or claims-based volume for a tracked or competing brand."),
        ("Market share or patient share shift",
         "Change in value, volume or patient share within the scoped indication."),
        ("Treatment-line, switching or sequencing pattern change",
         "Observed change in where an agent sits in the treatment pathway, or switching behaviour."),
        ("Persistence, adherence or discontinuation data",
         "New data on how long patients stay on therapy and why they stop."),
        ("Diagnosis, testing or screening rate change",
         "Change in the diagnosed, tested or treated proportion of the addressable population."),
        ("Epidemiology or patient-population estimate update",
         "Revised prevalence, incidence or addressable-population figures."),
        ("Share of voice or promotional reach data",
         "Competitor reach, frequency or share of voice versus our brand."),
        ("Launch uptake benchmarking versus analogues",
         "Competitor launch trajectory compared with historical analogue launches."),
    ],
    "12. Treatment Guidelines & Standard of Care": [
        ("Policy and guidelines in scoped indication",
         "Any policy, pathway or guideline development affecting the scoped indication."),
        ("Major clinical guideline update",
         "NCCN, ESMO, ASCO, ESC/ACC, EASL, ADA, GOLD, GINA or equivalent guideline revision."),
        ("Treatment algorithm, line-of-therapy or sequencing change",
         "Guideline or consensus change to where agents sit in the treatment sequence."),
        ("Professional society position or consensus statement",
         "Society statement, consensus paper or expert recommendation shaping practice."),
        ("Testing, screening or diagnostic guideline change",
         "Change to recommended biomarker testing, screening or diagnostic workup."),
        ("Quality measure, care pathway or provider protocol adoption",
         "Payer or provider adopts a pathway, protocol or quality measure affecting product choice."),
    ],
    "13. Devices, Diagnostics & Biomarkers": [
        ("Medical devices for key products in scoped indication",
         "Device development, approval or change linked to a tracked or competing product."),
        ("Companion diagnostics and testing guidelines in scoped indication",
         "CDx development, approval, label linkage or testing-guideline change."),
        ("Biomarkers for key products in scoped indication",
         "New predictive, prognostic or pharmacodynamic biomarker relevant to the class."),
        ("Diagnostics for key products in scoped indication",
         "Diagnostic assay, platform or laboratory-developed test relevant to patient identification."),
        ("CDx regulatory approval or co-approval with a therapy",
         "Diagnostic approved, co-approved or label-linked alongside a therapeutic."),
        ("Diagnostic reimbursement or testing-access change",
         "Coverage, coding or payment change affecting the test that gates therapy access."),
        ("Digital health, wearable or remote-monitoring integration",
         "Digital tool, app or connected device bundled with or supporting a competing therapy."),
        ("Drug-device combination product development",
         "Autoinjector, on-body delivery, pump or pen development for a competing agent."),
    ],
    "14. Manufacturing, CMC & Supply Chain": [
        ("Manufacturing compliance",
         "Compliance status, remediation or quality-system issue at a competitor facility."),
        ("Supply chain updates",
         "Any change to sourcing, logistics, inventory or supply reliability."),
        ("Manufacturing updates",
         "Process, scale, technology-transfer or network change in manufacturing."),
        ("New facility, capacity expansion or capital investment",
         "New plant, line, expansion or capex commitment signalling volume expectations."),
        ("CDMO agreement or technology transfer",
         "Contract manufacturing deal, second-source qualification or tech transfer."),
        ("Drug shortage, stock-out or supply allocation",
         "Product placed on a shortage list, allocated, or unavailable in a tracked market."),
        ("API, raw material or single-source dependency risk",
         "Constraint or concentration risk in API, excipients, vectors, media or single-source inputs."),
        ("Cost of goods, yield or process improvement",
         "Disclosed COGS reduction, yield improvement or process intensification."),
        ("Cold chain, logistics or distribution disruption",
         "Temperature excursion, freight, customs or distribution failure affecting supply."),
        ("Geopolitical, tariff or trade exposure in supply",
         "Tariffs, onshoring mandates, export controls or geopolitical risk in the supply base."),
    ],
    "15. Legal, Intellectual Property & Litigation": [
        ("Key patent grant, filing or publication",
         "New composition, method-of-use, formulation or manufacturing patent published or granted."),
        ("Patent expiry / loss-of-exclusivity date change",
         "Revision to the expected LOE date for a tracked or competing product."),
        ("Patent term extension or SPC decision",
         "PTE, SPC or paediatric extension granted, denied or challenged."),
        ("Patent litigation filed (Paragraph IV, BPCIA, infringement)",
         "Infringement suit, ANDA notice letter, BPCIA patent dance or declaratory action initiated."),
        ("Patent challenge outcome (IPR / PGR, EPO opposition, UPC)",
         "Validity challenge decision at PTAB, EPO opposition division, UPC or national court."),
        ("Patent litigation settlement with a generic or biosimilar",
         "Settlement setting an agreed entry date or licence terms for a follow-on product."),
        ("Trade secret, employment or misappropriation suit",
         "Litigation over confidential information, non-competes or employee movement."),
        ("Product liability, mass tort or class action",
         "Personal injury, mass tort, consumer or securities class action against a competitor."),
        ("Government investigation or enforcement action",
         "DOJ, FTC, SEC, FCPA, OIG, qui tam or anti-kickback investigation or settlement."),
        ("Antitrust or competition authority action",
         "Competition review of a deal, pay-for-delay, bundling or exclusionary-conduct case."),
        ("Citizen petition or regulatory-procedure challenge",
         "Citizen petition, procedural objection or transparency action used to delay a competitor."),
    ],
    "16. Loss of Exclusivity, Generics & Biosimilars": [
        ("Biosimilar or generic development programme initiated",
         "Follow-on developer announces or registers a programme against a tracked molecule."),
        ("Biosimilar / generic regulatory filing",
         "ANDA, 505(b)(2), biosimilar BLA or EU biosimilar application submitted or accepted."),
        ("Biosimilar / generic approval",
         "Follow-on product approved in any tracked market."),
        ("Biosimilar / generic launch, including at-risk launch",
         "Follow-on product reaches market, with or without patent resolution."),
        ("Authorised generic or branded-generic strategy",
         "Originator launches an authorised generic or repositions a brand defensively."),
        ("Interchangeability or automatic substitution policy",
         "Interchangeability granted, or pharmacy-level substitution rules change."),
        ("Post-LOE price and volume erosion data",
         "Observed erosion curve, discounting and share loss after follow-on entry."),
        ("Originator LOE defence strategy",
         "Formulation switch, device change, next-generation asset or contracting move to defend an eroding brand."),
    ],
    "17. Policy, Regulatory Environment & Macro": [
        ("Drug pricing legislation or reform",
         "IRA implementation, international reference pricing, most-favoured-nation or national pricing reform."),
        ("New or draft regulatory guidance affecting the class",
         "Agency guidance changing evidence expectations, endpoints or approval standards."),
        ("EU pharmaceutical legislation revision",
         "General pharmaceutical legislation, exclusivity reform or incentives package developments."),
        ("Clinical trial regulation, transparency or data-sharing rules",
         "CTR/CTIS, results-disclosure, diversity or data-sharing requirements changing."),
        ("Tariffs, trade policy or onshoring requirements",
         "Tariffs on pharmaceuticals or APIs, domestic manufacturing mandates or export controls."),
        ("Agency capacity, funding or review-timeline disruption",
         "Government shutdown, staffing loss, user-fee reauthorisation or backlog affecting review timing."),
        ("Geopolitical developments affecting cross-border R&D",
         "China biotech policy, BIOSECURE-type legislation, sanctions or restrictions on cross-border assets."),
        ("Healthcare system, payer model or coverage reform",
         "Structural reform to insurance, benefit design or national health service coverage in a key market."),
        ("Data privacy, AI or digital health regulation",
         "Rules affecting use of patient data, AI in development or digital product classification."),
    ],
    "18. Stakeholders: KOLs, Patients & Advocacy": [
        ("KOL sentiment, endorsement or public criticism",
         "Named expert publicly supports, questions or criticises an agent or the evidence behind it."),
        ("KOL movement, affiliation or role change",
         "Key expert changes institution, joins an advisory board, or takes a trial leadership role."),
        ("Patient advocacy group activity, funding or position",
         "Advocacy group campaign, funding relationship, access petition or public position."),
        ("Patient and caregiver sentiment / social listening",
         "Shift in patient community sentiment on efficacy, tolerability, burden or cost."),
        ("Digital opinion leader or online community discussion",
         "Influential online clinician or patient community discussion shaping perception."),
        ("Physician survey, market research or intent-to-prescribe data",
         "Published or syndicated research on prescriber attitudes, awareness or intent."),
        ("Centre of excellence, treatment network or referral pattern change",
         "Change in where patients are treated, or expansion of a competitor-aligned network."),
        ("Community versus academic adoption dynamics",
         "Difference in uptake, protocol adoption or comfort between care settings."),
    ],
    "19. Technology, Digital & Innovation": [
        ("AI / ML application in discovery, development or commercial",
         "Competitor deploys AI in target discovery, trial design, evidence generation or field enablement."),
        ("Digital therapeutic, app or software as a medical device",
         "Digital product developed, approved or bundled alongside a therapy in the space."),
        ("Novel manufacturing technology",
         "Continuous manufacturing, automated cell therapy, in-vivo engineering or similar capability shift."),
        ("Real-world data platform or data partnership",
         "Deal for EMR, claims, genomic or registry data assets relevant to the indication."),
        ("Technology partnership with a non-pharma player",
         "Alliance with a tech, device, retail-health or diagnostics company."),
        ("Novel delivery, formulation or targeting technology",
         "Platform advance in delivery, half-life extension, tissue targeting or conditional activation."),
        ("Decentralised or digital clinical trial capability",
         "Competitor adopts DCT, remote monitoring or e-consent at scale, affecting enrolment competitiveness."),
    ],
    "20. Talent, Organisation & Reputation": [
        ("Executive leadership change",
         "CEO, CMO, CCO, CFO, R&D head or therapy-area head appointed or departing."),
        ("Brand, medical or market access leadership hire",
         "Franchise-level leadership hire signalling launch intent or strategic priority."),
        ("Job postings signalling strategy, launch or TA entry",
         "Hiring patterns revealing new indications, geographies, launch timing or capability build."),
        ("Layoffs, hiring freeze or workforce reduction",
         "Headcount action affecting a competitor's ability to develop or commercialise."),
        ("Talent movement between competitors",
         "Notable hires from or to a competitor, especially commercial, medical or regulatory leadership."),
        ("Investigative media coverage or reputational crisis",
         "Investigative reporting, whistleblower account or public controversy affecting a competitor."),
        ("ESG, sustainability or access-to-medicine commitment",
         "Public commitment, index ranking or initiative on access, pricing ethics or environment."),
        ("Clinical trial diversity or health-equity initiative",
         "Diversity action plan, equity programme or representativeness commitment in trials."),
    ],
    "21. Analytical Outputs & Coverage Assurance": [
        ("Confirmed absence of news for monitored companies in the period",
         "A monitoring period closes with no qualifying disclosure from named watchlist companies; the no-update list is stated explicitly."),
        ("Analyst-modelled approval timeline versus company guidance",
         "Our own registrational-timeline model (base and upside case) diverges from the timing the company has guided to publicly."),
    ],
}


def desired_catalogue() -> list[tuple[str, str, str, int, str]]:
    """``(section, label, trigger, position, slug)`` for the whole non-custom catalogue.

    Deterministic and DB-independent on purpose: the slug is derived from ``TOPICS`` alone, so the
    same label yields the same slug on every machine and every run. That is what makes it safe to use
    as an UPSERT merge key — a slug computed against whatever happened to be in the table would drift
    between deploys and defeat the whole point.
    """
    taken: set[str] = set()
    out: list[tuple[str, str, str, int, str]] = []
    pos = 0
    for section, items in TOPICS.items():
        for label, trigger in items:
            out.append((section, label, trigger, pos, _unique(_slugify(label), taken)))
            pos += 1
    return out


def seed() -> None:
    """UPSERT the non-custom topic catalogue in place, preserving topic ids.

    NEVER delete-and-reinsert. ``feed_alert_criteria.topic_id`` is ``ON DELETE CASCADE``
    (app/models/feed_config.py), so dropping a topic row silently destroys every checkbox an analyst
    ticked against it — and this script runs in the compose init chain, i.e. on every single deploy.
    Matching an existing row and updating it keeps the id, so the cells survive.

    Rows are matched by label first (the stable human identity, and what the criteria screen shows),
    falling back to slug for a label that was reworded. A non-custom row matching neither is a topic
    genuinely removed from the catalogue above, and only then is it deleted.
    """
    desired = desired_catalogue()
    with SessionLocal() as db:
        existing = db.query(AlertTopic).filter(AlertTopic.is_custom.is_(False)).all()
        by_label = {t.label: t for t in existing}
        by_slug = {t.slug: t for t in existing if t.slug}

        # A custom topic squatting on a seeded slug would break the merge key (slug carries no DB
        # unique constraint). The seeded catalogue wins; re-slug the custom out of the way.
        customs = db.query(AlertTopic).filter(AlertTopic.is_custom.is_(True)).all()
        wanted_slugs = {slug for *_rest, slug in desired}
        # One mutable taken-set for the whole pass, so two re-slugged customs cannot collide with
        # each other either (_unique records its winner in the set it is given).
        taken = wanted_slugs | {t.slug for t in customs if t.slug}
        resquatted = 0
        for topic in customs:
            if topic.slug in wanted_slugs:
                topic.slug = _unique(_slugify(topic.label), taken)
                resquatted += 1

        matched_ids: set = set()
        inserted = updated = 0
        for section, label, trigger, pos, slug in desired:
            row = by_label.pop(label, None) or by_slug.pop(slug, None)
            if row is None:
                db.add(AlertTopic(section=section, label=label, trigger=trigger,
                                  position=pos, slug=slug, is_custom=False))
                inserted += 1
                continue
            by_slug.pop(row.slug, None)          # don't let a later entry re-match this row
            by_label.pop(row.label, None)
            row.section, row.label, row.position, row.slug = section, label, pos, slug
            row.trigger = trigger
            matched_ids.add(row.id)
            updated += 1

        stale = [t for t in existing if t.id not in matched_ids]
        for topic in stale:
            db.delete(topic)

        db.commit()
        pinned = _backfill_topic_slugs(db)
    print(f"seed_alert_topics: {inserted} inserted, {updated} updated in place, "
          f"{len(stale)} removed, {resquatted} custom slug(s) moved aside, "
          f"pinned {pinned} residual slug(s).")


def _backfill_topic_slugs(db) -> int:
    """Give any slug-NULL topic (e.g. a user-added custom topic) a unique slug. Idempotent — a slug
    is frozen once assigned."""
    taken = {s for (s,) in db.query(AlertTopic.slug).filter(AlertTopic.slug.isnot(None)).all()}
    updated = 0
    for topic in db.query(AlertTopic).filter(AlertTopic.slug.is_(None)).order_by(
            AlertTopic.position.asc(), AlertTopic.id.asc()).all():
        topic.slug = _unique(_slugify(topic.label), taken)
        updated += 1
    db.commit()
    return updated


if __name__ == "__main__":
    seed()

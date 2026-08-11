"""Regression tests for the per-feed content-SCOPE gate (app/feed_scope.py).

Guards the HR+/HER2- Breast-Cancer feed against the noise classes an analyst
flagged: wrong subtype (TNBC / HER2+), non-therapeutic modality (surgery /
imaging / radiotherapy / survivorship / bench science), regulator index pages,
and cross-tagged other-cancer items — while NEVER dropping an item that carries
an explicit HR+/HER2- signal.
"""
from app.feed_scope import bc_hrp_scope_verdict, apply_scope_gates


# ---- IN-SCOPE: an explicit HR+/HER2- signal always keeps the item ----
def test_hr_pos_her2_neg_kept():
    for t in [
        "Study of Elacestrant Versus Standard Endocrine Therapy in ER+/HER2- Breast Cancer",
        "Neoadjuvant stereotactic radiation with durvalumab in ER(+)HER2(-) breast cancer",
        "A Study of Ribociclib in HR+ Advanced Breast Cancer",
        "Endocrine Therapy With Abemaciclib for HR-positive Breast Cancer",
        "Trastuzumab Deruxtecan in HER2-low Advanced Breast Cancer",
        "Phase 3 of RLY-2608 + Fulvestrant vs Capivasertib in Breast Cancer",
    ]:
        is_out, reason = bc_hrp_scope_verdict(t)
        assert is_out is False, (t, reason)


def test_in_scope_signal_in_products_rescues_bare_title():
    # A modality word in the title, but a tracked HR+ asset in the extracted
    # products keeps it (a real ribociclib readout that mentions imaging).
    is_out, _ = bc_hrp_scope_verdict(
        "Imaging substudy readout", products=["Kisqali"], molecules=["ribociclib"]
    )
    assert is_out is False


# ---- OUT-OF-SCOPE: wrong subtype ----
def test_tnbc_dropped():
    for t in [
        "Platinum in Treating Patients With Residual Triple-Negative Breast Cancer",
        "SLC22A3 regulates ferroptosis in triple-negative breast cancer",
        "FDA backs Gilead's Trodelvy for first-line, triple-negative breast cancer",
    ]:
        is_out, reason = bc_hrp_scope_verdict(t)
        assert is_out is True and reason.startswith("subtype"), (t, reason)


def test_her2_positive_dropped():
    for t in [
        "Patient Navigation for HER2+ Metastatic Breast Cancer Treated With Tucatinib",
        "AI Model-Guided Neoadjuvant Anti-HER2 Targeted Therapy",
        "Dual HER2 TKI blockade with pyrotinib and lapatinib in advanced HER2-positive",
    ]:
        is_out, reason = bc_hrp_scope_verdict(t)
        assert is_out is True and reason.startswith("subtype"), (t, reason)


# ---- OUT-OF-SCOPE: non-therapeutic modality ----
def test_modality_dropped():
    for t in [
        "Robotic-Assisted Versus Endoscopic Axillary Lymph Node Dissection in Breast Cancer",
        "A Phase I Study of [68Ga]Ga-DWJ155 in Patients With Breast and Lung Cancers",
        "Portable, real-time 3D ultrasound for operator-independent breast imaging",
        "Cryoablation of Low Risk Small Breast Cancer",
        "Fear of Cancer Recurrence and Coping in Young Breast Cancer Survivors",
    ]:
        is_out, reason = bc_hrp_scope_verdict(t)
        assert is_out is True and reason.startswith("modality"), (t, reason)


def test_modality_slip_variants_dropped():
    # Variants the first-pass regex missed on a live re-audit: the "axilla" stem
    # (not just "axillary"), intraoperative anesthesia/surgery, imaging-contrast,
    # surgical-margin work, and extracellular-vesicle bench biomarkers.
    for t in [
        "Management of the Axilla for Early-Stage Breast Cancer: A State-Of-The-Art Review",
        "Comparison of Intraoperative Pectoral Nerve Block and Local Wound Infiltration",
        "Intraoperative NIR-II fluorescence guidance for precise tumor margin assessment",
        "Influence of gadolinium-based contrast agent on diffusion weightings of breast MRI",
        "Extracellular Vesicles in Breast Cancer Patients Undergoing Neoadjuvant Chemotherapy",
    ]:
        is_out, reason = bc_hrp_scope_verdict(t)
        assert is_out is True and reason.startswith("modality"), (t, reason)


def test_her2_directed_dropped():
    # "HER2-directed" with NO in-scope signal (an early HER2-directed antibody in
    # solid tumors) is dropped via the SOFT subtype path...
    is_out, reason = bc_hrp_scope_verdict(
        "A phase 1a/1b dose-escalation study of a HER2-directed antibody in solid tumors")
    assert is_out is True and reason.startswith("subtype"), reason
    # ...but it must NEVER override a tracked-asset rescue: a tumor-agnostic Enhertu
    # (trastuzumab deruxtecan) approval is franchise read-through for a tracked
    # HR+/HER2- asset and stays, even though the title says "HER2 Directed".
    assert bc_hrp_scope_verdict(
        "Enhertu Approved in the EU as First Tumor Agnostic HER2 Directed Therapy",
        products=["Enhertu"], molecules=["trastuzumab deruxtecan"])[0] is False
    # HER2-low in the title still rescues the legitimate HER2-low ADC case.
    assert bc_hrp_scope_verdict(
        "Trastuzumab deruxtecan, a HER2-directed ADC, in HER2-low breast cancer")[0] is False


def test_merkel_and_skin_cancer_other_cancer_dropped():
    # A regulator approval for a non-breast skin cancer cross-tagged onto BC.
    for t in [
        "MHRA approves Retifanlimab (ZYNYZ) for advanced Merkel cell skin cancer",
        "Pembrolizumab for advanced cutaneous squamous skin cancer",
    ]:
        is_out, reason = bc_hrp_scope_verdict(t)
        assert is_out is True and reason.startswith("other-cancer"), (t, reason)


# ---- OUT-OF-SCOPE: regulator index / other-cancer cross-tag ----
def test_boilerplate_and_other_cancer_dropped():
    assert bc_hrp_scope_verdict("Ongoing | Cancer Accelerated Approvals")[0] is True
    assert bc_hrp_scope_verdict("Agenda of the PRAC meeting 6-9 July 2026")[0] is True
    assert bc_hrp_scope_verdict("FDA Accepts NDA for Varegacestat in Desmoid Tumors")[0] is True


def test_tracked_drug_in_other_cancer_dropped():
    # A tracked HR+/HER2- asset studied in ANOTHER cancer (a drug-name Google
    # Alert cross-tag) must be dropped — the title's cancer type wins over the drug.
    for t, prods in [
        ("Diagnostic to Identify PTEN Deficiency Launched For Patients With Prostate Cancer",
         ["Capivasertib"]),
        ("Ensartinib Reduces Recurrence Risk in ALK-Positive NSCLC", ["Ensartinib"]),
        ("trastuzumab pamirtecan in HER2+ endometrial cancer", ["trastuzumab deruxtecan"]),
    ]:
        is_out, reason = bc_hrp_scope_verdict(t, products=prods)
        assert is_out is True and reason.startswith("other-cancer"), (t, reason)


def test_neuroendocrine_tumor_other_cancer_dropped():
    # Afinitor (everolimus) is a tracked HR+/HER2- BC asset AND an approved
    # neuroendocrine-tumor drug — a NET-titled item naming it as the study/
    # comparator drug must not be rescued by the bare in-scope drug match
    # (live prod cross-tag: "FDA rebuffs ITM's radiotherapeutic for
    # neuroendocrine tumours", "ITM neuroendocrine tumor drug spurned by FDA").
    for t, prods, mols in [
        ("FDA rebuffs ITM's radiotherapeutic for neuroendocrine tumours",
         ["ITM-11", "Afinitor"], ["everolimus"]),
        ("ITM neuroendocrine tumor drug spurned by FDA over manufacturing qualms",
         ["ITM-11", "Afinitor"], []),
    ]:
        is_out, reason = bc_hrp_scope_verdict(t, products=prods, molecules=mols)
        assert is_out is True and reason.startswith("other-cancer"), (t, reason)


def test_wrong_subtype_title_overrides_bare_drug_rescue():
    # A pure HER2+/TNBC-headlined item is NOT rescued by a cross-subtype ADC name...
    assert bc_hrp_scope_verdict(
        "Tucatinib in HER2-positive metastatic breast cancer",
        products=["trastuzumab deruxtecan"])[0] is True
    assert bc_hrp_scope_verdict(
        "FDA Approvals for Metastatic TNBC: 2 New Options", products=["sacituzumab"])[0] is True
    # ...but a receptor qualifier in the title, OR no subtype in the title, keeps it.
    assert bc_hrp_scope_verdict(
        "T-Bren Activity Across HER2-Positive and HER2-Low Advanced BC")[0] is False
    assert bc_hrp_scope_verdict(
        "T-DXd Plus Pertuzumab Sets New Standard", products=["trastuzumab deruxtecan"])[0] is False


def test_subtype_named_only_in_body_dropped():
    # A bench paper whose TITLE says only "breast cancer" but whose abstract names
    # the subtype (triple-negative) — caught via the clean summary, not the title.
    is_out, reason = bc_hrp_scope_verdict(
        "Merlin deficiency promotes immunosuppressive microenvironment in breast cancer",
        body="Highlights a novel target in Merlin-deficient triple-negative breast cancer.")
    assert is_out is True and reason.startswith("subtype"), reason
    # ... but an in-scope drug/receptor in the item still rescues it even if the
    # summary contrasts with triple-negative disease.
    is_out2, _ = bc_hrp_scope_verdict(
        "Ribociclib benefit in HR+ breast cancer", products=["ribociclib"],
        body="Unlike triple-negative disease, HR+ tumors respond to CDK4/6 inhibition.")
    assert is_out2 is False


def test_other_cancer_named_only_in_body_dropped():
    # A regulator/FDA notice titled only by the drug, with the cancer type in the
    # abstract — dropped via the body scan, UNLESS a breast drug is also present.
    is_out, reason = bc_hrp_scope_verdict(
        "FDA approves pembrolizumab and berahyaluronidase alfa",
        products=["Keytruda", "Padcev"],
        body="pembrolizumab approved for muscle invasive bladder cancer")
    assert is_out is True and reason.startswith("other-cancer"), reason
    # ...multi-approval notice that also names a breast drug stays (in-scope rescue).
    is_out2, _ = bc_hrp_scope_verdict(
        "FDA approves several oncology drugs", products=["palbociclib"],
        body="palbociclib maintenance for HR+ breast cancer; pembrolizumab for bladder cancer")
    assert is_out2 is False


def test_drug_in_breast_with_other_site_kept():
    # "breast cancer with lung metastases" still names breast in the title -> kept.
    is_out, _ = bc_hrp_scope_verdict(
        "Elacestrant in ER+ breast cancer with lung metastases", products=["Elacestrant"])
    assert is_out is False


# ---- dispatcher only touches feeds that define a scope ----
def test_apply_scope_gates_leaves_other_feeds():
    assert apply_scope_gates(["BC_HRP", "MASH"], "Axillary dissection in breast cancer") == ["MASH"]
    assert apply_scope_gates(["MASH"], "Axillary dissection in breast cancer") == ["MASH"]
    assert apply_scope_gates(["BC_HRP"], "Ribociclib in HR+ breast cancer") == ["BC_HRP"]

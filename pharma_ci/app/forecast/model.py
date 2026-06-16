"""Trained outcome model (P3) — a logistic regression behind ``OutcomeModel``.

A genuine trained ML model on the platform's own trial data, in **pure numpy**
(zero new dependencies, no ~1GB PyTorch/RDKit image bloat, commercial-clean,
fully interpretable). Per-trial features: phase, therapy-area one-hot, sponsor
industry flag, log-enrollment, MoA-known flag, recruiting flag. Label = the
program ADVANCED past its phase (1) vs the trial was TERMINATED (0) — the same
grounded signal the P4 backtest scores against.

Coefficients persist in ``forecast_priors`` (kind='model') so they survive
rebuilds and the calibration loop can retrain. The ``OutcomeModel`` ABC is the
swap-seam: a heavier HINT/PyTorch backend can replace ``LogisticOutcomeModel``
with no change to ``app.prediction``.
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import date, datetime, time, timezone

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.forecast.priors import map_to_ta_area
from app.models.forecast import ForecastPrior
from app.models.intelligence import LandscapeTrial, TrialStatusHistory
from app.sponsor_class import is_industry_sponsor

logger = logging.getLogger(__name__)

_MODEL_KEY = "model:logistic"
_TA_VOCAB = [
    "ONCOLOGY", "HEMATOLOGY", "METABOLIC", "GASTROENTEROLOGY", "PSYCHIATRY",
    "NEUROLOGY", "INFECTIOUS", "AUTOIMMUNE", "CARDIOVASCULAR", "RESPIRATORY",
    "OPHTHALMOLOGY",
]
_TERMINAL = {"TERMINATED", "WITHDRAWN", "SUSPENDED"}


def _features(*, phase_rank, indication, moa_class, sponsor, enrollment, is_recruiting) -> list[float]:
    """Fixed-order feature vector (continuous first, then flags + TA one-hot)."""
    area = map_to_ta_area(indication)
    feats = [
        float(phase_rank or 0),                      # continuous (standardized at fit)
        float(np.log1p(enrollment or 0)),            # continuous
        1.0 if (sponsor and is_industry_sponsor([sponsor])) else 0.0,
        1.0 if (moa_class and moa_class != "Other") else 0.0,
        1.0 if is_recruiting else 0.0,
    ]
    feats += [1.0 if area == ta else 0.0 for ta in _TA_VOCAB]
    return feats


# Human-readable names in the SAME fixed order as ``_features`` — used by the
# explainable serving layer to attribute a probability to its drivers.
FEATURE_NAMES: list[str] = [
    "phase_rank", "log_enrollment", "industry_sponsor", "moa_known", "is_recruiting",
] + [f"ta_{ta.lower()}" for ta in _TA_VOCAB]

_N_CONT = 2  # first two features are standardized


class LeakageError(ValueError):
    """A point-in-time feature assembly used data stamped after its as-of date."""


def assert_no_leakage(features: dict, as_of: date | str | None) -> None:
    """Raise ``LeakageError`` if any feature is stamped after ``as_of``.

    Narrow but real: an as-of feature dict carries ``_stamps`` (feature → ISO
    date of when that value was first known to the platform). A stamp after
    ``as_of`` — a trial first seen only after the replay date, or a status
    snapshot recorded later — means post-hoc information would contaminate the
    prediction (the backtest cardinal sin), so we fail loudly instead of
    producing a flattering-but-fake track record. No-op when ``as_of`` is None
    (live serving has nothing to leak).
    """
    if as_of is None:
        return
    limit = as_of if isinstance(as_of, str) else as_of.isoformat()
    leaked = {k: d for k, d in (features.get("_stamps") or {}).items() if d and d > limit}
    if leaked:
        raise LeakageError(f"point-in-time violation (as_of {limit}): {leaked}")


def assemble_subject(db: Session, trial, *, as_of: date | None = None) -> dict:
    """The model's subject dict from a landscape/historical trial row.

    The single seam between a trial row and ``predict_proba``/``attributions``
    — the same fields ``build_training_set`` learns from. With ``as_of`` set
    (backtest / point-in-time replay), only data stamped on or before that date
    may contribute: status (and the phase actually reached) is reconstructed
    from the append-only ``trial_status_history`` timeline instead of the live
    row, registration-time facts are stamped by when the trial was first seen,
    and ``assert_no_leakage`` enforces the discipline before the features leave
    this function.
    """
    subject = {
        "phase_rank": trial.phase_rank, "indication": trial.indication,
        "moa_class": trial.moa_class, "sponsor": trial.sponsor_raw,
        "enrollment": trial.enrollment,
        "is_recruiting": (trial.status or "").upper() == "RECRUITING",
    }
    if as_of is None:
        return subject

    created = getattr(trial, "created_at", None)
    first_seen = created.date() if created else as_of  # unstamped row → assume known
    # registration-time facts: known since the trial entered the platform
    stamps: dict[str, date] = {
        k: first_seen for k in ("phase_rank", "indication", "moa_class", "sponsor", "enrollment")
    }
    cutoff = datetime.combine(as_of, time.max, tzinfo=timezone.utc)
    snap = db.execute(
        select(TrialStatusHistory)
        .where(TrialStatusHistory.nct_id == trial.nct_id,
               TrialStatusHistory.recorded_at <= cutoff)
        .order_by(TrialStatusHistory.recorded_at.desc())
        .limit(1)
    ).scalars().first()
    if snap is not None:
        subject["is_recruiting"] = (snap.status or "").upper() == "RECRUITING"
        if snap.phase_rank:  # the phase actually reached by as_of, not today's
            subject["phase_rank"] = snap.phase_rank
        stamps["is_recruiting"] = snap.recorded_at.date()
    else:
        # no snapshot known by as_of — today's live status would be leakage
        subject["is_recruiting"] = False
        stamps["is_recruiting"] = first_seen
    subject["_as_of"] = as_of.isoformat()
    subject["_stamps"] = {k: d.isoformat() for k, d in stamps.items()}
    assert_no_leakage(subject, as_of)
    return subject


def build_training_set(db: Session) -> tuple[list[list[float]], list[int]]:
    """Shared labelled feature/label rows: advanced past phase (1) vs terminated (0).

    Unions the tracked competitive landscape with the broad ``historical_trials``
    corpus (AACT-style, free CT.gov pull) so the model trains on a large,
    representative population rather than the ~hundreds of selection-biased tracked
    trials. The advancement label (asset reached a higher phase) is computed across
    the COMBINED set. Used by both the numpy logistic and the PyTorch backends.
    """
    from app.models.forecast import HistoricalTrial

    # unified records: (nct, asset_norm, phase_rank, status, indication, moa, sponsor, enrollment)
    records: dict[str, dict] = {}
    for t in db.execute(select(LandscapeTrial).where(LandscapeTrial.phase_rank.isnot(None))).scalars():
        records[t.nct_id] = {
            "asset_norm": t.asset_norm, "phase_rank": t.phase_rank or 0, "status": t.status,
            "indication": t.indication, "moa_class": t.moa_class, "sponsor": t.sponsor_raw,
            "enrollment": t.enrollment,
        }
    try:  # historical corpus is optional (table may be empty/absent)
        for h in db.execute(select(HistoricalTrial).where(HistoricalTrial.phase_rank.isnot(None))).scalars():
            records.setdefault(h.nct_id, {
                "asset_norm": h.asset_norm, "phase_rank": h.phase_rank or 0, "status": h.status,
                "indication": h.indication, "moa_class": h.moa_class, "sponsor": h.sponsor_raw,
                "enrollment": h.enrollment,
            })
    except Exception as exc:  # noqa: BLE001
        logger.info("historical_trials unavailable (%s) — training on landscape only", exc)

    asset_max: dict[str, int] = {}
    for r in records.values():
        if r["asset_norm"]:
            asset_max[r["asset_norm"]] = max(asset_max.get(r["asset_norm"], 0), r["phase_rank"])

    X_rows, y_rows = [], []
    for r in records.values():
        if r["phase_rank"] >= 4:
            continue
        status = (r["status"] or "").upper()
        if status in _TERMINAL:
            y = 0
        elif r["asset_norm"] and asset_max.get(r["asset_norm"], 0) > r["phase_rank"]:
            y = 1
        else:
            continue
        X_rows.append(_features(
            phase_rank=r["phase_rank"], indication=r["indication"], moa_class=r["moa_class"],
            sponsor=r["sponsor"], enrollment=r["enrollment"],
            is_recruiting=(status == "RECRUITING"),
        ))
        y_rows.append(y)
    return X_rows, y_rows


class OutcomeModel(ABC):
    """The swap-seam: any trained model that scores a development subject."""

    @property
    @abstractmethod
    def is_trained(self) -> bool: ...

    @abstractmethod
    def predict_proba(self, subject: dict) -> float | None: ...


class LogisticOutcomeModel(OutcomeModel):
    """L2-regularised logistic regression, trained + served from numpy arrays."""

    def __init__(self) -> None:
        self.w: np.ndarray | None = None
        self.b: float = 0.0
        self.mean: np.ndarray | None = None
        self.std: np.ndarray | None = None
        self.meta: dict = {}

    @property
    def is_trained(self) -> bool:
        return self.w is not None

    # ── load / save (persist coefficients in forecast_priors.meta) ────────────
    def load(self, db: Session) -> bool:
        row = db.execute(
            select(ForecastPrior).where(ForecastPrior.prior_key == _MODEL_KEY)
        ).scalars().first()
        if not row or not row.meta or "w" not in row.meta:
            return False
        m = row.meta
        self.w = np.array(m["w"], dtype=float)
        self.b = float(m["b"])
        self.mean = np.array(m["mean"], dtype=float)
        self.std = np.array(m["std"], dtype=float)
        self.meta = {k: m.get(k) for k in ("n_train", "train_brier", "train_acc", "pos_rate")}
        return True

    def _save(self, db: Session) -> None:
        blob = {
            "w": self.w.tolist(), "b": self.b,
            "mean": self.mean.tolist(), "std": self.std.tolist(),
            **self.meta,
        }
        row = db.execute(
            select(ForecastPrior).where(ForecastPrior.prior_key == _MODEL_KEY)
        ).scalars().first()
        if row:
            row.kind = "model"; row.label = "Logistic outcome model"
            row.p = float(self.meta.get("train_brier") or 0.0)
            row.source = "calibrated"; row.meta = blob
        else:
            db.add(ForecastPrior(
                prior_key=_MODEL_KEY, kind="model", label="Logistic outcome model",
                p=float(self.meta.get("train_brier") or 0.0), source="calibrated",
                citation="Trained in-house (numpy logistic) on tracked-trial advancement.",
                meta=blob,
            ))
        db.commit()

    # ── training ───────────────────────────────────────────────────────────────
    def train(self, db: Session, *, epochs: int = 400, lr: float = 0.1, l2: float = 1e-3) -> dict:
        X_rows, y_rows = build_training_set(db)
        n = len(y_rows)
        if n < 30 or len(set(y_rows)) < 2:
            return {"trained": False, "n": n, "reason": "not enough labelled, two-class data"}

        X = np.array(X_rows, dtype=float)
        y = np.array(y_rows, dtype=float)
        # standardize the continuous columns
        self.mean = np.zeros(X.shape[1]); self.std = np.ones(X.shape[1])
        self.mean[:_N_CONT] = X[:, :_N_CONT].mean(axis=0)
        self.std[:_N_CONT] = X[:, :_N_CONT].std(axis=0) + 1e-9
        Xs = (X - self.mean) / self.std

        w = np.zeros(X.shape[1]); b = 0.0
        for _ in range(epochs):
            z = Xs @ w + b
            p = 1.0 / (1.0 + np.exp(-z))
            err = p - y
            gw = Xs.T @ err / n + l2 * w
            gb = err.mean()
            w -= lr * gw; b -= lr * gb
        self.w, self.b = w, float(b)

        p = 1.0 / (1.0 + np.exp(-(Xs @ w + b)))
        brier = float(((p - y) ** 2).mean())
        acc = float(((p >= 0.5).astype(float) == y).mean())
        self.meta = {"n_train": n, "train_brier": round(brier, 4),
                     "train_acc": round(acc, 4), "pos_rate": round(float(y.mean()), 4)}
        self._save(db)
        return {"trained": True, **self.meta}

    # ── inference ────────────────────────────────────────────────────────────────
    def predict_proba(self, subject: dict) -> float | None:
        if not self.is_trained:
            return None
        x = np.array(_features(
            phase_rank=subject.get("phase_rank"), indication=subject.get("indication"),
            moa_class=subject.get("moa_class"), sponsor=subject.get("sponsor"),
            enrollment=subject.get("enrollment"), is_recruiting=subject.get("is_recruiting"),
        ), dtype=float)
        xs = (x - self.mean) / self.std
        z = float(xs @ self.w + self.b)
        return float(1.0 / (1.0 + np.exp(-z)))

    def attributions(self, subject: dict) -> list[dict]:
        """Per-feature additive logit contribution = weight × standardized value.

        ``z = Σ wᵢ·standardize(xᵢ) + b`` (the log-odds), so ``wᵢ·standardize(xᵢ)``
        is exactly how much feature *i* pushed the log-odds up/down — honest,
        model-faithful drivers (associations, not causes). ``value`` is the raw
        (un-standardized) feature for readability. Sorted by |contribution|.
        """
        if not self.is_trained:
            return []
        x = np.array(_features(
            phase_rank=subject.get("phase_rank"), indication=subject.get("indication"),
            moa_class=subject.get("moa_class"), sponsor=subject.get("sponsor"),
            enrollment=subject.get("enrollment"), is_recruiting=subject.get("is_recruiting"),
        ), dtype=float)
        xs = (x - self.mean) / self.std
        contribs = self.w * xs
        out = [
            {"feature": name, "value": round(float(raw), 4),
             "weight": round(float(w_i), 4), "contribution": round(float(c_i), 4)}
            for name, raw, w_i, c_i in zip(FEATURE_NAMES, x, self.w, contribs)
        ]
        out.sort(key=lambda d: abs(d["contribution"]), reverse=True)
        return out


# module-level caches so loaded models are reused across requests
_LOGISTIC = LogisticOutcomeModel()
_TORCH: OutcomeModel | None = None
_ACTIVE_KEY = "model:active"


def active_backend(db: Session) -> str:
    """The configured active backend — 'logistic' (default) or 'torch'.

    Logistic is the default because at this data volume it's better-calibrated than
    the MLP; torch is opt-in (set when explicitly trained). Stored in forecast_priors.
    """
    row = db.execute(select(ForecastPrior).where(ForecastPrior.prior_key == _ACTIVE_KEY)).scalars().first()
    return ((row.meta or {}).get("backend") if row else None) or "logistic"


def set_active_backend(db: Session, backend: str) -> None:
    row = db.execute(select(ForecastPrior).where(ForecastPrior.prior_key == _ACTIVE_KEY)).scalars().first()
    if row:
        row.meta = {"backend": backend}
    else:
        db.add(ForecastPrior(prior_key=_ACTIVE_KEY, kind="config", label="Active outcome backend",
                             p=0.0, source="config", meta={"backend": backend}))
    db.commit()


def get_outcome_model(db: Session) -> OutcomeModel:
    """Return the active outcome model (default logistic; torch only if configured).

    The swap-seam in action — callers in app.prediction never change. Torch is used
    only when it's the configured active backend AND installed AND trained; otherwise
    the always-available numpy logistic model serves.
    """
    global _TORCH
    if active_backend(db) == "torch":
        try:
            from app.forecast.torch_model import TorchOutcomeModel, torch_available

            if torch_available():
                if _TORCH is None:
                    _TORCH = TorchOutcomeModel()
                if not _TORCH.is_trained:
                    _TORCH.load(db)
                if _TORCH.is_trained:
                    return _TORCH
        except Exception as exc:  # noqa: BLE001 — torch missing/broken → logistic
            logger.info("torch backend unavailable (%s) — using logistic", exc)
    if not _LOGISTIC.is_trained:
        _LOGISTIC.load(db)
    return _LOGISTIC


def train_outcome_model(db: Session, backend: str = "logistic") -> dict:
    """Train (or retrain) the outcome model + make it the active backend.

    ``backend`` = 'logistic' (default, numpy) | 'torch' (PyTorch MLP, if installed).
    """
    global _TORCH
    if backend == "torch":
        from app.forecast.torch_model import TorchOutcomeModel

        _TORCH = TorchOutcomeModel()
        result = _TORCH.train(db)
    else:
        result = _LOGISTIC.train(db)
    if result.get("trained"):
        set_active_backend(db, backend)
    return {"backend": backend, **result}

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

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.forecast.priors import map_to_ta_area
from app.models.forecast import ForecastPrior
from app.models.intelligence import LandscapeTrial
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


_N_CONT = 2  # first two features are standardized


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

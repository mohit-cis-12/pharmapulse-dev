"""PyTorch outcome model (P3, optional heavy backend) — a small MLP behind the
same ``OutcomeModel`` seam as the numpy logistic model.

This is the "torch path" the HINT research model would slot into. It trains a
2-hidden-layer MLP on the identical grounded advancement dataset
(``app.forecast.model.build_training_set``), persists its weights in
``forecast_priors`` (prior_key='model:torch') so they survive rebuilds, and is
chosen by ``get_outcome_model`` whenever torch is installed AND it's trained.

CPU-only (no GPU needed). ``torch`` is imported lazily inside every method so the
whole app degrades gracefully to the logistic model when torch isn't installed.

NOTE on literal HINT: the published HINT model additionally requires molecule
SMILES + ICD-coded disease + eligibility-criteria text per trial — inputs our
``landscape_trials`` doesn't carry. Wiring real HINT means building that input
pipeline (PubChem/ChEMBL SMILES + ICD mapping + CT.gov criteria); this MLP proves
the torch backend + seam end-to-end in the meantime.
"""
from __future__ import annotations

import logging

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.forecast.model import OutcomeModel, _features, _N_CONT, build_training_set
from app.models.forecast import ForecastPrior

logger = logging.getLogger(__name__)

_MODEL_KEY = "model:torch"


def torch_available() -> bool:
    try:
        import torch  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _make_net(torch, n_in: int):
    nn = torch.nn
    return nn.Sequential(
        nn.Linear(n_in, 16), nn.ReLU(),
        nn.Linear(16, 8), nn.ReLU(),
        nn.Linear(8, 1),
    )


class TorchOutcomeModel(OutcomeModel):
    def __init__(self) -> None:
        self._net = None
        self.mean: np.ndarray | None = None
        self.std: np.ndarray | None = None
        self.n_in: int = 0
        self.meta: dict = {}

    @property
    def is_trained(self) -> bool:
        return self._net is not None

    # ── persistence (state_dict as JSON lists in forecast_priors.meta) ─────────
    def _save(self, db: Session, state: dict) -> None:
        import torch

        blob = {
            "state": {k: v.detach().cpu().numpy().tolist() for k, v in state.items()},
            "mean": self.mean.tolist(), "std": self.std.tolist(), "n_in": self.n_in,
            **self.meta,
        }
        row = db.execute(select(ForecastPrior).where(ForecastPrior.prior_key == _MODEL_KEY)).scalars().first()
        if row:
            row.kind = "model"; row.label = "PyTorch MLP outcome model"
            row.p = float(self.meta.get("train_brier") or 0.0); row.source = "calibrated"; row.meta = blob
        else:
            db.add(ForecastPrior(
                prior_key=_MODEL_KEY, kind="model", label="PyTorch MLP outcome model",
                p=float(self.meta.get("train_brier") or 0.0), source="calibrated",
                citation="Trained in-house (PyTorch MLP, CPU) on tracked-trial advancement.",
                meta=blob,
            ))
        db.commit()

    def load(self, db: Session) -> bool:
        if not torch_available():
            return False
        row = db.execute(select(ForecastPrior).where(ForecastPrior.prior_key == _MODEL_KEY)).scalars().first()
        if not row or not row.meta or "state" not in row.meta:
            return False
        import torch

        m = row.meta
        self.n_in = int(m["n_in"]); self.mean = np.array(m["mean"]); self.std = np.array(m["std"])
        net = _make_net(torch, self.n_in)
        net.load_state_dict({k: torch.tensor(v, dtype=torch.float32) for k, v in m["state"].items()})
        net.eval()
        self._net = net
        self.meta = {k: m.get(k) for k in ("n_train", "train_brier", "train_acc", "pos_rate")}
        return True

    # ── training ───────────────────────────────────────────────────────────────
    def train(self, db: Session, *, epochs: int = 600, lr: float = 0.01) -> dict:
        if not torch_available():
            return {"trained": False, "reason": "torch not installed"}
        import torch

        X_rows, y_rows = build_training_set(db)
        n = len(y_rows)
        if n < 30 or len(set(y_rows)) < 2:
            return {"trained": False, "n": n, "reason": "not enough labelled, two-class data"}

        X = np.array(X_rows, dtype=float)
        y = np.array(y_rows, dtype=float)
        self.mean = np.zeros(X.shape[1]); self.std = np.ones(X.shape[1])
        self.mean[:_N_CONT] = X[:, :_N_CONT].mean(axis=0)
        self.std[:_N_CONT] = X[:, :_N_CONT].std(axis=0) + 1e-9
        Xs = (X - self.mean) / self.std
        self.n_in = X.shape[1]

        xt = torch.tensor(Xs, dtype=torch.float32)
        yt = torch.tensor(y, dtype=torch.float32).unsqueeze(1)
        net = _make_net(torch, self.n_in)
        opt = torch.optim.Adam(net.parameters(), lr=lr, weight_decay=1e-3)
        loss_fn = torch.nn.BCEWithLogitsLoss()
        net.train()
        for _ in range(epochs):
            opt.zero_grad()
            loss = loss_fn(net(xt), yt)
            loss.backward()
            opt.step()
        net.eval()
        with torch.no_grad():
            p = torch.sigmoid(net(xt)).squeeze(1).numpy()
        brier = float(((p - y) ** 2).mean())
        acc = float(((p >= 0.5).astype(float) == y).mean())
        self._net = net
        self.meta = {"n_train": n, "train_brier": round(brier, 4),
                     "train_acc": round(acc, 4), "pos_rate": round(float(y.mean()), 4),
                     "backend": "torch", "torch_version": torch.__version__}
        self._save(db, net.state_dict())
        return {"trained": True, **self.meta}

    # ── inference ────────────────────────────────────────────────────────────────
    def predict_proba(self, subject: dict) -> float | None:
        if not self.is_trained:
            return None
        import torch

        x = np.array(_features(
            phase_rank=subject.get("phase_rank"), indication=subject.get("indication"),
            moa_class=subject.get("moa_class"), sponsor=subject.get("sponsor"),
            enrollment=subject.get("enrollment"), is_recruiting=subject.get("is_recruiting"),
        ), dtype=float)
        xs = (x - self.mean) / self.std
        with torch.no_grad():
            z = self._net(torch.tensor(xs, dtype=torch.float32).unsqueeze(0))
            return float(torch.sigmoid(z).item())

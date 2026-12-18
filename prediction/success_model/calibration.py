"""Probability calibration methods, Murphy Brier decomposition, and Model 1 evaluation metrics."""

from __future__ import annotations

from copy import deepcopy

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar
from sklearn.base import clone
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold

EPS = 1e-4
CALIBRATION_METHODS = ("none", "platt", "temperature", "isotonic")


def clip_proba(p: np.ndarray) -> np.ndarray:
    return np.clip(np.asarray(p, dtype=float), EPS, 1.0 - EPS)


def to_logit(p: np.ndarray) -> np.ndarray:
    pc = clip_proba(p)
    return np.log(pc / (1.0 - pc))


def sigmoid(z: np.ndarray) -> np.ndarray:
    z = np.clip(np.asarray(z, dtype=float), -30.0, 30.0)
    return 1.0 / (1.0 + np.exp(-z))


class IdentityCalibrator:
    """No-op calibrator that clips probabilities into (EPS, 1 - EPS)."""

    def fit(self, p: np.ndarray, y: np.ndarray) -> "IdentityCalibrator":
        return self

    def transform(self, p: np.ndarray) -> np.ndarray:
        return clip_proba(p)


class PlattCalibrator:
    """Two-parameter sigmoid (Platt) calibration on log-odds: sigmoid(a * logit(p) + b)."""

    def __init__(self) -> None:
        self.model_: LogisticRegression | None = None
        self.constant_: float | None = None

    def fit(self, p: np.ndarray, y: np.ndarray) -> "PlattCalibrator":
        y_int = np.asarray(y, dtype=int)
        if len(np.unique(y_int)) < 2:
            self.constant_ = float(np.mean(y_int))
            return self
        self.model_ = LogisticRegression(C=1e4, max_iter=5000).fit(to_logit(p)[:, None], y_int)
        return self

    def transform(self, p: np.ndarray) -> np.ndarray:
        if self.constant_ is not None:
            return clip_proba(np.full(len(p), self.constant_))
        assert self.model_ is not None
        return clip_proba(self.model_.predict_proba(to_logit(p)[:, None])[:, 1])


class TemperatureCalibrator:
    """One-parameter temperature scaling on log-odds: sigmoid(logit(p) / T), minimizing log loss."""

    def __init__(self, bounds: tuple[float, float] = (0.1, 10.0)) -> None:
        self.bounds = bounds
        self.temperature_: float = 1.0

    def fit(self, p: np.ndarray, y: np.ndarray) -> "TemperatureCalibrator":
        y_arr = np.asarray(y, dtype=float)
        if len(np.unique(y_arr)) < 2:
            self.temperature_ = 1.0
            return self
        logits = to_logit(p)

        def nll(temp: float) -> float:
            q = clip_proba(sigmoid(logits / temp))
            return float(-np.mean(y_arr * np.log(q) + (1.0 - y_arr) * np.log(1.0 - q)))

        res = minimize_scalar(nll, bounds=self.bounds, method="bounded")
        self.temperature_ = float(res.x) if res.success else 1.0
        return self

    def transform(self, p: np.ndarray) -> np.ndarray:
        return clip_proba(sigmoid(to_logit(p) / self.temperature_))


class IsotonicCalibrator:
    """Non-parametric monotonic calibration via isotonic regression."""

    def __init__(self) -> None:
        self.model_: IsotonicRegression | None = None

    def fit(self, p: np.ndarray, y: np.ndarray) -> "IsotonicCalibrator":
        self.model_ = IsotonicRegression(y_min=EPS, y_max=1.0 - EPS, out_of_bounds="clip")
        self.model_.fit(clip_proba(p), np.asarray(y, dtype=float))
        return self

    def transform(self, p: np.ndarray) -> np.ndarray:
        assert self.model_ is not None
        return clip_proba(self.model_.transform(clip_proba(p)))


def make_calibrator(method: str):
    if method == "none":
        return IdentityCalibrator()
    if method == "platt":
        return PlattCalibrator()
    if method == "temperature":
        return TemperatureCalibrator()
    if method == "isotonic":
        return IsotonicCalibrator()
    raise ValueError(f"Unknown calibration method={method!r}; expected one of {CALIBRATION_METHODS}")


class CalibratedSuccessModel:
    """Leakage-free success predictor with grouped out-of-fold post-hoc calibration."""

    def __init__(self, transformer, estimator, calibration: str = "platt", n_inner_splits: int = 5) -> None:
        self.transformer = transformer
        self.estimator = estimator
        self.calibration = calibration
        self.n_inner_splits = n_inner_splits

        self.fitted_transformer_ = None
        self.fitted_estimator_ = None
        self.calibrator_ = None
        self.constant_: float | None = None

    def _fit_base(self, frame: pd.DataFrame):
        tf = deepcopy(self.transformer)
        x = tf.fit_transform(frame)
        y = frame["label_success"].astype(int).to_numpy()
        if len(np.unique(y)) < 2:
            return tf, None, float(np.mean(y))
        est = clone(self.estimator).fit(x, y)
        return tf, est, None

    @staticmethod
    def _predict_base(tf, est, constant: float | None, frame: pd.DataFrame) -> np.ndarray:
        # Fitted fold transformers check candidate coverage even when the fold
        # classifier falls back to a constant value.
        x = tf.transform(frame) if tf is not None else None
        if constant is not None or est is None:
            return clip_proba(np.full(len(frame), 0.5 if constant is None else constant))
        if x is None:
            raise ValueError("Fitted transformer is unavailable")
        classes = list(est.classes_)
        return clip_proba(est.predict_proba(x)[:, classes.index(1)])

    def fit(self, train_df: pd.DataFrame, group_col: str = "test_name") -> "CalibratedSuccessModel":
        self.known_models_ = tuple(sorted(train_df["debug_model"].astype(str).unique()))
        train_df = train_df.reset_index(drop=True)
        y = train_df["label_success"].astype(int).to_numpy()
        if len(np.unique(y)) < 2:
            self.constant_ = float(np.mean(y))
            self.calibrator_ = IdentityCalibrator()
            return self

        self.calibrator_ = make_calibrator(self.calibration)
        if self.calibration != "none":
            n_groups = int(train_df[group_col].nunique())
            n_splits = min(self.n_inner_splits, n_groups)
            if n_splits >= 2:
                oof = np.full(len(train_df), np.nan, dtype=float)
                splitter = GroupKFold(n_splits=n_splits)
                for tr_idx, va_idx in splitter.split(train_df, groups=train_df[group_col]):
                    tf_i, est_i, const_i = self._fit_base(train_df.iloc[tr_idx])
                    oof[va_idx] = self._predict_base(tf_i, est_i, const_i, train_df.iloc[va_idx])
                self.calibrator_.fit(oof, y)
            else:
                self.calibrator_ = IdentityCalibrator()

        self.fitted_transformer_, self.fitted_estimator_, self.constant_ = self._fit_base(train_df)
        return self

    def predict_proba(self, frame: pd.DataFrame) -> np.ndarray:
        known = getattr(self, "known_models_", None)
        if known is None:
            tf = getattr(self, "fitted_transformer_", None)
            known = getattr(tf, "llms_", None)
        if known is None:
            raise ValueError("Artifact has no recorded training models; retrain before inference")
        unknown = set(frame["debug_model"].astype(str)) - set(known)
        if unknown:
            raise ValueError("Model candidates absent from training: " + ", ".join(sorted(unknown)))
        raw = self._predict_base(self.fitted_transformer_, self.fitted_estimator_, self.constant_, frame)
        assert self.calibrator_ is not None
        return self.calibrator_.transform(raw)


def brier_decomposition(y: np.ndarray, p: np.ndarray, n_bins: int = 10) -> dict[str, float]:
    """Murphy (1973) Brier decomposition into reliability - resolution + uncertainty.

    Note: on continuous probabilities binned into ``n_bins``, ``reliability - resolution + uncertainty``
    equals the binned Brier score (exact when probabilities are discrete bin means).
    """
    y_arr = np.asarray(y, dtype=float)
    p_arr = clip_proba(p)
    y_bar = float(np.mean(y_arr))
    uncertainty = y_bar * (1.0 - y_bar)
    bins = np.minimum((p_arr * n_bins).astype(int), n_bins - 1)
    reliability = 0.0
    resolution = 0.0
    n = float(len(y_arr))
    for b in np.unique(bins):
        mask = bins == b
        nk = float(np.sum(mask))
        pk = float(np.mean(p_arr[mask]))
        ok = float(np.mean(y_arr[mask]))
        reliability += (nk / n) * (pk - ok) ** 2
        resolution += (nk / n) * (ok - y_bar) ** 2
    return {
        "reliability": float(reliability),
        "resolution": float(resolution),
        "uncertainty": float(uncertainty),
    }


def success_metrics(y: np.ndarray, p: np.ndarray, n_bins: int = 10) -> dict[str, float]:
    y_arr = np.asarray(y, dtype=float)
    p_arr = clip_proba(p)
    bins = np.minimum((p_arr * n_bins).astype(int), n_bins - 1)
    ece = sum(
        abs(float(np.mean(y_arr[bins == b])) - float(np.mean(p_arr[bins == b]))) * float(np.mean(bins == b))
        for b in np.unique(bins)
    )
    decomp = brier_decomposition(y_arr, p_arr, n_bins=n_bins)
    if 0.0 < np.mean(y_arr) < 1.0:
        slope = float(
            LogisticRegression(C=1e6, max_iter=1000).fit(to_logit(p_arr)[:, None], y_arr.astype(int)).coef_[0][0]
        )
        auc = float(roc_auc_score(y_arr, p_arr))
    else:
        slope, auc = float("nan"), float("nan")
    return {
        "brier": float(np.mean((y_arr - p_arr) ** 2)),
        "log_loss": float(-np.mean(y_arr * np.log(p_arr) + (1.0 - y_arr) * np.log(1.0 - p_arr))),
        "ece": float(ece),
        "reliability": decomp["reliability"],
        "resolution": decomp["resolution"],
        "uncertainty": decomp["uncertainty"],
        "calibration_in_the_large": float(np.mean(p_arr) - np.mean(y_arr)),
        "calibration_slope": slope,
        "auc": auc,
        "accuracy": float(np.mean((p_arr >= 0.5) == y_arr)),
    }


def fallback_eventual_success(p_initial: np.ndarray | float, q_fallback_given_fail: np.ndarray | float):
    """P(eventual success) = P(initial) + (1 - P(initial)) * P(fallback succeeds | initial failure)."""
    p_init = np.asarray(p_initial, dtype=float)
    q = np.asarray(q_fallback_given_fail, dtype=float)
    return p_init + (1.0 - p_init) * q

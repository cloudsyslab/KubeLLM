"""Lightweight sklearn-compatible Model 1 estimators for success probability and fallback rate."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression

from .calibration import CalibratedSuccessModel
from .features import FALLBACK_LLM


def build_success_estimator(model_type: str, c: float = 0.3, seed: int = 42):
    """Instantiate a lightweight Model 1 binary classifier."""
    if model_type == "lr":
        return LogisticRegression(C=c, max_iter=5000)
    if model_type == "rf_unweighted":
        return RandomForestClassifier(
            n_estimators=500,
            max_depth=6,
            min_samples_leaf=5,
            max_features="sqrt",
            class_weight=None,
            random_state=seed,
            n_jobs=1,
        )
    if model_type == "rf_balanced":
        return RandomForestClassifier(
            n_estimators=500,
            max_depth=6,
            min_samples_leaf=5,
            max_features="sqrt",
            class_weight="balanced_subsample",
            random_state=seed,
            n_jobs=1,
        )
    raise ValueError(f"Unknown success model_type={model_type!r}")


class EnsembleSuccessModel:
    """Simple average of calibrated Logistic Regression (steps PCA) and Random Forest (response features)."""

    def __init__(self, models: list[CalibratedSuccessModel]) -> None:
        self.models = models

    def fit(self, train_df: pd.DataFrame, group_col: str = "test_name") -> "EnsembleSuccessModel":
        for model in self.models:
            model.fit(train_df, group_col=group_col)
        return self

    def predict_proba(self, frame: pd.DataFrame) -> np.ndarray:
        preds = [model.predict_proba(frame) for model in self.models]
        return np.mean(preds, axis=0)


class FallbackRateEstimator:
    """Estimates P(fallback succeeds | initial model failed) strictly on training tasks.

    Pairs each failed run of an initial LLM with the fallback LLM's empirical pass rate
    on the same training task, shrunk toward the overall conditional fallback rate.
    """

    def __init__(self, fallback_llm: str = FALLBACK_LLM, prior_strength: float = 5.0) -> None:
        self.fallback_llm = fallback_llm
        self.prior_strength = prior_strength
        self.global_q_: float = 0.5
        self.per_llm_q_: dict[str, float] = {}

    def fit(self, full_train_df: pd.DataFrame) -> "FallbackRateEstimator":
        labeled = full_train_df[full_train_df["label_success"].notna()]
        fb = labeled[labeled["debug_model"] == self.fallback_llm]
        if fb.empty:
            self.global_q_ = float(labeled["label_success"].mean()) if len(labeled) else 0.5
            self.per_llm_q_ = {}
            return self
        fb_by_task = fb.groupby("test_name")["label_success"].mean()
        failed_init = labeled[
            (labeled["debug_model"] != self.fallback_llm) & (labeled["label_success"] == 0.0)
        ].copy()
        failed_init["fb_rate"] = failed_init["test_name"].map(fb_by_task)
        failed_init = failed_init.dropna(subset=["fb_rate"])
        if failed_init.empty:
            self.global_q_ = float(fb["label_success"].mean())
            self.per_llm_q_ = {}
            return self
        self.global_q_ = float(failed_init["fb_rate"].mean())
        self.per_llm_q_ = {}
        for llm, grp in failed_init.groupby("debug_model"):
            n = len(grp)
            s = float(grp["fb_rate"].sum())
            self.per_llm_q_[str(llm)] = (s + self.prior_strength * self.global_q_) / (n + self.prior_strength)
        return self

    def predict_q(self, debug_models: pd.Series | np.ndarray) -> np.ndarray:
        return np.array([self.per_llm_q_.get(str(m), self.global_q_) for m in debug_models], dtype=float)

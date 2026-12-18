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
    """Fallback inference requires recorded sequential attempts and is unavailable."""

    def __init__(self, fallback_llm: str = FALLBACK_LLM, prior_strength: float = 5.0) -> None:
        self.fallback_llm = fallback_llm
        self.prior_strength = prior_strength

    def fit(self, full_train_df: pd.DataFrame) -> "FallbackRateEstimator":
        raise ValueError("Sequential fallback outcomes are not available in this dataset")

    def predict_q(self, debug_models: pd.Series | np.ndarray) -> np.ndarray:
        raise ValueError("Sequential fallback outcomes are not available in this dataset")

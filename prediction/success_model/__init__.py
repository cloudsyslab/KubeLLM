"""Model 1: Calibrated pre-run success probability prediction and reusable feature extraction."""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "CALIBRATION_METHODS": (".calibration", "CALIBRATION_METHODS"),
    "CalibratedSuccessModel": (".calibration", "CalibratedSuccessModel"),
    "brier_decomposition": (".calibration", "brier_decomposition"),
    "fallback_eventual_success": (".calibration", "fallback_eventual_success"),
    "make_calibrator": (".calibration", "make_calibrator"),
    "success_metrics": (".calibration", "success_metrics"),
    "CRASH_POLICIES": (".features", "CRASH_POLICIES"),
    "DEFAULT_EMBEDDING_CACHE": (".features", "DEFAULT_EMBEDDING_CACHE"),
    "DEFAULT_EMBEDDING_MODEL": (".features", "DEFAULT_EMBEDDING_MODEL"),
    "FALLBACK_LLM": (".features", "FALLBACK_LLM"),
    "FEATURE_SETS": (".features", "FEATURE_SETS"),
    "OPEN_SOURCE_LLMS": (".features", "OPEN_SOURCE_LLMS"),
    "PreRunFeatureTransformer": (".features", "PreRunFeatureTransformer"),
    "RESPONSE_FEATURES": (".features", "RESPONSE_FEATURES"),
    "apply_crash_policy": (".features", "apply_crash_policy"),
    "build_embedding_cache": (".features", "build_embedding_cache"),
    "extract_recommended_steps": (".features", "extract_recommended_steps"),
    "load_dataset": (".features", "load_dataset"),
    "scenario_family": (".features", "scenario_family"),
    "text_key": (".features", "text_key"),
    "SuccessPredictor": (".infer", "SuccessPredictor"),
    "EnsembleSuccessModel": (".models", "EnsembleSuccessModel"),
    "FallbackRateEstimator": (".models", "FallbackRateEstimator"),
    "build_success_estimator": (".models", "build_success_estimator"),
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str) -> Any:
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = _EXPORTS[name]
    value = getattr(import_module(module_name, __name__), attr_name)
    globals()[name] = value
    return value

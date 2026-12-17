"""Train and serialize the calibrated Model 1 (success probability + fallback) artifact."""

from __future__ import annotations

import argparse
import json
import platform
from datetime import datetime, timezone
from pathlib import Path

import joblib
import sklearn

from .calibration import CALIBRATION_METHODS, CalibratedSuccessModel
from .features import (
    CRASH_POLICIES,
    DEFAULT_EMBEDDING_CACHE,
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_OLLAMA_URL,
    FEATURE_SETS,
    OPEN_SOURCE_LLMS,
    RESPONSE_FEATURES,
    ROOT,
    PreRunFeatureTransformer,
    load_dataset,
)
from .models import EnsembleSuccessModel, FallbackRateEstimator, build_success_estimator


def build_model1(
    model_name: str,
    feature_set: str,
    embedding_cols: list[str],
    calibration: str,
    pca_components: int,
    c_value: float,
    seed: int,
):
    if model_name == "ensemble_lr_rf":
        lr = CalibratedSuccessModel(
            PreRunFeatureTransformer("steps_pca", embedding_cols, pca_components, scale=True, random_state=seed),
            build_success_estimator("lr", c=c_value, seed=seed),
            calibration=calibration,
        )
        rf = CalibratedSuccessModel(
            PreRunFeatureTransformer("response", embedding_cols, pca_components, scale=True, random_state=seed),
            build_success_estimator("rf_unweighted", seed=seed),
            calibration=calibration,
        )
        return EnsembleSuccessModel([lr, rf])
    tf = PreRunFeatureTransformer(feature_set, embedding_cols, pca_components, scale=True, random_state=seed)
    est = build_success_estimator(model_name, c=c_value, seed=seed)
    return CalibratedSuccessModel(tf, est, calibration=calibration)


def train_artifacts(args: argparse.Namespace) -> dict:
    include_embeddings = args.success_features in ("steps_pca", "combined") or args.success_model == "ensemble_lr_rf"
    full_df, emb_cols = load_dataset(
        data_dir=args.data,
        embedding_cache=args.embedding_cache,
        crash_policy=args.crash_policy,
        include_embeddings=include_embeddings,
        build_cache=args.build_cache,
        embedding_model=args.embedding_model,
        ollama_url=args.ollama_url,
    )
    if args.population == "open_source_5":
        train_df = full_df[full_df["debug_model"].isin(OPEN_SOURCE_LLMS)].reset_index(drop=True)
    else:
        train_df = full_df.copy()

    success_df = train_df[train_df["label_success"].notna()].reset_index(drop=True)
    model1 = build_model1(
        args.success_model,
        args.success_features,
        emb_cols,
        args.calibration,
        args.pca_components,
        args.c_value,
        args.seed,
    )
    model1.fit(success_df, group_col="test_name")

    fallback = FallbackRateEstimator().fit(full_df)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {"model": model1, "fallback": fallback, "embedding_columns": emb_cols},
        args.output_dir / "model1_success.joblib",
    )

    metadata = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "python_version": platform.python_version(),
        "sklearn_version": sklearn.__version__,
        "population": args.population,
        "crash_policy": args.crash_policy,
        "success_training_runs": int(len(success_df)),
        "model1": {
            "model": args.success_model,
            "feature_set": args.success_features,
            "calibration": args.calibration,
            "pca_components": args.pca_components,
            "c_value": args.c_value,
            "fallback_global_q": round(fallback.global_q_, 4),
            "fallback_per_llm_q": {k: round(v, 4) for k, v in fallback.per_llm_q_.items()},
        },
        "response_features": RESPONSE_FEATURES,
        "embedding_dim": len(emb_cols),
    }
    (args.output_dir / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return metadata


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train KubeLLM Model 1 (calibrated success probability) artifacts.")
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--embedding-cache", type=Path, default=DEFAULT_EMBEDDING_CACHE)
    parser.add_argument("--embedding-model", default=DEFAULT_EMBEDDING_MODEL)
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL)
    parser.add_argument("--build-cache", action="store_true", help="Embed missing step texts via local Ollama.")
    parser.add_argument("--output-dir", type=Path, default=ROOT / ".local" / "success_model_artifacts")
    parser.add_argument("--population", choices=("open_source_5", "all_7"), default="open_source_5")
    parser.add_argument("--crash-policy", choices=CRASH_POLICIES, default="exclude")
    parser.add_argument(
        "--success-model",
        choices=("lr", "rf_unweighted", "rf_balanced", "ensemble_lr_rf"),
        default="rf_unweighted",
    )
    parser.add_argument("--success-features", choices=FEATURE_SETS, default="steps_pca")
    parser.add_argument("--calibration", choices=CALIBRATION_METHODS, default="platt")
    parser.add_argument("--pca-components", type=int, default=5)
    parser.add_argument("--c-value", type=float, default=0.3)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    metadata = train_artifacts(parse_args(argv))
    print(json.dumps(metadata, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Low-latency inference interface for Model 1 (calibrated success probability + fallback)."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from .calibration import fallback_eventual_success
from .features import DEFAULT_EMBEDDING_CACHE, OPEN_SOURCE_LLMS, ROOT, load_dataset


class SuccessPredictor:
    """Loads a serialized Model 1 bundle for fast pre-run success probability inference."""

    def __init__(self, bundle: dict, metadata: dict) -> None:
        self.model1 = bundle["model"]
        self.fallback = bundle["fallback"]
        self.embedding_columns: list[str] = list(bundle["embedding_columns"])
        self.metadata = metadata

    @classmethod
    def load(cls, artifact_dir: Path) -> "SuccessPredictor":
        bundle = joblib.load(artifact_dir / "model1_success.joblib")
        meta = json.loads((artifact_dir / "metadata.json").read_text(encoding="utf-8"))
        return cls(bundle, meta)

    def predict(self, features_df: pd.DataFrame) -> pd.DataFrame:
        p_init = self.model1.predict_proba(features_df)
        q_fb = self.fallback.predict_q(features_df["debug_model"])
        p_eventual = fallback_eventual_success(p_init, q_fb)
        return pd.DataFrame(
            {
                "debug_model": features_df["debug_model"].to_numpy(),
                "p_success": p_init,
                "q_fallback_given_fail": q_fb,
                "p_eventual_success": p_eventual,
            },
            index=features_df.index,
        )

    def predict_one(self, record: dict) -> dict:
        row = self.predict(pd.DataFrame([record])).iloc[0]
        return {k: (float(v) if isinstance(v, (np.floating, float)) else str(v)) for k, v in row.items()}


def benchmark_latency(predictor: SuccessPredictor, sample_df: pd.DataFrame, trials: int = 50) -> dict[str, float]:
    """Measure median and p95 inference latency for 1-candidate and 5-candidate routing calls."""
    single = sample_df.iloc[[0]]
    batch5 = sample_df.iloc[: min(5, len(sample_df))]
    predictor.predict(batch5)  # warm up

    t1 = []
    for _ in range(trials):
        start = time.perf_counter()
        predictor.predict(single)
        t1.append((time.perf_counter() - start) * 1000.0)

    t5 = []
    for _ in range(trials):
        start = time.perf_counter()
        predictor.predict(batch5)
        t5.append((time.perf_counter() - start) * 1000.0)

    return {
        "single_candidate_median_ms": round(float(np.median(t1)), 2),
        "single_candidate_p95_ms": round(float(np.percentile(t1, 95)), 2),
        "five_candidate_decision_median_ms": round(float(np.median(t5)), 2),
        "five_candidate_decision_p95_ms": round(float(np.percentile(t5, 95)), 2),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Model 1 inference and latency benchmark.")
    parser.add_argument("--artifacts", type=Path, default=ROOT / ".local" / "success_model_artifacts")
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--embedding-cache", type=Path, default=DEFAULT_EMBEDDING_CACHE)
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--trials", type=int, default=50)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    predictor = SuccessPredictor.load(args.artifacts)
    include_embeddings = bool(predictor.embedding_columns)
    frame, _ = load_dataset(
        args.data,
        args.embedding_cache,
        predictor.metadata.get("crash_policy", "exclude"),
        include_embeddings=include_embeddings,
    )
    sample = frame[frame["debug_model"].isin(OPEN_SOURCE_LLMS)].head(5)
    preds = predictor.predict(sample)
    print(preds.round(3).to_string(index=False))
    if args.benchmark:
        stats = benchmark_latency(predictor, sample, trials=args.trials)
        print("\nInference latency:", json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

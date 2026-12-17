"""Strict nested grouped cross-validation for Model 1 (success probability & calibration).

All preprocessing (median imputation, log1p, scaling, PCA), hyperparameter selection
(regularization C, PCA dimension), grouped out-of-fold post-hoc calibration (Platt,
Temperature, Isotonic), and conditional fallback-rate estimation are fitted strictly
inside each outer training split.

Usage:
    python3 -m prediction.success_model.evaluate --output-dir .local/success_model_eval
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from joblib import Parallel, delayed
from sklearn.model_selection import GroupKFold, LeaveOneGroupOut

from .calibration import (
    CALIBRATION_METHODS,
    clip_proba,
    fallback_eventual_success,
    make_calibrator,
    success_metrics,
)
from .features import (
    CRASH_POLICIES,
    DEFAULT_EMBEDDING_CACHE,
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_OLLAMA_URL,
    FALLBACK_LLM,
    OPEN_SOURCE_LLMS,
    ROOT,
    PreRunFeatureTransformer,
    load_dataset,
)
from .models import FallbackRateEstimator, build_success_estimator

POPULATIONS = {"open_source_5": OPEN_SOURCE_LLMS, "all_7": None}
SCHEMES = {"leave_one_task_out": "test_name", "leave_one_family_out": "family"}
LR_CS = (0.03, 0.3, 3.0)
PCA_DIMS = (5, 10)

MODEL1_SPECS = [
    ("lr_response", "lr", "response", LR_CS, (5,)),
    ("lr_steps_pca", "lr", "steps_pca", LR_CS, PCA_DIMS),
    ("lr_combined", "lr", "combined", LR_CS, PCA_DIMS),
    ("rf_balanced_response", "rf_balanced", "response", (0.3,), (5,)),
    ("rf_unweighted_response", "rf_unweighted", "response", (0.3,), (5,)),
    ("rf_balanced_steps_pca", "rf_balanced", "steps_pca", (0.3,), PCA_DIMS),
    ("rf_unweighted_steps_pca", "rf_unweighted", "steps_pca", (0.3,), PCA_DIMS),
    ("rf_unweighted_combined", "rf_unweighted", "combined", (0.3,), PCA_DIMS),
]


def _fit_predict_binary(
    model_type: str,
    feature_set: str,
    emb_cols: list[str],
    pca_k: int,
    c_val: float,
    train_df: pd.DataFrame,
    test_df: pd.DataFrame,
    seed: int,
) -> np.ndarray:
    y = train_df["label_success"].astype(int).to_numpy()
    if len(np.unique(y)) < 2:
        return clip_proba(np.full(len(test_df), float(np.mean(y))))
    tf = PreRunFeatureTransformer(feature_set, emb_cols, pca_components=pca_k, scale=True, random_state=seed)
    x_tr = tf.fit_transform(train_df)
    x_te = tf.transform(test_df)
    est = build_success_estimator(model_type, c=c_val, seed=seed).fit(x_tr, y)
    return clip_proba(est.predict_proba(x_te)[:, list(est.classes_).index(1)])


def _run_model1_fold(task: dict, frame: pd.DataFrame, emb_cols: list[str], seed: int) -> pd.DataFrame:
    train = frame.iloc[task["train_idx"]].reset_index(drop=True)
    test = frame.iloc[task["test_idx"]].reset_index(drop=True)
    test_rows = frame.index[task["test_idx"]].to_numpy()
    group_col = task["group_column"]
    y_train = train["label_success"].astype(int).to_numpy()
    y_test = test["label_success"].astype(int).to_numpy()

    inner_splits = list(
        GroupKFold(n_splits=min(5, int(train[group_col].nunique()))).split(train, groups=train[group_col])
    )

    records: list[pd.DataFrame] = []
    meta_cols = {
        **task["meta"],
        "row": test_rows,
        "debug_model": test["debug_model"].to_numpy(),
        "test_name": test["test_name"].to_numpy(),
        "family": test["family"].to_numpy(),
        "actual": y_test.astype(float),
    }

    # Baseline: per-LLM training success rate
    rates = train.groupby("debug_model")["label_success"].mean()
    p_base = clip_proba(test["debug_model"].map(rates).fillna(float(np.mean(y_train))).to_numpy())
    records.append(pd.DataFrame({**meta_cols, "model": "llm_success_rate", "calibration": "none", "predicted": p_base}))

    # Evaluate each LR / RF spec with inner grouped CV selection + inner OOF calibration
    saved_preds: dict[tuple[str, str], np.ndarray] = {}
    for name, model_type, feature_set, c_grid, pca_grid in MODEL1_SPECS:
        best_brier = np.inf
        best_cfg = (c_grid[0], pca_grid[0])
        best_oof = None
        for c_val in c_grid:
            for pca_k in pca_grid:
                oof = np.full(len(train), np.nan, dtype=float)
                for itr, iva in inner_splits:
                    oof[iva] = _fit_predict_binary(
                        model_type, feature_set, emb_cols, pca_k, c_val, train.iloc[itr], train.iloc[iva], seed
                    )
                score = float(np.mean((y_train - oof) ** 2))
                if score < best_brier:
                    best_brier = score
                    best_cfg = (c_val, pca_k)
                    best_oof = oof

        raw_test = _fit_predict_binary(
            model_type, feature_set, emb_cols, best_cfg[1], best_cfg[0], train, test, seed
        )
        assert best_oof is not None
        for cal in CALIBRATION_METHODS:
            calibrator = make_calibrator(cal).fit(best_oof, y_train)
            p_cal = calibrator.transform(raw_test)
            saved_preds[(name, cal)] = p_cal
            records.append(pd.DataFrame({**meta_cols, "model": name, "calibration": cal, "predicted": p_cal}))

    # Lightweight LR + RF ensemble (same calibration applied to both members)
    for cal in CALIBRATION_METHODS:
        p_ens = clip_proba(0.5 * (saved_preds[("lr_steps_pca", cal)] + saved_preds[("rf_unweighted_response", cal)]))
        records.append(pd.DataFrame({**meta_cols, "model": "ensemble_lr_rf", "calibration": cal, "predicted": p_ens}))

    return pd.concat(records, ignore_index=True)


def compute_noise_floors(df_by_policy: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for policy, frame in df_by_policy.items():
        labeled = frame[frame["label_success"].notna()]
        for pop_name, llms in POPULATIONS.items():
            sub = labeled[labeled["debug_model"].isin(llms)] if llms else labeled
            grp = sub.groupby(["test_name", "debug_model"])["label_success"]
            cell = grp.agg(["mean", "count"])
            weights = cell["count"] / cell["count"].sum()
            hard_floor = float(
                (cell["mean"] * (1.0 - cell["mean"]) * cell["count"] / (cell["count"] - 1))
                .where(cell["count"] > 1, 0.0)
                .mul(weights)
                .sum()
            )
            n = grp.transform("count")
            s = grp.transform("sum")
            llm_rate = sub.groupby("debug_model")["label_success"].transform("mean")
            loo = clip_proba(((s - sub["label_success"]) + llm_rate) / ((n - 1) + 1))
            rows.append(
                {
                    "crash_policy": policy,
                    "population": pop_name,
                    "runs": int(len(sub)),
                    "cells": int(len(cell)),
                    "mixed_cell_share": float(((cell["mean"] > 0) & (cell["mean"] < 1)).mean()),
                    "hard_brier_floor": hard_floor,
                    "same_task_loo_brier": float(np.mean((sub["label_success"] - loo) ** 2)),
                }
            )
    return pd.DataFrame(rows)


def evaluate_fallback_eventual_success(
    m1_preds: pd.DataFrame, df_by_policy: dict[str, pd.DataFrame]
) -> pd.DataFrame:
    """Evaluate predicted vs empirical eventual success under ``gpt-6-luna`` fallback (open_source_5, LOTO)."""
    rows = []
    for policy, full_df in df_by_policy.items():
        labeled = full_df[full_df["label_success"].notna()].reset_index(drop=True)
        fb_by_task_iter = (
            labeled[labeled["debug_model"] == FALLBACK_LLM]
            .set_index(["test_name", "iteration_index"])["label_success"]
        )
        fb_by_task = labeled[labeled["debug_model"] == FALLBACK_LLM].groupby("test_name")["label_success"].mean()

        q_map: dict[tuple[str, str], float] = {}
        for held_task in labeled["test_name"].unique():
            est = FallbackRateEstimator(fallback_llm=FALLBACK_LLM).fit(labeled[labeled["test_name"] != held_task])
            for llm in OPEN_SOURCE_LLMS:
                q_map[(held_task, llm)] = float(est.predict_q(np.array([llm]))[0])

        sub = m1_preds[
            (m1_preds["crash_policy"] == policy)
            & (m1_preds["population"] == "open_source_5")
            & (m1_preds["scheme"] == "leave_one_task_out")
        ].copy()
        iter_map = full_df["iteration_index"]
        sub["iteration_index"] = sub["row"].map(iter_map)
        fb_actual = [
            fb_by_task_iter.get((t, it), fb_by_task.get(t, np.nan))
            for t, it in zip(sub["test_name"], sub["iteration_index"])
        ]
        sub["fb_actual"] = fb_actual
        sub = sub.dropna(subset=["fb_actual"])
        sub["eventual_actual"] = np.where(sub["actual"] == 1.0, 1.0, sub["fb_actual"])
        sub["q_hat"] = [q_map[(t, m)] for t, m in zip(sub["test_name"], sub["debug_model"])]
        sub["p_eventual"] = fallback_eventual_success(sub["predicted"], sub["q_hat"])

        for (model, cal), grp in sub.groupby(["model", "calibration"], sort=False):
            m = success_metrics(grp["eventual_actual"].to_numpy(), grp["p_eventual"].to_numpy())
            rows.append(
                {
                    "crash_policy": policy,
                    "model": model,
                    "calibration": cal,
                    "runs": int(len(grp)),
                    "eventual_brier": m["brier"],
                    "eventual_log_loss": m["log_loss"],
                    "eventual_ece": m["ece"],
                    "eventual_mean_bias": m["calibration_in_the_large"],
                    "observed_eventual_rate": float(grp["eventual_actual"].mean()),
                }
            )
    return pd.DataFrame(rows)


def summarize_model1(preds: pd.DataFrame, replicates: int, seed: int) -> pd.DataFrame:
    rows = []
    rng = np.random.default_rng(seed)
    group_cols = ["crash_policy", "population", "scheme"]
    for key, cell in preds.groupby(group_cols, sort=False):
        cell = cell.copy()
        cell["tag"] = cell["model"] + "|" + cell["calibration"]
        wide = cell.pivot_table(index=["row", "test_name"], columns="tag", values="predicted").reset_index()
        actual = cell.drop_duplicates("row").set_index("row")["actual"].reindex(wide["row"]).to_numpy()
        task_groups = [np.flatnonzero(wide["test_name"].to_numpy() == t) for t in wide["test_name"].unique()]
        draws = rng.integers(0, len(task_groups), size=(replicates, len(task_groups)))
        samples = [np.concatenate([task_groups[g] for g in d]) for d in draws]

        ref_tag = "rf_balanced_response|none"
        ref_p = wide[ref_tag].to_numpy()
        ref_brier = float(np.mean((actual - ref_p) ** 2))
        ref_boot_brier = np.array([float(np.mean((actual[s] - ref_p[s]) ** 2)) for s in samples])

        for tag in sorted(wide.columns.drop(["row", "test_name"])):
            model, cal = tag.split("|", 1)
            p = wide[tag].to_numpy()
            point = success_metrics(actual, p)
            boot_brier = np.array([float(np.mean((actual[s] - p[s]) ** 2)) for s in samples])
            b_lo, b_hi = np.percentile(boot_brier, [2.5, 97.5])
            row = {
                **dict(zip(group_cols, key)),
                "model": model,
                "calibration": cal,
                "runs": int(len(actual)),
                **point,
                "brier_ci_low": float(b_lo),
                "brier_ci_high": float(b_hi),
            }
            if tag != ref_tag:
                diff = boot_brier - ref_boot_brier
                d_lo, d_hi = np.percentile(diff, [2.5, 97.5])
                row.update(
                    {
                        "delta_brier_vs_rf_bal": float(point["brier"] - ref_brier),
                        "delta_brier_ci_low": float(d_lo),
                        "delta_brier_ci_high": float(d_hi),
                        "sig_vs_rf_bal": bool(d_hi < 0.0 or d_lo > 0.0),
                    }
                )
            else:
                row.update(
                    {
                        "delta_brier_vs_rf_bal": 0.0,
                        "delta_brier_ci_low": np.nan,
                        "delta_brier_ci_high": np.nan,
                        "sig_vs_rf_bal": False,
                    }
                )
            rows.append(row)
    return pd.DataFrame(rows)


def plot_reliability(m1_preds: pd.DataFrame, out_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    curves = [
        ("rf_balanced_response", "none", "RF balanced (baseline, uncal.)"),
        ("rf_unweighted_response", "none", "RF unweighted (uncal.)"),
        ("rf_unweighted_steps_pca", "platt", "RF unweighted + steps PCA (Platt)"),
        ("rf_balanced_steps_pca", "temperature", "RF balanced + steps PCA (Temp.)"),
        ("lr_steps_pca", "platt", "LR + steps PCA (Platt)"),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.8), sharey=True)
    for ax, pop in zip(axes, ("open_source_5", "all_7")):
        sub = m1_preds[
            (m1_preds["crash_policy"] == "exclude")
            & (m1_preds["population"] == pop)
            & (m1_preds["scheme"] == "leave_one_task_out")
        ]
        ax.plot([0, 1], [0, 1], "k--", lw=1, label="Perfect calibration")
        for model, cal, label in curves:
            g = sub[(sub["model"] == model) & (sub["calibration"] == cal)]
            bins = np.minimum((g["predicted"].clip(0, 1) * 10).astype(int), 9)
            tab = g.groupby(bins).agg(p=("predicted", "mean"), y=("actual", "mean"), n=("actual", "size"))
            tab = tab[tab["n"] >= 5]
            ax.plot(tab["p"], tab["y"], marker="o", label=label)
        ax.set_title(f"{pop} (LOTO-CV, crashes excluded)")
        ax.set_xlabel("Mean predicted success probability")
        ax.grid(alpha=0.3)
    axes[0].set_ylabel("Observed success rate")
    axes[1].legend(fontsize=8, loc="upper left")
    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def write_report(
    out_dir: Path,
    m1_metrics: pd.DataFrame,
    noise_floors: pd.DataFrame,
    fallback_df: pd.DataFrame,
) -> None:
    lines = [
        "# KubeLLM Model 1 (Success Probability & Calibration) — Strict Nested Evaluation Report",
        "",
        "Every imputer, scaler, PCA projection, hyperparameter (`C`, PCA dim), post-hoc calibrator "
        "(Platt, Temperature, Isotonic), and conditional fallback rate was fitted strictly inside "
        "each outer training split.",
        "",
        "## 1. Empirical Brier Noise Floors (Irreducible Repeat-Run Ceiling)",
        "",
        noise_floors.round(3).to_markdown(index=False),
        "",
        "## 2. Calibration Study (Leave-One-Task-Out, `open_source_5`, `exclude`)",
        "",
    ]
    cal_view = m1_metrics[
        (m1_metrics["crash_policy"] == "exclude")
        & (m1_metrics["population"] == "open_source_5")
        & (m1_metrics["scheme"] == "leave_one_task_out")
    ][
        [
            "model",
            "calibration",
            "brier",
            "reliability",
            "resolution",
            "log_loss",
            "ece",
            "calibration_in_the_large",
            "calibration_slope",
            "auc",
            "delta_brier_vs_rf_bal",
            "sig_vs_rf_bal",
        ]
    ]
    lines += [cal_view.sort_values("brier").round(3).to_markdown(index=False), ""]

    lines += ["## 3. Best Calibration per Model (All Populations & Crash Policies, LOTO)", ""]
    best_m1 = (
        m1_metrics[m1_metrics["scheme"] == "leave_one_task_out"]
        .sort_values("brier")
        .groupby(["crash_policy", "population", "model"], as_index=False)
        .first()
        .sort_values(["crash_policy", "population", "brier"])
    )
    lines += [
        best_m1[
            [
                "crash_policy",
                "population",
                "model",
                "calibration",
                "brier",
                "brier_ci_low",
                "brier_ci_high",
                "log_loss",
                "ece",
                "calibration_in_the_large",
                "auc",
                "delta_brier_vs_rf_bal",
                "sig_vs_rf_bal",
            ]
        ]
        .round(3)
        .to_markdown(index=False),
        "",
        "## 4. Eventual Success Calibration with `gpt-6-luna` Fallback (`open_source_5`, LOTO)",
        "",
        fallback_df.sort_values(["crash_policy", "eventual_brier"])
        .groupby("crash_policy")
        .head(8)
        .round(3)
        .to_markdown(index=False),
        "",
        "![Model 1 Reliability](model1_reliability.png)",
        "",
    ]
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Strict nested evaluation for KubeLLM Model 1 (success probability).")
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--embedding-cache", type=Path, default=DEFAULT_EMBEDDING_CACHE)
    parser.add_argument("--embedding-model", default=DEFAULT_EMBEDDING_MODEL)
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL)
    parser.add_argument("--build-cache", action="store_true", help="Embed missing step texts via local Ollama.")
    parser.add_argument("--output-dir", type=Path, default=ROOT / ".local" / "success_model_eval")
    parser.add_argument("--bootstrap-replicates", type=int, default=1000)
    parser.add_argument("--jobs", type=int, default=16)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    df_by_policy: dict[str, pd.DataFrame] = {}
    emb_cols: list[str] = []
    for idx, policy in enumerate(CRASH_POLICIES):
        frame, emb_cols = load_dataset(
            data_dir=args.data,
            embedding_cache=args.embedding_cache,
            crash_policy=policy,
            include_embeddings=True,
            build_cache=(args.build_cache and idx == 0),
            embedding_model=args.embedding_model,
            ollama_url=args.ollama_url,
        )
        df_by_policy[policy] = frame

    m1_tasks = []
    for policy, frame in df_by_policy.items():
        labeled = frame[frame["label_success"].notna()]
        for pop_name, llms in POPULATIONS.items():
            sub_idx = labeled.index[labeled["debug_model"].isin(llms)] if llms else labeled.index
            sub = frame.loc[sub_idx]
            for scheme, group_col in SCHEMES.items():
                for fold, (tr, te) in enumerate(LeaveOneGroupOut().split(sub, groups=sub[group_col])):
                    m1_tasks.append(
                        {
                            "policy": policy,
                            "group_column": group_col,
                            "train_idx": sub_idx[tr],
                            "test_idx": sub_idx[te],
                            "meta": {"crash_policy": policy, "population": pop_name, "scheme": scheme, "fold": fold},
                        }
                    )

    print(f"Running Model 1 nested evaluation ({len(m1_tasks)} outer folds)...", flush=True)
    m1_parts = Parallel(n_jobs=args.jobs)(
        delayed(_run_model1_fold)(t, df_by_policy[t["policy"]], emb_cols, args.seed) for t in m1_tasks
    )
    m1_preds = pd.concat(m1_parts, ignore_index=True)
    m1_metrics = summarize_model1(m1_preds, args.bootstrap_replicates, args.seed)
    noise_floors = compute_noise_floors(df_by_policy)
    fallback_df = evaluate_fallback_eventual_success(m1_preds, df_by_policy)

    m1_preds.to_csv(args.output_dir / "model1_predictions.csv", index=False)
    m1_metrics.to_csv(args.output_dir / "model1_metrics.csv", index=False)
    noise_floors.to_csv(args.output_dir / "model1_noise_floors.csv", index=False)
    fallback_df.to_csv(args.output_dir / "model1_fallback_calibration.csv", index=False)

    plot_reliability(m1_preds, args.output_dir / "model1_reliability.png")
    write_report(args.output_dir / "report.md", m1_metrics, noise_floors, fallback_df)
    print(f"Saved Model 1 evaluation outputs to {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

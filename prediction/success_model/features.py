"""Self-contained dataset loading, pre-run feature extraction, step embeddings, and crash policies.

All extracted inputs are strictly pre-run: they come only from the Knowledge Agent's
recommended-steps response (available before the debug LLM executes) and the candidate
debug LLM identity. Post-run quantities (tokens, costs, verification reports, and debug
outcomes) are never included as model features.

CLI helper to build or refresh the local Ollama step-embedding cache:
    python3 -m prediction.success_model.features --build-cache
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.request
import warnings
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.decomposition import PCA
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / "data_analysis")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from analyze import parse as parse_benchmark_runs  # noqa: E402
from prediction.feature_extraction import (  # noqa: E402
    extract_features,
    extract_logged_knowledge_response,
)


def _parse_validated_runs(data_dir: Path) -> pd.DataFrame:
    """Surface parser findings and reject conflicting Ground Truth records.

    Parser findings contain absolute paths and free-form details. Summarize
    their severity and code only, so diagnostic output does not expose those
    paths or include raw artifact contents.
    """
    records, findings = parse_benchmark_runs(data_dir.resolve())
    if findings.empty:
        return records
    conflicts = {"ground_truth_outcome_mismatch", "ground_truth_log_outcome_mismatch",
                 "ground_truth_test_mismatch", "test_name_path_mismatch",
                 "effective_config_test_mismatch"}
    conflict_rows = findings[findings["code"].isin(conflicts)]
    if not conflict_rows.empty:
        counts = conflict_rows["code"].value_counts().sort_index()
        summary = ", ".join(f"{code}={count}" for code, count in counts.items())
        raise ValueError(
            "Conflicting Ground Truth outcomes in benchmark records "
            f"({summary}). Inspect the benchmark parser's validation report "
            "before training, evaluation, or embedding cache generation."
        )
    counts = findings.groupby(["severity", "code"], dropna=False).size()
    summary = ", ".join(
        f"{severity}/{code}={count}"
        for (severity, code), count in counts.items()
        if re.fullmatch(r"[a-z_]+", str(severity)) and re.fullmatch(r"[a-z_]+", str(code))
    )
    warnings.warn(
        "Benchmark parser reported validation findings "
        f"({summary or 'details unavailable'}). Inspect its validation report "
        "before interpreting results.",
        UserWarning,
        stacklevel=2,
    )
    return records

OPEN_SOURCE_LLMS = (
    "glm-4.7-flash:latest",
    "muse-glimmer:30b",
    "nemotron-cascade-2:30b",
    "oss-20b",
    "qwen3.8:27b",
)
FALLBACK_LLM = "gpt-6-luna"

# Pre-run numeric features extracted from the Knowledge Agent response.
RESPONSE_FEATURES = [
    "response_length",
    "response_word_count",
    "num_code_blocks",
    "num_step_lines",
    "num_command_keywords",
    "num_sentence_tokens",
    "contains_verify",
    "contains_wait",
    "contains_logs",
    "contains_apply",
    "contains_sed",
    "contains_env",
    "contains_selector",
    "contains_probe",
    "contains_docker_build",
]

CRASH_POLICIES = ("exclude",)
FEATURE_SETS = ("llm_only", "response", "steps_pca", "combined")

DEFAULT_EMBEDDING_MODEL = "mxbai-embed-large"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_EMBEDDING_CACHE = (
    ROOT / ".local" / "success_round2_embeddings" / "mxbai" / "embeddings_mxbai_embed_large.joblib"
)

STEPS_MARKER = "Perform the actions suggested here:"
STEPS_END = "The relevant configuration file is located in this path:"
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

# Longest-prefix-first so e.g. readiness_missing_dependency groups with readiness.
FAMILIES = (
    "selector_env_variable",
    "incorrect_selector",
    "environment_variable",
    "resource_limits",
    "missing_dependency",
    "wrong_interface",
    "liveness_probe",
    "port_mismatch",
    "readiness",
    "wrong_port",
)


def scenario_family(test_case: str) -> str:
    """Map a KubeLLM scenario name to its broader fault family."""
    return next((family for family in FAMILIES if test_case.startswith(family)), test_case)


def iteration_index(label: str) -> int:
    """Parse the numeric iteration index from labels such as 'iter1' or 'iter_3'."""
    match = re.search(r"(\d+)\D*$", str(label))
    if not match:
        raise ValueError(f"Iteration label without a number: {label!r}")
    return int(match.group(1))


def text_key(text: str) -> str:
    """Stable SHA-256 cache key for a recommended-steps string."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def extract_recommended_steps(log_path: Path) -> str | None:
    """Return the first recommended-steps block handed to the debug agent, without log indentation."""
    if not log_path.exists():
        return None
    lines: list[str] | None = None
    with log_path.open(encoding="utf-8", errors="replace") as log:
        for raw in log:
            line = ANSI_RE.sub("", raw).rstrip()
            if lines is None:
                if STEPS_MARKER in line:
                    lines = [line.split(STEPS_MARKER, 1)[1].strip()]
                continue
            # Continuation lines are indented; a new log record starts at column 0.
            if line and not line[0].isspace():
                break
            if STEPS_END in line:
                break
            lines.append(line.strip())
    return None if lines is None else "\n".join(lines).strip()


def extract_response_features(case_dir: Path) -> dict[str, float]:
    """Extract the 15 pre-run Knowledge Agent response features, or NaN when unavailable."""
    try:
        response = extract_logged_knowledge_response(
            (case_dir / "stdout.log").read_text(encoding="utf-8", errors="replace")
        )
    except (OSError, ValueError):
        return {name: np.nan for name in RESPONSE_FEATURES}
    feats = extract_features(response)
    return {name: float(feats.get(name, np.nan)) for name in RESPONSE_FEATURES}


def _read_error_messages(frame: pd.DataFrame) -> pd.Series:
    messages = []
    for source in frame["source_directory"]:
        summary = json.loads((Path(source) / "summary.json").read_text(encoding="utf-8"))
        messages.append(summary.get("error_message") or "")
    return pd.Series(messages, index=frame.index, dtype="object")


def ollama_embed(
    texts: list[str],
    model: str = DEFAULT_EMBEDDING_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    prefix: str = "",
    batch_size: int = 32,
) -> np.ndarray:
    """Embed texts using a local Ollama server's ``/api/embed`` endpoint."""
    vectors: list[list[float]] = []
    url = f"{ollama_url.rstrip('/')}/api/embed"
    for start in range(0, len(texts), batch_size):
        batch = [prefix + t for t in texts[start : start + batch_size]]
        body = json.dumps({"model": model, "input": batch}).encode("utf-8")
        request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=300) as response:
            payload = json.load(response)
            vectors.extend(payload["embeddings"])
    return np.asarray(vectors, dtype=np.float32)


def _load_or_update_embeddings(
    cache_path: Path,
    texts: pd.Series,
    prefix: str = "step_emb",
    build_cache: bool = False,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    embed_prefix: str = "",
) -> pd.DataFrame:
    cache: dict[str, np.ndarray] = joblib.load(cache_path) if cache_path.exists() else {}
    keys = texts.map(lambda text: text_key(text) if isinstance(text, str) and text.strip() else None)
    missing = sorted({key for key in keys.dropna() if key not in cache})
    if missing:
        if not build_cache:
            hint = (
                f"{len(missing)} step texts missing from embedding cache {cache_path}. "
                f"Generate the cache with: python3 -m prediction.success_model.features --build-cache"
            )
            raise FileNotFoundError(hint) if not cache_path.exists() else ValueError(hint)
        by_key = {k: t for k, t in zip(keys, texts) if k in set(missing)}
        print(f"Embedding {len(missing)} unique step texts with {embedding_model} via {ollama_url}...", flush=True)
        vectors = ollama_embed(
            [by_key[k] for k in missing],
            model=embedding_model,
            ollama_url=ollama_url,
            prefix=embed_prefix,
        )
        for key, vec in zip(missing, vectors):
            cache[key] = vec
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(cache, cache_path)

    if not cache:
        raise ValueError(f"Embedding cache at {cache_path} is empty")
    dim = len(next(iter(cache.values())))
    rows = np.vstack([cache[key] if key is not None else np.full(dim, np.nan, dtype=np.float32) for key in keys])
    return pd.DataFrame(rows, index=texts.index, columns=[f"{prefix}_{i}" for i in range(dim)])


def build_embedding_cache(
    data_dir: Path = ROOT / "data",
    cache_path: Path = DEFAULT_EMBEDDING_CACHE,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    embed_prefix: str = "",
) -> Path:
    """Populate or refresh the SHA-256 keyed step-embedding cache for all runs in ``data_dir``."""
    records = _parse_validated_runs(data_dir)
    steps = pd.Series(
        [extract_recommended_steps(Path(src) / "stdout.log") for src in records["source_directory"]],
        index=records.index,
    )
    _load_or_update_embeddings(
        cache_path=cache_path,
        texts=steps,
        build_cache=True,
        embedding_model=embedding_model,
        ollama_url=ollama_url,
        embed_prefix=embed_prefix,
    )
    return cache_path


def apply_crash_policy(frame: pd.DataFrame, crash_policy: str) -> pd.DataFrame:
    """Attach ``label_success``, ``error_text_mentions_server_500``, and ``error_text_mentions_timeout_or_tool_parse``.

    Only known Ground Truth outcomes are labeled. Error text is a diagnostic
    signal, not evidence of task success or failure.
    """
    if crash_policy not in CRASH_POLICIES:
        raise ValueError(f"Unknown crash_policy={crash_policy!r}; expected one of {CRASH_POLICIES}")
    out = frame.copy()
    labels = out["ground_truth_passed"].map({True: 1.0, False: 0.0})
    errors = out["error_message"].fillna("")
    server_error = errors.str.contains("status code: 500", regex=False)
    out["error_text_mentions_server_500"] = labels.isna() & server_error
    out["error_text_mentions_timeout_or_tool_parse"] = labels.isna() & errors.str.contains(
        "error parsing tool call|timed out|timeout", case=False, regex=True
    )
    out["label_success"] = labels
    return out


def load_dataset(
    data_dir: Path = ROOT / "data",
    embedding_cache: Path = DEFAULT_EMBEDDING_CACHE,
    crash_policy: str = "exclude",
    include_embeddings: bool = True,
    build_cache: bool = False,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
) -> tuple[pd.DataFrame, list[str]]:
    """Load canonical KubeLLM runs with pre-run response features, step embeddings, durations, and outcomes.

    Returns ``(frame, embedding_columns)`` where each row includes:
    - Identifiers: ``configuration``, ``iteration``, ``iteration_index``, ``test_name``, ``family``, ``debug_model``
    - Outcomes / targets: ``status``, ``ground_truth_passed``, ``label_success``, ``debug_s``, ``duration_s``
    - Pre-run inputs: the 15 ``RESPONSE_FEATURES``, ``steps_text``, and (when ``include_embeddings=True``)
      the ``step_emb_*`` columns from ``mxbai-embed-large``.
    """
    records = _parse_validated_runs(data_dir)
    keep_cols = [
        "configuration",
        "iteration",
        "test_case",
        "debug_model",
        "status",
        "ground_truth_passed",
        "source_directory",
        "debug_duration_s",
        "duration_s",
        "verification_duration_s",
    ]
    frame = records[[c for c in keep_cols if c in records.columns]].copy().reset_index(drop=True)
    frame["test_name"] = frame["test_case"]
    frame["family"] = frame["test_name"].map(scenario_family)
    frame["iteration_index"] = frame["iteration"].map(iteration_index)
    frame["debug_s"] = pd.to_numeric(frame["debug_duration_s"], errors="coerce")
    frame["error_message"] = _read_error_messages(frame)

    resp = pd.DataFrame(
        [extract_response_features(Path(src)) for src in frame["source_directory"]],
        index=frame.index,
    )
    frame = frame.join(resp)

    steps_text = pd.Series(
        [extract_recommended_steps(Path(src) / "stdout.log") for src in frame["source_directory"]],
        index=frame.index,
    )
    frame["steps_text"] = steps_text

    emb_cols: list[str] = []
    if include_embeddings:
        emb = _load_or_update_embeddings(
            cache_path=embedding_cache,
            texts=steps_text,
            prefix="step_emb",
            build_cache=build_cache,
            embedding_model=embedding_model,
            ollama_url=ollama_url,
        )
        frame = frame.join(emb)
        emb_cols = list(emb.columns)

    frame = apply_crash_policy(frame, crash_policy)
    return frame.reset_index(drop=True), emb_cols


class PreRunFeatureTransformer:
    """Leakage-safe pre-run feature pipeline fitted on training rows only.

    Feature sets:
    - ``llm_only``: one-hot candidate LLM identity
    - ``response``: log1p + median-imputed + standardized 15 pre-run response features + LLM one-hot
    - ``steps_pca``: median-imputed + PCA + standardized step embeddings + LLM one-hot
    - ``combined``: ``response`` + ``steps_pca`` + LLM one-hot
    """

    def __init__(
        self,
        feature_set: str = "steps_pca",
        embedding_columns: list[str] | None = None,
        pca_components: int = 5,
        scale: bool = True,
        random_state: int = 0,
    ) -> None:
        if feature_set not in FEATURE_SETS:
            raise ValueError(f"Unknown feature_set={feature_set!r}; expected one of {FEATURE_SETS}")
        self.feature_set = feature_set
        self.embedding_columns = list(embedding_columns) if embedding_columns else []
        self.pca_components = pca_components
        self.scale = scale
        self.random_state = random_state

        self.llms_: np.ndarray | None = None
        self.resp_imputer_: SimpleImputer | None = None
        self.resp_scaler_: StandardScaler | None = None
        self.emb_imputer_: SimpleImputer | None = None
        self.emb_pca_: PCA | None = None
        self.emb_scaler_: StandardScaler | None = None

    @staticmethod
    def _response_values(frame: pd.DataFrame) -> np.ndarray:
        raw = frame[RESPONSE_FEATURES].astype(float).clip(lower=0.0)
        return np.log1p(raw.to_numpy(dtype=float))

    def fit(self, frame: pd.DataFrame) -> "PreRunFeatureTransformer":
        self.llms_ = np.array(sorted(frame["debug_model"].astype(str).unique()))
        if self.feature_set in ("response", "combined"):
            vals = self._response_values(frame)
            self.resp_imputer_ = SimpleImputer(strategy="median", keep_empty_features=True).fit(vals)
            imp = self.resp_imputer_.transform(vals)
            if self.scale:
                self.resp_scaler_ = StandardScaler().fit(imp)
        if self.feature_set in ("steps_pca", "combined"):
            if not self.embedding_columns:
                raise ValueError("embedding_columns must be provided when using steps_pca or combined features")
            emb = frame[self.embedding_columns].to_numpy(dtype=float)
            self.emb_imputer_ = SimpleImputer(strategy="median", keep_empty_features=True).fit(emb)
            imp = self.emb_imputer_.transform(emb)
            k = min(self.pca_components, imp.shape[0] - 1, imp.shape[1])
            self.emb_pca_ = PCA(n_components=max(1, k), random_state=self.random_state).fit(imp)
            proj = self.emb_pca_.transform(imp)
            if self.scale:
                self.emb_scaler_ = StandardScaler().fit(proj)
        return self

    def transform(self, frame: pd.DataFrame) -> np.ndarray:
        if self.llms_ is None:
            raise RuntimeError("PreRunFeatureTransformer must be fitted before transform")
        candidates = frame["debug_model"].astype(str).to_numpy()
        unknown = set(candidates) - set(self.llms_)
        if unknown:
            raise ValueError("Model candidates absent from training: " + ", ".join(sorted(unknown)))
        llm_oh = (candidates[:, None] == self.llms_).astype(float)
        blocks: list[np.ndarray] = []
        if self.feature_set in ("response", "combined"):
            assert self.resp_imputer_ is not None
            x = self.resp_imputer_.transform(self._response_values(frame))
            if self.scale and self.resp_scaler_ is not None:
                x = self.resp_scaler_.transform(x)
            blocks.append(x)
        if self.feature_set in ("steps_pca", "combined"):
            assert self.emb_imputer_ is not None and self.emb_pca_ is not None
            x = self.emb_pca_.transform(
                self.emb_imputer_.transform(frame[self.embedding_columns].to_numpy(dtype=float))
            )
            if self.scale and self.emb_scaler_ is not None:
                x = self.emb_scaler_.transform(x)
            blocks.append(x)
        blocks.append(llm_oh)
        return np.hstack(blocks)

    def fit_transform(self, frame: pd.DataFrame) -> np.ndarray:
        return self.fit(frame).transform(frame)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build or inspect KubeLLM pre-run features and step embeddings.")
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--embedding-cache", type=Path, default=DEFAULT_EMBEDDING_CACHE)
    parser.add_argument("--embedding-model", default=DEFAULT_EMBEDDING_MODEL)
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL)
    parser.add_argument("--build-cache", action="store_true", help="Embed missing step texts via local Ollama.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.build_cache:
        path = build_embedding_cache(
            data_dir=args.data,
            cache_path=args.embedding_cache,
            embedding_model=args.embedding_model,
            ollama_url=args.ollama_url,
        )
        cache = joblib.load(path)
        dim = len(next(iter(cache.values())))
        print(f"Embedding cache ready at {path} ({len(cache)} unique step texts, dim={dim}).")
        return 0

    frame, emb_cols = load_dataset(args.data, args.embedding_cache, include_embeddings=args.embedding_cache.exists())
    print(
        f"Loaded {len(frame)} runs across {frame['debug_model'].nunique()} LLMs and "
        f"{frame['test_name'].nunique()} scenarios "
        f"({len(RESPONSE_FEATURES)} response features, {len(emb_cols)} embedding dims)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

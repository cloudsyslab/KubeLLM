/** Group the names returned by the readiness backend for display. */
export function checkGroup(checkName: string): string {
  const name = checkName.toLowerCase();
  return name.includes("provider") || name.includes("adapter") ? "providers"
    : name.includes("repo") || name.includes("checkout") ? "repo"
      : name === "virtual_environment" || name === "dependency_lock" || name.includes("venv") || name.includes("python") || name.includes("pytest") ? "venv"
        : name.includes("artifact") || name.includes("path") || name.includes("disk") ? "artifacts"
          : name.includes("kubeconfig") || name.includes("lane_config") ? "kubeconfig"
            : name.includes("rag") ? "rag"
              : name.includes("pgvector") || name.includes("database") || name.includes("db_") ? "pgvector"
                : name.includes("runner") || name.includes("ground_truth") || name.includes("case_catalog") ? "static" : "live";
}

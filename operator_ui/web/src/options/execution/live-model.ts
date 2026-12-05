import type { JobAttempt, OperatorJob } from "../../api/types";
import { groundTruthLabel } from "../../lib/verdict";

export type PlannedAttempt = { index: number; caseId: string; model: string | null; technique: string; repetition: number };
export type CellState = "pass" | "fail" | "unknown" | "running" | "pending" | "error";

// Matches worker._campaign_items: case, model, technique, repetition.
export function plannedAttempt(job: OperatorJob, index: number): PlannedAttempt | undefined {
  const c = job.campaign;
  if (!c || !c.cases.length || !c.debug_models.length || !c.techniques.length || c.repetitions < 1) return undefined;
  const perModel = c.techniques.length * c.repetitions;
  const perCase = c.debug_models.length * perModel;
  const caseId = c.cases[Math.floor(index / perCase)];
  const modelIndex = Math.floor((index % perCase) / perModel);
  const techniqueIndex = Math.floor((index % perModel) / c.repetitions);
  if (caseId === undefined || index < 0) return undefined;
  return { index, caseId, model: c.debug_models[modelIndex], technique: c.techniques[techniqueIndex], repetition: index % c.repetitions + 1 };
}

export function cellState(attempt: JobAttempt | undefined, started: boolean, active: boolean, hasError: boolean): CellState {
  if (attempt) {
    if (attempt.status === "RUNNER_ERROR") return "error";
    return groundTruthLabel(attempt).toLowerCase() as "pass" | "fail" | "unknown";
  }
  if (started && active) return "running";
  if (started) return hasError ? "error" : "unknown";
  return "pending";
}

/** Campaign completion is not evidence that an individual teardown passed. */
export function teardownSummary(events: { text: string }[]): string {
  return [...events].reverse().find((event) => /^Teardown (?:completed|failed|did not run)\b/.test(event.text))?.text
    ?? "No teardown outcome recorded.";
}

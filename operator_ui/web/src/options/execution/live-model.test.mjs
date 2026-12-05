import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { stripTypeScriptTypes } from "node:module";
const compile = (source) => stripTypeScriptTypes(source);
const url = (source) => `data:text/javascript;base64,${Buffer.from(source).toString("base64")}`;
const verdict = url(compile(await readFile(new URL("../../lib/verdict.ts", import.meta.url), "utf8")));
const model = compile(await readFile(new URL("./live-model.ts", import.meta.url), "utf8")).replace('"../../lib/verdict"', JSON.stringify(verdict));
const { plannedAttempt, cellState, teardownSummary } = await import(url(model));

const job = { campaign: { cases: ["case-a", "case-b"], debug_models: ["one", null], techniques: ["first", "second"], repetitions: 2 } };
test("attempt grid follows the worker's case/model/technique/repetition ordering", () => {
  assert.deepEqual(plannedAttempt(job, 0), { index: 0, caseId: "case-a", model: "one", technique: "first", repetition: 1 });
  assert.deepEqual(plannedAttempt(job, 7), { index: 7, caseId: "case-a", model: null, technique: "second", repetition: 2 });
  assert.deepEqual(plannedAttempt(job, 8), { index: 8, caseId: "case-b", model: "one", technique: "first", repetition: 1 });
  assert.equal(plannedAttempt(job, 16), undefined);
  assert.equal(plannedAttempt({}, 0), undefined);
});
test("campaign completion does not hide a failed or missing teardown", () => {
  const campaign = { text: "Campaign finished. Review per-case Ground Truth, Verification, and integrity separately." };
  assert.equal(teardownSummary([{ text: "Teardown failed; inspect the runner report." }, campaign]), "Teardown failed; inspect the runner report.");
  assert.equal(teardownSummary([{ text: "Teardown completed." }, campaign]), "Teardown completed.");
  assert.equal(teardownSummary([{ text: "Teardown did not run because the fixture did not start." }, campaign]), "Teardown did not run because the fixture did not start.");
  assert.equal(teardownSummary([campaign]), "No teardown outcome recorded.");
});
test("grid separates runner errors and configured Ground Truth from verifier results", () => {
  assert.equal(cellState({ status: "OK", ground_truth_configured: true, ground_truth_passed: true, verified: false }, true, false, false), "pass");
  assert.equal(cellState({ status: "OK", ground_truth_configured: false, ground_truth_passed: false, verified: true }, true, false, false), "unknown");
  assert.equal(cellState({ status: "RUNNER_ERROR", ground_truth_passed: null }, true, false, true), "error");
  assert.equal(cellState(undefined, false, true, true), "pending");
  assert.equal(cellState(undefined, true, true, false), "running");
  assert.equal(cellState(undefined, true, false, false), "unknown");
});

import { test } from "node:test";
import assert from "node:assert/strict";
import { loadTypeScript } from "./load-ts.mjs";
const { groundTruthLabel, verificationAgreement } = await loadTypeScript("/src/lib/verdict.ts");

test("compares both verdicts for all known outcomes", () => {
  for (const truth of [true, false]) {
    for (const verified of [true, false]) {
      const attempt = { ground_truth_passed: truth, ground_truth_configured: true, verified };
      assert.equal(groundTruthLabel(attempt), truth ? "Pass" : "Fail");
      assert.equal(verificationAgreement(attempt), truth === verified ? "Agrees" : "Disagrees");
    }
  }
});

test("reports missing and unconfigured evidence as unknown", () => {
  for (const attempt of [
    { ground_truth_passed: true, ground_truth_configured: false, verified: true },
    { ground_truth_passed: null, verified: false },
    { verified: true },
    { ground_truth_passed: true, verified: null },
    { ground_truth_passed: true },
  ]) {
    assert.equal(verificationAgreement(attempt), "Unknown");
  }
  assert.equal(groundTruthLabel({ ground_truth_passed: true, ground_truth_configured: false }), "Unknown");
});

test("supports historical attempts with no configuration flag", () => {
  assert.equal(verificationAgreement({ ground_truth_passed: false, verified: false }), "Agrees");
  assert.equal(verificationAgreement({ ground_truth_passed: true, ground_truth_configured: null, verified: false }), "Disagrees");
});

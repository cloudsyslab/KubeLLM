type Verdicts = {
  ground_truth_passed?: boolean | null;
  ground_truth_configured?: boolean | null;
  verified?: boolean | null;
};

export function groundTruthLabel(attempt: Verdicts): "Pass" | "Fail" | "Unknown" {
  if (attempt.ground_truth_configured === false || typeof attempt.ground_truth_passed !== "boolean") return "Unknown";
  return attempt.ground_truth_passed ? "Pass" : "Fail";
}

export function verificationAgreement(attempt: Verdicts): "Agrees" | "Disagrees" | "Unknown" {
  if (groundTruthLabel(attempt) === "Unknown" || typeof attempt.verified !== "boolean") return "Unknown";
  return attempt.verified === attempt.ground_truth_passed ? "Agrees" : "Disagrees";
}

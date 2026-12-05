/** Keep every selected case in the same deterministic order in review and execution. */
export function orderCases(cases: string[]): string[] {
  return [...cases].sort();
}

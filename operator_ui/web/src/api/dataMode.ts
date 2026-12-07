export function selectDataMode(value: string | undefined): "api" | "fixture" {
  if (value === undefined || value === "" || value === "api") return "api";
  if (value === "fixture") return "fixture";
  throw new Error(`Invalid VITE_OPERATOR_DATA value ${JSON.stringify(value)}. Use api or fixture.`);
}

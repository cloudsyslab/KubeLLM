import { test } from "node:test";
import assert from "node:assert/strict";
import { loadTypeScript } from "./load-ts.mjs";
const { selectDataMode } = await loadTypeScript("/src/api/dataMode.ts");

test("live is the default and the demo requires an explicit selection", () => {
  assert.equal(selectDataMode(undefined), "api");
  assert.equal(selectDataMode(""), "api");
  assert.equal(selectDataMode("api"), "api");
  assert.equal(selectDataMode("fixture"), "fixture");
});

test("invalid settings do not silently select fixture data", () => {
  for (const value of ["demo", "API", "fixtures", " "]) {
    assert.throws(() => selectDataMode(value), /Invalid VITE_OPERATOR_DATA/);
  }
});

import { test } from "node:test";
import assert from "node:assert/strict";
import { loadTypeScript } from "./load-ts.mjs";
const { checkGroup } = await loadTypeScript("/src/options/environment/checkGroup.ts");

test("groups the backend Python readiness checks together", () => {
  for (const name of ["virtual_environment", "dependency_lock", "python_dependencies", "python_imports", "pytest"]) {
    assert.equal(checkGroup(name), "venv", name);
  }
  assert.equal(checkGroup("rag_api"), "rag");
  assert.equal(checkGroup("unknown_check"), "live");
});

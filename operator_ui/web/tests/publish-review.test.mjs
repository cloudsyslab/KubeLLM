import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { loadTypeScript } from "./load-ts.mjs";
const { checkedContent, previewIsValid } = await loadTypeScript("/src/options/publish/review.ts");

test("only accepts exact UTF-8 file contents matching the preview manifest", async () => {
  const content = "Results: ✓\n";
  const hash = createHash("sha256").update(content, "utf8").digest("hex");
  assert.equal(await checkedContent(content, hash), content);
  await assert.rejects(checkedContent("Results: ✓", hash), /no longer matches/);
  await assert.rejects(checkedContent(content, undefined), /Cannot verify/);
});

test("requires a valid, unexpired preview", () => {
  const expiry = "2026-12-05T20:00:00Z";
  const time = Date.parse(expiry);
  assert.equal(previewIsValid(expiry, time - 1), true);
  assert.equal(previewIsValid(expiry, time), false);
  assert.equal(previewIsValid(undefined, time), false);
  assert.equal(previewIsValid("invalid", time), false);
});

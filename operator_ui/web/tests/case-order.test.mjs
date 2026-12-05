import { test } from "node:test";
import assert from "node:assert/strict";
import { orderCases } from "../src/options/launch/case-order.ts";

test("run order preserves cases supplied by the live runner catalog", () => {
  const selection = ["new_runner_case", "wrong_port"];
  assert.deepEqual(orderCases(selection), ["new_runner_case", "wrong_port"]);
  assert.deepEqual(selection, ["new_runner_case", "wrong_port"]);
  assert.deepEqual(orderCases(["wrong_port", "new_runner_case"]), ["new_runner_case", "wrong_port"]);
});

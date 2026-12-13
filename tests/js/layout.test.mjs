import { test } from "node:test";
import assert from "node:assert/strict";
import { stackLabels } from "../../site/js/layout.js";

test("labels far apart stay where they are", () => {
  assert.deepEqual(stackLabels([20, 100, 200], 15, 300), [20, 100, 200]);
});

test("labels that collide are pushed down by the gap", () => {
  assert.deepEqual(stackLabels([100, 105, 108], 15, 300), [100, 115, 130]);
});

test("a pile at the bottom moves up only as far as needed and leaves the top label in place", () => {
  // champion at 100% (y=20) and seven teams at 0% (y=300): the pile must not push the top label off the chart
  const out = stackLabels([20, 300, 300, 300, 300, 300, 300, 300], 15, 300);
  assert.equal(out[0], 20);
  assert.equal(out[7], 300);
  for (let i = 1; i < out.length; i++) assert.ok(out[i] - out[i - 1] >= 15);
});

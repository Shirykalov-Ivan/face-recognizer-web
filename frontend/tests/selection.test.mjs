import { test } from "node:test";
import assert from "node:assert/strict";
import { range } from "../src/select.js";
const ids = Array.from({ length: 18 }, (_, i) => i + 1);
test("Выбраны ровно 16 лиц из 18", () => {
  const selected = range(range(ids, ids, 1, 1, false), ids, 16, 1, false);
  assert.equal(selected.length, 16);
  assert.ok(!selected.includes(2) && !selected.includes(17));
  assert.equal(ids.length, 18);
});
test("Диапазон в обоих направлениях", () => {
  assert.deepEqual(range([], ids, 4, 1, true), [2, 3, 4, 5]);
  assert.deepEqual(range([2, 3, 4, 5], ids, 1, 4, true), []);
});

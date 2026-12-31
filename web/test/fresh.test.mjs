import assert from "node:assert/strict";
import { test } from "node:test";
import { newer, until } from "../src/newer.ts";

const END = "2026-12-31T10:00:05.000000+00:00";

test("only a look that began after the action counts", () => {
  assert.equal(newer("2026-12-31T10:00:04.900000+00:00", END), false);
  assert.equal(newer("2026-12-31T10:00:05.200000+00:00", END), true);
  assert.equal(newer(null, END), false, "never looked");
  assert.equal(newer("2026-12-31T10:00:05.200000+00:00", null), false, "not ended");
});

test("asks again until it is so, and then stops", async () => {
  let asked = 0;
  assert.equal(await until(async () => ++asked === 3, () => true, 1000, 1), true);
  assert.equal(asked, 3);
});

test("one failed question does not end the waiting", async () => {
  let asked = 0;
  assert.equal(await until(async () => { if (++asked === 1) throw new Error("away"); return true; }, () => true, 1000, 1), true);
});

test("gives up after a while, for example when the server restarts", async () => {
  assert.equal(await until(async () => false, () => true, 20, 1), false);
});

test("stops when the page is gone or another action began", async () => {
  let asked = 0;
  assert.equal(await until(async () => { asked++; return false; }, () => asked < 2, 1000, 1), false);
  assert.equal(asked, 2);
});

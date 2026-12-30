import assert from "node:assert/strict";
import { test } from "node:test";
import { forPhone } from "../src/phoneorder.ts";

const row = (name, rank, online = true) => ({ name, rank, online });

test("broken and offline first, then stopped, then running, by name", () => {
  const rows = [row("zeta", 2), row("beta", 1), row("alpha", 2), row("omega", 0), row("delta", 2, false)];
  const before = rows.map((r) => r.name);
  assert.deepEqual(forPhone(rows, (r) => r.rank).map((r) => r.name), ["delta", "omega", "beta", "alpha", "zeta"]);
  assert.deepEqual(rows.map((r) => r.name), before, "the list that came in is left as it was");
});

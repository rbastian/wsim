// Mirrors hex_distance and ship_range in backend/wsim_core/engine/arc.py
import { describe, it, expect } from "vitest";
import { makeShip } from "../test/gamePageHarness";
import { hexDistance, shipHexDistance, shipRange } from "./hexDistance";

describe("hexDistance", () => {
  // Pairs and distances from the backend's hex_distance
  const samples: [[number, number], [number, number], number][] = [
    [[1, 0], [2, 1], 1],
    [[0, 0], [0, 0], 0],
    [[1, 0], [2, 0], 1],
    [[2, 0], [3, 0], 1],
    [[2, 1], [3, 0], 1],
    [[3, 3], [5, 3], 2],
    [[0, 0], [4, 4], 6],
    [[5, 2], [1, 7], 7],
    [[10, 10], [4, 10], 6],
    [[7, 3], [5, 5], 3],
  ];

  it.each(samples)("gives %j to %j as %i, like the backend", (a, b, distance) => {
    const from = { col: a[0], row: a[1] };
    const to = { col: b[0], row: b[1] };
    expect(hexDistance(from, to)).toBe(distance);
    expect(hexDistance(to, from)).toBe(distance);
  });
});

describe("shipHexDistance and shipRange", () => {
  const firer = makeShip({ bow_hex: { col: 5, row: 5 }, stern_hex: { col: 5, row: 6 } });

  it("measures a hex from the nearer of bow and stern", () => {
    expect(shipHexDistance(firer, { col: 5, row: 2 })).toBe(3);
    expect(shipHexDistance(firer, { col: 5, row: 9 })).toBe(3);
  });

  it("measures ship to ship as the shortest distance between a hex of each", () => {
    // Bow to bow is 3, but the target's stern is 2 from the firer's bow (test_combat.py's case)
    const target = makeShip({ bow_hex: { col: 7, row: 3 }, stern_hex: { col: 7, row: 4 } });
    expect(hexDistance(firer.bow_hex, target.bow_hex)).toBe(3);
    expect(shipRange(firer, target)).toBe(2);
    expect(shipRange(target, firer)).toBe(2);
  });
});

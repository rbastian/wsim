import { describe, it, expect } from "vitest";
import { STERN_OFF_MAP, checkMapEdge, escapeWarning } from "./mapEdge";

// A 25 x 20 map, as in the Frigate Duel
const W = 25;
const H = 20;

describe("checkMapEdge", () => {
  it("keeps an order that stays on the map", () => {
    const ship = { bow_hex: { col: 10, row: 10 }, facing: "N" as const };
    expect(checkMapEdge("l1r1", ship, W, H)).toEqual({ refusal: null, escapes: false, kept: "L1R1" });
  });

  it("refuses a turn that swings the stern off the map", () => {
    // Vengeur at (24, 7) facing N on the east edge: turning L puts the stern in column 25
    const ship = { bow_hex: { col: 24, row: 7 }, facing: "N" as const };
    expect(checkMapEdge("L", ship, W, H).refusal).toBe(STERN_OFF_MAP);
  });

  it("cuts an order at the forward step that leaves the map", () => {
    // Vengeur at (24, 9) facing NE: R1R turns SE, then sails off; the last R is never taken
    const ship = { bow_hex: { col: 24, row: 9 }, facing: "NE" as const };
    expect(checkMapEdge("R1R", ship, W, H)).toEqual({ refusal: null, escapes: true, kept: "R1" });
  });

  it("cuts a long forward move at the hex that leaves the map", () => {
    const ship = { bow_hex: { col: 10, row: 1 }, facing: "N" as const };
    expect(checkMapEdge("4L", ship, W, H)).toEqual({ refusal: null, escapes: true, kept: "2" });
  });

  it("does not refuse a turn after the ship has left the map", () => {
    const ship = { bow_hex: { col: 24, row: 1 }, facing: "N" as const };
    expect(checkMapEdge("2L", ship, W, H)).toEqual({ refusal: null, escapes: true, kept: "2" });
  });
});

describe("escapeWarning", () => {
  it("names the ship", () => {
    expect(escapeWarning("Vengeur")).toBe("This order sails Vengeur off the map; she will leave the battle.");
  });
});

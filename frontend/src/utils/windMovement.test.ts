// Mirrors backend/tests/engine/test_wind.py, case for case, with the same reason texts
// (without the backend's '<name>: ' prefix)
import { describe, it, expect } from "vitest";
import { makeShip } from "../test/gamePageHarness";
import type { Facing, WindDirection } from "../types/game";
import { attitudeAllowance, validateWindMovement, windAttitude } from "./windMovement";

function check(movement: string, facing: Facing, speed = 4, wind: WindDirection = "N") {
  return validateWindMovement(movement, makeShip({ facing, battle_sail_speed: speed }), wind);
}

const FACTORS_A = "Attitude A allows 4 movement factors; this order uses 5";
const ONE_TURN = "One turn per hex: move at least one hex between turns";
const STRETCH_C = "Attitude C allows 1 hexes in a straight stretch";
const STOP_IN_D = "A ship that turns into the wind (attitude D) must stop";

describe("windAttitude and attitudeAllowance", () => {
  it("gives D dead ahead, C 60 degrees off the bow, A 120 degrees and B astern", () => {
    const expected: Record<Facing, string> = { N: "D", NE: "C", SE: "A", S: "B", SW: "A", NW: "C" };
    for (const [facing, attitude] of Object.entries(expected)) {
      expect(windAttitude(facing as Facing, "N"), facing).toBe(attitude);
    }
  });

  it("counts steps the short way round the six directions", () => {
    expect(windAttitude("NW", "NE")).toBe("A");
    expect(windAttitude("NE", "NW")).toBe("A");
    expect(windAttitude("SE", "NW")).toBe("B");
  });

  it.each([
    [4, { A: 4, B: 3, C: 1, D: 0 }],
    [3, { A: 3, B: 2, C: 1, D: 0 }],
  ] as const)("gives A = S, B = S-1, C = 1, D = 0 for speed %i", (speed, expected) => {
    for (const [attitude, allowance] of Object.entries(expected)) {
      expect(attitudeAllowance(attitude as keyof typeof expected, speed)).toBe(allowance);
    }
  });

  it("never gives an allowance below zero", () => {
    expect(attitudeAllowance("B", 1)).toBe(0);
  });
});

describe("validateWindMovement reasons", () => {
  it("refuses too many factors for the start attitude", () => {
    expect(check("5", "SE")).toBe(FACTORS_A);
  });

  it("counts turns as factors", () => {
    expect(check("L1R2", "SE")).toBe(FACTORS_A);
  });

  it("refuses two turns without a move between", () => {
    expect(check("LL1", "SE")).toBe(ONE_TURN);
  });

  it("refuses two turns after a move", () => {
    expect(check("1LR", "SE")).toBe(ONE_TURN);
  });

  it("refuses a stretch over its attitude's limit", () => {
    expect(check("L2", "SE")).toBe(STRETCH_C);
  });

  it("treats consecutive digits as one stretch", () => {
    expect(check("L11", "SE")).toBe(STRETCH_C);
  });

  it.each(["L4", "L1111"])("breaks the stretch before the total in %s", (movement) => {
    expect(check(movement, "SE")).toBe(STRETCH_C);
  });

  it("refuses a step after turning into D", () => {
    expect(check("R1R1", "SW")).toBe(STOP_IN_D);
  });

  it("refuses a turn after turning into D", () => {
    expect(check("1L1LR", "SE", 6)).toBe(STOP_IN_D);
  });

  it.each(["1", "LR", "L1", "LL"])("allows only one free turn or 0 at zero allowance (%s)", (movement) => {
    expect(check(movement, "N")).toBe("Attitude D allows no movement: only one free turn (L or R) or 0");
  });

  it("gives speed 1 in B no allowance", () => {
    expect(check("1", "S", 1)).toBe("Attitude B allows no movement: only one free turn (L or R) or 0");
  });
});

describe("validateWindMovement legal orders", () => {
  it.each(["L1R1", "4", "22", "0", "1111"])("accepts %s at speed 4 in A", (movement) => {
    expect(check(movement, "SE")).toBeNull();
  });

  it("accepts a turn into C, one hex and a turn back (7.1.12)", () => {
    expect(check("1L1R", "SE")).toBeNull();
  });

  it("limits a start in B even after turning into A (7.1.13)", () => {
    expect(check("L1", "S", 3)).toBeNull();
    expect(check("L2", "S", 3)).toBe("Attitude B allows 2 movement factors; this order uses 3");
  });

  it.each(["L", "R", "0"])("lets a ship in D turn once with %s (7.1.15)", (movement) => {
    expect(check(movement, "N")).toBeNull();
  });

  it("accepts a turn into D as the last step (7.1.16)", () => {
    expect(check("1L1L", "SE")).toBeNull();
  });

  it("accepts a turn into D from C with its one factor", () => {
    expect(check("L", "NE")).toBeNull();
  });

  it("accepts a turn before the first move", () => {
    expect(check("R3", "SE")).toBeNull();
  });

  it("reads lower case and surrounding spaces as the backend does", () => {
    expect(check(" l1r1 ", "SE")).toBeNull();
    expect(check(" l ", "N")).toBeNull();
  });
});

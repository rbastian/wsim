// Wind attitude rules for movement orders (rulebook 7.1.4-7.1.17, basic game), the same rules
// as backend/wsim_core/engine/wind.py, so the planning panel refuses an order before the server
// does, with the server's reason text (without its '<name>: ' prefix).
// A ship's attitude is where the wind comes from relative to its bow: dead ahead is D, 60 degrees
// off the bow is C, 120 degrees off the bow is A and dead astern is B.

import type { Facing, Ship, WindDirection } from "../types/game";

export type Attitude = "A" | "B" | "C" | "D";

const DIRECTION_ORDER: Facing[] = ["N", "NE", "SE", "S", "SW", "NW"];
const ATTITUDE_BY_STEPS: Attitude[] = ["D", "C", "A", "B"];

export function windAttitude(facing: Facing, windDirection: WindDirection): Attitude {
  const steps = Math.abs(DIRECTION_ORDER.indexOf(facing) - DIRECTION_ORDER.indexOf(windDirection));
  return ATTITUDE_BY_STEPS[Math.min(steps, 6 - steps)];
}

// A = S, B = S-1, C = 1, D = 0, never below 0
export function attitudeAllowance(attitude: Attitude, battleSailSpeed: number): number {
  const allowance = { A: battleSailSpeed, B: battleSailSpeed - 1, C: 1, D: 0 }[attitude];
  return Math.max(0, allowance);
}

function turn(facing: Facing, step: "L" | "R"): Facing {
  const index = DIRECTION_ORDER.indexOf(facing) + (step === "L" ? -1 : 1);
  return DIRECTION_ORDER[(index + 6) % 6];
}

// Split an order into unit steps: 'L', 'R', or 'F' for one hex forward
function expandSteps(notation: string): ("L" | "R" | "F")[] {
  if (notation === "0") return [];
  return [...notation].flatMap((char) =>
    char === "L" || char === "R" ? [char] : Array<"F">(Number(char)).fill("F")
  );
}

// Return the first wind rule that an order breaks, walking it left to right, or null if it is
// legal. The order must already pass the notation syntax check.
export function validateWindMovement(movement: string, ship: Ship, windDirection: WindDirection): string | null {
  const notation = movement.trim().toUpperCase();
  const startAttitude = windAttitude(ship.facing, windDirection);
  const allowance = attitudeAllowance(startAttitude, ship.battle_sail_speed);

  if (allowance === 0) {
    // 7.1.15: a ship with no allowance may still turn 60 degrees in place, free
    if (!["0", "L", "R"].includes(notation)) {
      return `Attitude ${startAttitude} allows no movement: only one free turn (L or R) or 0`;
    }
    return null;
  }

  const steps = expandSteps(notation);
  let facing = ship.facing;
  let stretch = 0;
  let lastWasTurn = false;
  let stopped = false;

  for (const [index, step] of steps.entries()) {
    if (stopped) {
      return "A ship that turns into the wind (attitude D) must stop";
    }
    const isTurn = step !== "F";
    if (isTurn && lastWasTurn) {
      return "One turn per hex: move at least one hex between turns";
    }
    if (index + 1 > allowance) {
      return `Attitude ${startAttitude} allows ${allowance} movement factors; this order uses ${steps.length}`;
    }
    if (isTurn) {
      facing = turn(facing, step);
      stretch = 0;
      stopped = windAttitude(facing, windDirection) === "D";
    } else {
      const attitude = windAttitude(facing, windDirection);
      const stretchLimit = attitudeAllowance(attitude, ship.battle_sail_speed);
      stretch += 1;
      if (stretch > stretchLimit) {
        return `Attitude ${attitude} allows ${stretchLimit} hexes in a straight stretch`;
      }
    }
    lastWasTurn = isTurn;
  }
  return null;
}

// Map edge rules for movement orders, the same walk as cut_at_map_exit in
// backend/wsim_core/engine/movement_executor.py: a forward step whose bow leaves the map sails the
// ship off the map and out of the battle, so the steps after it are dropped; a turn that would
// swing the stern off the map is refused. The order must already pass the notation syntax check.

import type { Ship } from "../types/game";
import { calculateStern, getAdjacentHex, turnLeft, turnRight } from "../types/movementPreview";

export const STERN_OFF_MAP = "A turn here would swing the stern off the map";

export interface MapEdgeCheck {
  // The refusal of a turn that swings the stern off the map, or null
  refusal: string | null;
  // Whether a forward step sails the ship off the map
  escapes: boolean;
  // The order up to and including the step that leaves the map (the order itself if it stays on)
  kept: string;
}

export function onMap(hex: { col: number; row: number }, width: number, height: number): boolean {
  return hex.col >= 0 && hex.col < width && hex.row >= 0 && hex.row < height;
}

export function checkMapEdge(
  movement: string,
  ship: Pick<Ship, "bow_hex" | "facing">,
  width: number,
  height: number
): MapEdgeCheck {
  const notation = movement.trim().toUpperCase();
  let bow = ship.bow_hex;
  let facing = ship.facing;
  let kept = "";

  for (const char of notation) {
    if (char === "L" || char === "R") {
      facing = char === "L" ? turnLeft(facing) : turnRight(facing);
      if (!onMap(calculateStern(bow, facing), width, height)) {
        return { refusal: STERN_OFF_MAP, escapes: false, kept: notation };
      }
      kept += char;
      continue;
    }
    for (let hex = 1; hex <= Number(char); hex++) {
      const next = getAdjacentHex(bow, facing);
      if (!onMap(next, width, height)) {
        return { refusal: null, escapes: true, kept: kept + String(hex) };
      }
      bow = next;
    }
    kept += char;
  }
  return { refusal: null, escapes: false, kept: notation };
}

// The warning shown for a legal order that sails the ship off the map
export function escapeWarning(shipName: string): string {
  return `This order sails ${shipName} off the map; she will leave the battle.`;
}

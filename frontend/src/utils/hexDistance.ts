// Hex distances on the odd-q map, the same measures as backend/wsim_core/engine/arc.py
import type { HexCoord, Ship } from "../types/game";

// Odd-q offset (col, row) to cube coordinates (q, r, s)
function offsetToCube({ col, row }: HexCoord): [number, number, number] {
  const q = col;
  const r = row - (col - (col & 1)) / 2;
  return [q, r, -q - r];
}

// Distance in hexes between two hexes
export function hexDistance(a: HexCoord, b: HexCoord): number {
  const [q1, r1, s1] = offsetToCube(a);
  const [q2, r2, s2] = offsetToCube(b);
  return (Math.abs(q1 - q2) + Math.abs(r1 - r2) + Math.abs(s1 - s2)) / 2;
}

// Distance from a ship to a hex: to the nearer of its bow and stern
export function shipHexDistance(ship: Ship, hex: HexCoord): number {
  return Math.min(hexDistance(ship.bow_hex, hex), hexDistance(ship.stern_hex, hex));
}

// Range between two ships: the shortest distance between a hex of each
export function shipRange(ship: Ship, other: Ship): number {
  return Math.min(shipHexDistance(ship, other.bow_hex), shipHexDistance(ship, other.stern_hex));
}

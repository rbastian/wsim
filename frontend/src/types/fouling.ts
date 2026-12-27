// Helpers for fouled ships

import type { Ship } from "./game";

// Names of the ships this ship is fouled with, in the scenario's ship order
export function fouledPartnerNames(ship: Ship, ships: Record<string, Ship>): string[] {
  return Object.values(ships)
    .filter((other) => other.id in ship.fouled_with)
    .map((other) => other.name);
}

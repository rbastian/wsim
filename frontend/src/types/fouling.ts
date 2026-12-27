// Helpers for fouled ships

import type { Ship } from "./game";

// The ships this ship is fouled with, in the scenario's ship order
export function fouledPartners(ship: Ship, ships: Record<string, Ship>): Ship[] {
  return Object.values(ships).filter((other) => other.id in ship.fouled_with);
}

// Names of the ships this ship is fouled with, in the scenario's ship order
export function fouledPartnerNames(ship: Ship, ships: Record<string, Ship>): string[] {
  return fouledPartners(ship, ships).map((other) => other.name);
}

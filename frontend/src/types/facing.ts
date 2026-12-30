// The six directions of a flat-top hex, and their screen angles

import type { Facing } from './game';

export const FACINGS: readonly Facing[] = ['N', 'NE', 'SE', 'S', 'SW', 'NW'];

// Screen angle in degrees (0 = +x, clockwise because SVG y points down) from a
// hex centre to the centre of its neighbour in each direction, for flat-top hexes.
export const FACING_SCREEN_ANGLES: Record<Facing, number> = {
  N: -90,
  NE: -30,
  SE: 30,
  S: 90,
  SW: 150,
  NW: -150,
};

// The direction 180 degrees from this one
export function oppositeFacing(facing: Facing): Facing {
  return FACINGS[(FACINGS.indexOf(facing) + 3) % 6];
}

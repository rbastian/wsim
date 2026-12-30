// The six range columns of the Hit Determination Table, as the firing arc shades them

export interface RangeBand {
  label: string;
  maxRange: number;
  // Opacity of the arc hue: strongest at range 1, fading outward
  opacity: number;
}

export const RANGE_BANDS: RangeBand[] = [
  { label: "1", maxRange: 1, opacity: 0.55 },
  { label: "2", maxRange: 2, opacity: 0.45 },
  { label: "3", maxRange: 3, opacity: 0.36 },
  { label: "4", maxRange: 4, opacity: 0.28 },
  { label: "5-6", maxRange: 6, opacity: 0.2 },
  { label: "7-10", maxRange: 10, opacity: 0.14 },
];

// Beyond this range a broadside may fire only at rigging (HULL_MAX_RANGE in backend combat.py)
export const HULL_MAX_RANGE = 5;

// The arc hue, combat red
export const ARC_RGB = "167, 74, 74";

// The band of a range from 1 to 10, or null outside it
export function rangeBand(range: number): RangeBand | null {
  if (range < 1) return null;
  return RANGE_BANDS.find((band) => range <= band.maxRange) ?? null;
}

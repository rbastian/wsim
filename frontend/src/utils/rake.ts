// A broadside rolls the raking number only when it rakes and is not an initial
// broadside, which rolls the plain number with the initial shift instead.
export function isRakingShot(shot: { rake?: unknown; initial?: unknown } | undefined): boolean {
  return shot?.rake === true && shot.initial !== true;
}

// The red behind white rake tags and markers (5.2:1 contrast)
export const RAKE_RED = "#a73a3a";

// Hex coordinate types and utilities
// Using axial/offset coordinates for the hex grid

export interface HexCoordinate {
  col: number;
  row: number;
}

export interface HexPixel {
  x: number;
  y: number;
}

export interface HexLayout {
  hexSize: number;
  origin: HexPixel;
  orientation: 'flat' | 'pointy';
}

// Convert hex coordinate to pixel position for flat-top hexagons
export function hexToPixel(hex: HexCoordinate, layout: HexLayout): HexPixel {
  const { hexSize, origin } = layout;

  // Using offset coordinates (odd-r layout)
  // For flat-top hexes:
  const x = hexSize * (3/2) * hex.col;
  const y = hexSize * Math.sqrt(3) * (hex.row + 0.5 * (hex.col & 1));

  return {
    x: x + origin.x,
    y: y + origin.y
  };
}

// Get the six corner points of a hex for SVG polygon
export function getHexCorners(center: HexPixel, hexSize: number): HexPixel[] {
  const corners: HexPixel[] = [];

  // Flat-top hex corners, starting from right and going clockwise
  for (let i = 0; i < 6; i++) {
    const angle = Math.PI / 3 * i;
    corners.push({
      x: center.x + hexSize * Math.cos(angle),
      y: center.y + hexSize * Math.sin(angle)
    });
  }

  return corners;
}

// Convert corners array to SVG points string
export function cornersToPoints(corners: HexPixel[]): string {
  return corners.map(c => `${c.x},${c.y}`).join(' ');
}

// Layout of the game map: the first hex centre sits one hex in from the top-left corner
export function mapLayout(hexSize: number): HexLayout {
  return {
    hexSize,
    origin: { x: hexSize * 1.5, y: hexSize * Math.sqrt(3) },
    orientation: 'flat',
  };
}

// Size of the whole map in SVG units
export function mapPixelSize(cols: number, rows: number, hexSize: number): { width: number; height: number } {
  return {
    width: hexSize * (3/2) * cols + hexSize * 2,
    height: hexSize * Math.sqrt(3) * (rows + 0.5) + hexSize * Math.sqrt(3),
  };
}

// Smallest on-screen hex radius, in CSS px, before the map scrolls instead of shrinking
export const MIN_SCREEN_HEX_PX = 17;

export interface MapScale {
  scale: number;
  scrollsX: boolean;
  scrollsY: boolean;
}

// Scale that fits the map in its container, unless that would shrink hexes below
// MIN_SCREEN_HEX_PX; then hold the minimum and scroll. An unmeasured container fits at scale 1.
export function computeMapScale(
  mapWidthUnits: number,
  mapHeightUnits: number,
  containerWidth: number,
  containerHeight: number,
  hexSize: number
): MapScale {
  const inputs = [mapWidthUnits, mapHeightUnits, containerWidth, containerHeight, hexSize];
  if (!inputs.every((n) => Number.isFinite(n) && n > 0)) {
    return { scale: 1, scrollsX: false, scrollsY: false };
  }
  const fit = Math.min(containerWidth / mapWidthUnits, containerHeight / mapHeightUnits, 1);
  if (fit * hexSize >= MIN_SCREEN_HEX_PX) {
    return { scale: fit, scrollsX: false, scrollsY: false };
  }
  const scale = MIN_SCREEN_HEX_PX / hexSize;
  return {
    scale,
    scrollsX: mapWidthUnits * scale > containerWidth,
    scrollsY: mapHeightUnits * scale > containerHeight,
  };
}

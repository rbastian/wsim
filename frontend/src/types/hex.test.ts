import { describe, it, expect } from "vitest";
import { computeMapScale, mapPixelSize, MIN_SCREEN_HEX_PX } from "./hex";

const HEX_SIZE = 38;

function scaleFor(cols: number, rows: number, containerWidth = 1600, containerHeight = 650) {
  const { width, height } = mapPixelSize(cols, rows, HEX_SIZE);
  return computeMapScale(width, height, containerWidth, containerHeight, HEX_SIZE);
}

describe("computeMapScale", () => {
  it("fits the Frigate Duel map without scrolling", () => {
    const { scale, scrollsX, scrollsY } = scaleFor(25, 20);
    expect(scale * HEX_SIZE).toBeGreaterThanOrEqual(MIN_SCREEN_HEX_PX);
    expect(scale).toBeLessThan(1);
    expect(scrollsX).toBe(false);
    expect(scrollsY).toBe(false);
  });

  it("fits the Two-Ship Line Battle map without scrolling", () => {
    const { scale, scrollsX, scrollsY } = scaleFor(28, 18);
    expect(scale * HEX_SIZE).toBeGreaterThanOrEqual(MIN_SCREEN_HEX_PX);
    expect(scrollsX).toBe(false);
    expect(scrollsY).toBe(false);
  });

  it("holds the Crossing Paths map at the minimum hex size and scrolls sideways", () => {
    const { scale, scrollsX, scrollsY } = scaleFor(80, 20);
    expect(scale).toBeCloseTo(17 / 38);
    expect(scrollsX).toBe(true);
    expect(scrollsY).toBe(false);
  });

  it("uses fit mode at scale 1 for an unmeasured container", () => {
    expect(scaleFor(80, 20, 0, 0)).toEqual({ scale: 1, scrollsX: false, scrollsY: false });
  });

  it("never enlarges a small map past scale 1", () => {
    expect(scaleFor(3, 3, 4000, 4000).scale).toBe(1);
  });
});

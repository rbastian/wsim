import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { WindRose } from "./WindRose";
import { TopHUD } from "./TopHUD";
import { makeGame, makeShip } from "../test/gamePageHarness";
import type { WindDirection } from "../types/game";

vi.mock("../api/client");

// Compass angle (N = 0, clockwise) of each direction
const COMPASS: Record<WindDirection, number> = { N: 0, NE: 60, SE: 120, S: 180, SW: 240, NW: 300 };
// Written out here rather than imported, so the test does not share the code it checks
const OPPOSITE: Record<WindDirection, WindDirection> = {
  N: "S",
  NE: "SW",
  SE: "NW",
  S: "N",
  SW: "NE",
  NW: "SE",
};

function rotation(element: Element): number {
  const match = /rotate\((-?[\d.]+) 50 50\)/.exec(element.getAttribute("transform") ?? "");
  if (!match) throw new Error(`no rotation on ${element.outerHTML}`);
  return ((Number(match[1]) % 360) + 360) % 360;
}

describe("WindRose arrow", () => {
  it.each(Object.keys(COMPASS) as WindDirection[])(
    "points its head downwind for wind from %s",
    (direction) => {
      render(<WindRose direction={direction} />);

      const arrow = screen.getByTestId("wind-arrow");
      // The arrow is drawn head up (N), so its rotation is the compass angle of its head
      expect(rotation(arrow)).toBe(COMPASS[OPPOSITE[direction]]);
      expect(
        screen.getByRole("img", { name: `Wind from ${direction}, blowing toward ${OPPOSITE[direction]}` })
      ).toBeInTheDocument();
    }
  );

  it("has no transform-origin style that would move the arrow off the rose", () => {
    render(<WindRose direction="SW" />);

    const arrow = screen.getByTestId("wind-arrow") as unknown as SVGGElement;
    expect(arrow.style.transformOrigin).toBe("");
    expect(arrow.getAttribute("style") ?? "").not.toMatch(/transform-origin/);
  });

  it("captions the wind and draws no needle without a heading", () => {
    render(<WindRose direction="SW" />);

    expect(screen.getByText("SW").closest(".wind-rose-caption")).toHaveTextContent("Wind from SW");
    expect(screen.queryByTestId("heading-needle")).not.toBeInTheDocument();
  });
});

describe("WindRose heading needle", () => {
  it("points the needle at the ship's facing and shows its attitude", () => {
    render(
      <WindRose
        direction="SW"
        heading={{ name: "HMS Swift", facing: "SE", sideColor: "#3a5ba7", attitude: "A" }}
      />
    );

    expect(rotation(screen.getByTestId("heading-needle"))).toBe(COMPASS.SE);
    expect(screen.getByTestId("heading-attitude")).toHaveTextContent("A");
    expect(
      screen.getByRole("img", {
        name: "Wind from SW, blowing toward NE, HMS Swift heading SE, attitude A",
      })
    ).toBeInTheDocument();
    expect(screen.getByText("HMS Swift: attitude A")).toBeInTheDocument();
  });
});

describe("TopHUD wind compass", () => {
  const noReady = new Map<string, boolean>();

  it("shows the selected ship's heading and attitude", () => {
    const game = makeGame({ wind_direction: "SW" });
    const ship = makeShip({ facing: "N" });
    render(<TopHUD game={game} onGameUpdate={() => {}} shipReadyState={noReady} selectedShip={ship} />);

    expect(rotation(screen.getByTestId("heading-needle"))).toBe(COMPASS.N);
    // Wind from SW against a bow facing N is 120 degrees off the bow: attitude A
    expect(screen.getByText("HMS Swift: attitude A")).toBeInTheDocument();
  });

  it("draws no needle for a struck ship", () => {
    const game = makeGame({ wind_direction: "SW" });
    const ship = makeShip({ struck: true });
    render(<TopHUD game={game} onGameUpdate={() => {}} shipReadyState={noReady} selectedShip={ship} />);

    expect(screen.queryByTestId("heading-needle")).not.toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Wind from SW, blowing toward NE" })).toBeInTheDocument();
  });

  it("draws no needle with no selection", () => {
    const game = makeGame({ wind_direction: "SW" });
    render(<TopHUD game={game} onGameUpdate={() => {}} shipReadyState={noReady} />);

    expect(screen.queryByTestId("heading-needle")).not.toBeInTheDocument();
  });
});

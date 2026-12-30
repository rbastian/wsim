import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { ShipActionPanel } from "./ShipActionPanel";
import { makeGame, makeShip } from "../test/gamePageHarness";

describe("ShipActionPanel crew quality", () => {
  it.each([
    ["crack", "Crew quality: Crack"],
    ["average", "Crew quality: Average"],
    ["elite", "Crew quality: Elite"],
  ] as const)("shows a %s crew as '%s'", (crewQuality, text) => {
    const ship = makeShip({ crew_quality: crewQuality });
    render(<ShipActionPanel isOpen selectedShip={ship} game={makeGame()} onClose={() => {}} />);

    expect(screen.getByText(text)).toBeInTheDocument();
  });
});

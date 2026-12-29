import { describe, it, expect } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { DamageTrack } from "./DamageTrack";
import { ShipActionPanel } from "./ShipActionPanel";
import { makeGame, makeShip } from "../test/gamePageHarness";

function boxes(track: HTMLElement) {
  return track.querySelectorAll(".damage-box");
}

function crossedBoxes(track: HTMLElement) {
  return track.querySelectorAll(".damage-box--lost");
}

describe("DamageTrack", () => {
  it("shows one box per point and crosses one box per point lost", () => {
    render(<DamageTrack label="Hull" current={10} max={12} />);

    const track = screen.getByRole("progressbar", { name: "Hull 10 of 12" });
    expect(boxes(track)).toHaveLength(12);
    expect(crossedBoxes(track)).toHaveLength(2);
    expect(track).toHaveAttribute("aria-valuenow", "10");
    expect(track).toHaveAttribute("aria-valuemin", "0");
    expect(track).toHaveAttribute("aria-valuemax", "12");
  });

  it("crosses no box at full strength", () => {
    render(<DamageTrack label="Crew" current={10} max={10} />);

    const track = screen.getByRole("progressbar", { name: "Crew 10 of 10" });
    expect(boxes(track)).toHaveLength(10);
    expect(crossedBoxes(track)).toHaveLength(0);
  });

  it("marks each lost box with an X, not colour alone", () => {
    render(<DamageTrack label="Rigging" current={9} max={10} />);

    const track = screen.getByRole("progressbar", { name: "Rigging 9 of 10" });
    expect(crossedBoxes(track)[0].querySelector("svg")).not.toBeNull();
  });

  it("hides the boxes from screen readers", () => {
    render(<DamageTrack label="Hull" current={10} max={12} />);

    const track = screen.getByRole("progressbar", { name: "Hull 10 of 12" });
    expect(track.querySelector(".damage-track-boxes")).toHaveAttribute("aria-hidden", "true");
  });

  it("shows None instead of boxes for a max of 0", () => {
    render(<DamageTrack label="Marines" current={0} max={0} />);

    const track = screen.getByRole("progressbar", { name: "Marines 0 of 0" });
    expect(within(track).getByText("None")).toBeInTheDocument();
    expect(boxes(track)).toHaveLength(0);
  });

  it("clamps a value above its max when drawing", () => {
    render(<DamageTrack label="Hull" current={14} max={12} />);

    const track = screen.getByRole("progressbar", { name: "Hull 14 of 12" });
    expect(boxes(track)).toHaveLength(12);
    expect(crossedBoxes(track)).toHaveLength(0);
  });
});

describe("ShipActionPanel damage tracks", () => {
  function renderPanel(overrides: Parameters<typeof makeShip>[0] = {}) {
    const ship = makeShip(overrides);
    render(
      <ShipActionPanel isOpen selectedShip={ship} game={makeGame()} onClose={() => {}} />
    );
  }

  it("shows a full ship's tracks against its real starting values", () => {
    renderPanel();

    for (const name of ["Hull 12 of 12", "Rigging 10 of 10", "Crew 10 of 10", "Marines 2 of 2"]) {
      expect(crossedBoxes(screen.getByRole("progressbar", { name }))).toHaveLength(0);
    }
  });

  it("crosses the hull boxes a damaged ship lost", () => {
    renderPanel({ hull: 10 });

    const hull = screen.getByRole("progressbar", { name: "Hull 10 of 12" });
    expect(hull).toHaveAttribute("aria-valuemax", "12");
    expect(crossedBoxes(hull)).toHaveLength(2);
  });
});

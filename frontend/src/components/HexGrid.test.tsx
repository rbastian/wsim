import { describe, it, expect } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { makeShip } from "../test/gamePageHarness";
import { HexGrid } from "./HexGrid";
import { RangeBandLegend } from "./RangeBandLegend";

// Facing N at the left edge, so hex (k, 5) is k hexes from the bow
const firer = makeShip({ bow_hex: { col: 0, row: 5 }, stern_hex: { col: 0, row: 6 } });
const arcHexes: [number, number][] = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((k) => [k, 5]);

function renderArc() {
  return render(
    <HexGrid width={12} height={12} ships={[firer]} arcShip={firer} arcHexes={arcHexes} />
  );
}

// The hex polygon drawn under the coordinate label "col,row"
function hexAt(container: HTMLElement, col: number, row: number): Element {
  const label = Array.from(container.querySelectorAll("text")).find(
    (text) => text.textContent === `${col},${row}`
  );
  const hex = label?.parentElement?.querySelector("polygon");
  if (!hex) throw new Error(`No hex polygon at ${col},${row}`);
  return hex;
}

describe("HexGrid range bands", () => {
  it("gives each arc hex its Hit Determination Table range band", () => {
    const { container } = renderArc();

    const bands = arcHexes.map(([col, row]) => hexAt(container, col, row).getAttribute("data-band"));

    expect(bands).toEqual(["1", "2", "3", "4", "5-6", "5-6", "7-10", "7-10", "7-10", "7-10"]);
  });

  it("marks arc hexes beyond range 5 as rigging only", () => {
    const { container } = renderArc();

    const riggingOnly = arcHexes.map(([col, row]) =>
      hexAt(container, col, row).getAttribute("data-rigging-only")
    );

    expect(riggingOnly).toEqual([
      null, null, null, null, null, "true", "true", "true", "true", "true",
    ]);
  });

  it("fades the arc from range 1 outward", () => {
    const { container } = renderArc();

    const alphas = [1, 2, 3, 4, 5, 7].map((k) => {
      const fill = hexAt(container, k, 5).getAttribute("fill") ?? "";
      return Number(fill.match(/rgba\([^)]*,\s*([\d.]+)\)/)?.[1]);
    });

    expect(alphas).toEqual([0.55, 0.45, 0.36, 0.28, 0.2, 0.14]);
  });

  it("leaves hexes outside the arc without a band", () => {
    const { container } = renderArc();

    expect(hexAt(container, 1, 4).getAttribute("data-band")).toBeNull();
    expect(hexAt(container, 1, 4).getAttribute("data-rigging-only")).toBeNull();
    expect(container.querySelectorAll("[data-band]")).toHaveLength(arcHexes.length);
  });

  it("draws the hatch over each rigging-only hex", () => {
    const { container } = renderArc();

    expect(container.querySelectorAll('[data-rigging-hatch]')).toHaveLength(5);
  });
});

describe("RangeBandLegend", () => {
  it("names the six range bands and the rigging-only hatch", () => {
    render(<RangeBandLegend />);

    const legend = screen.getByRole("list", { name: "Range bands" });
    const items = within(legend).getAllByRole("listitem").map((item) => item.textContent);
    expect(items).toEqual([
      "Range 1",
      "Range 2",
      "Range 3",
      "Range 4",
      "Range 5-6",
      "Range 7-10",
      "Hatched: rigging only, beyond range 5",
    ]);
  });
});

describe("HexGrid rake marker", () => {
  const raked = makeShip({
    id: "p2_raked",
    name: "Vengeur",
    side: "P2",
    bow_hex: { col: 3, row: 5 },
    stern_hex: { col: 3, row: 6 },
  });
  const plain = makeShip({
    id: "p2_plain",
    name: "Brave",
    side: "P2",
    bow_hex: { col: 6, row: 5 },
    stern_hex: { col: 6, row: 6 },
  });

  it("marks only the ships in rakeTargets", () => {
    render(
      <HexGrid
        width={12}
        height={12}
        ships={[firer, raked, plain]}
        validTargets={[raked.id, plain.id]}
        rakeTargets={[raked.id]}
      />
    );

    const rakedShip = screen.getByRole("button", { name: /^Vengeur,/ });
    expect(rakedShip).toHaveAccessibleName(/, can be raked$/);
    expect(within(rakedShip).getByText("Rake")).toBeInTheDocument();
    const plainShip = screen.getByRole("button", { name: /^Brave,/ });
    expect(plainShip).not.toHaveAccessibleName(/can be raked/);
    expect(within(plainShip).queryByText("Rake")).not.toBeInTheDocument();
  });
});

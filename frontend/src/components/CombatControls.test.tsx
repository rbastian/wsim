import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { api } from "../api/client";
import { makeGame, makeShip } from "../test/gamePageHarness";
import type { BroadsideArcResponse, CombatPreviewResponse, Game, Ship } from "../types/game";
import { CombatControls } from "./CombatControls";

vi.mock("../api/client");

const mockedApi = vi.mocked(api);

// The firing ship has its bow at (3, 3) and its stern at (3, 4)
const firer = makeShip();

function enemy(id: string, name: string, bow: [number, number], stern: [number, number]): Ship {
  return makeShip({
    id,
    name,
    side: "P2",
    bow_hex: { col: bow[0], row: bow[1] },
    stern_hex: { col: stern[0], row: stern[1] },
    facing: "S",
  });
}

// Range 2 from the firer
const vengeur = enemy("p2_vengeur", "Vengeur", [5, 3], [5, 2]);
const brave = enemy("p2_brave", "Brave", [1, 3], [1, 2]);
// Range 6 from the firer
const hercule = enemy("p2_hercule", "Hercule", [9, 3], [9, 2]);

function combatGame(enemies: Ship[], overrides: Partial<Game> = {}): Game {
  const ships = Object.fromEntries([firer, ...enemies].map((s) => [s.id, s]));
  return makeGame({ phase: "combat", ships, ...overrides });
}

function arc(inArc: Ship[], valid: Ship[], raking: Ship[] = []): BroadsideArcResponse {
  return {
    arc_hexes: [],
    ships_in_arc: inArc.map((s) => s.id),
    valid_targets: valid.map((s) => s.id),
    raking_targets: raking.map((s) => s.id),
    closest_distance: null,
  };
}

// Stable callbacks, as GamePage passes them: a new onClearArc resets the selections
const noop = () => {};

function controls(game: Game, arcData: BroadsideArcResponse) {
  return (
    <CombatControls
      ship={firer}
      game={game}
      onGameUpdate={noop}
      onBroadsideSelected={noop}
      onClearArc={noop}
      arcData={arcData}
    />
  );
}

function renderControls(enemies: Ship[], arcData: BroadsideArcResponse) {
  return render(controls(combatGame(enemies), arcData));
}

function preview(overrides: Partial<CombatPreviewResponse> = {}): CombatPreviewResponse {
  return {
    range: 3,
    guns_firing: 10,
    rake: false,
    initial: false,
    base_table: 1,
    shifts: [{ label: "Crack", value: 1 }],
    final_table: 2,
    ...overrides,
  };
}

async function selectTarget(name: string) {
  const user = userEvent.setup();
  await user.click(screen.getByRole("radio", { name: /Port broadside/ }));
  await user.click(screen.getByRole("button", { name: new RegExp(`^Target ${name},`) }));
  return user;
}

beforeEach(() => {
  vi.clearAllMocks();
  mockedApi.getCombatPreview.mockResolvedValue(preview());
});

describe("CombatControls aim beyond range 5", () => {
  it("switches aim to rigging and disables hull with the note", async () => {
    renderControls([hercule], arc([hercule], [hercule]));

    await selectTarget("Hercule");

    expect(screen.getByRole("radio", { name: "Rigging" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("radio", { name: "Hull" })).toBeDisabled();
    expect(screen.getByText("Rigging only beyond range 5")).toBeInTheDocument();
  });

  it("enables hull again in range and keeps the aim as it is", async () => {
    renderControls([vengeur, hercule], arc([vengeur, hercule], [vengeur, hercule]));

    const user = await selectTarget("Hercule");
    await user.click(screen.getByRole("button", { name: /^Target Vengeur,/ }));

    expect(screen.getByRole("radio", { name: "Hull" })).toBeEnabled();
    expect(screen.getByRole("radio", { name: "Rigging" })).toHaveAttribute("aria-checked", "true");
    expect(screen.queryByText("Rigging only beyond range 5")).not.toBeInTheDocument();
  });

  it("leaves hull aim within range 5", async () => {
    renderControls([vengeur], arc([vengeur], [vengeur]));

    await selectTarget("Vengeur");

    expect(screen.getByRole("radio", { name: "Hull" })).toBeEnabled();
    expect(screen.getByRole("radio", { name: "Hull" })).toHaveAttribute("aria-checked", "true");
  });
});

describe("CombatControls fire preview", () => {
  it("asks for the preview of the chosen broadside and target", async () => {
    renderControls([vengeur], arc([vengeur], [vengeur]));

    await selectTarget("Vengeur");

    expect(mockedApi.getCombatPreview).toHaveBeenCalledWith(
      "test-game",
      1,
      "p1_frigate",
      "L",
      "p2_vengeur"
    );
  });

  it("shows the range, guns, table, base and shifts", async () => {
    renderControls([vengeur], arc([vengeur], [vengeur]));

    await selectTarget("Vengeur");

    expect(
      await screen.findByText("Range 3, 10 guns, Table 2 (base 1, Crack +1)")
    ).toBeInTheDocument();
  });

  it("says when the broadside rakes", async () => {
    mockedApi.getCombatPreview.mockResolvedValue(preview({ rake: true, base_table: 2, final_table: 3 }));
    renderControls([vengeur], arc([vengeur], [vengeur]));

    await selectTarget("Vengeur");

    expect(
      await screen.findByText("Range 3, 10 guns, Table 3 (base 2, Crack +1), raking")
    ).toBeInTheDocument();
    expect(screen.getByText("RAKE")).toBeInTheDocument();
  });

  it("says a raking initial broadside does not use the rake bonus", async () => {
    mockedApi.getCombatPreview.mockResolvedValue(
      preview({
        range: 2,
        rake: true,
        initial: true,
        base_table: 2,
        shifts: [{ label: "Initial broadside", value: 1 }],
        final_table: 3,
      })
    );
    renderControls([vengeur], arc([vengeur], [vengeur], [vengeur]));

    await selectTarget("Vengeur");

    expect(
      await screen.findByText(
        "Range 2, 10 guns, Table 3 (base 2, Initial broadside +1), initial broadside " +
          "(rake bonus not used: initial broadside)"
      )
    ).toBeInTheDocument();
    expect(screen.queryByText("RAKE")).not.toBeInTheDocument();
  });

  it("shows no RAKE tag for a plain broadside", async () => {
    renderControls([vengeur], arc([vengeur], [vengeur]));

    await selectTarget("Vengeur");

    await screen.findByText("Range 3, 10 guns, Table 2 (base 1, Crack +1)");
    expect(screen.queryByText("RAKE")).not.toBeInTheDocument();
  });

  it("says when it is the initial broadside", async () => {
    mockedApi.getCombatPreview.mockResolvedValue(
      preview({
        range: 2,
        initial: true,
        base_table: 2,
        shifts: [
          { label: "Crack", value: 1 },
          { label: "Initial broadside", value: 1 },
        ],
        final_table: 4,
      })
    );
    renderControls([vengeur], arc([vengeur], [vengeur]));

    await selectTarget("Vengeur");

    expect(
      await screen.findByText(
        "Range 2, 10 guns, Table 4 (base 2, Crack +1, Initial broadside +1), initial broadside"
      )
    ).toBeInTheDocument();
  });

  it("shows an automatic miss", async () => {
    mockedApi.getCombatPreview.mockResolvedValue(
      preview({ range: 9, base_table: -2, final_table: null })
    );
    renderControls([hercule], arc([hercule], [hercule]));

    await selectTarget("Hercule");

    expect(await screen.findByText("Range 9, 10 guns, Table -1: automatic miss")).toBeInTheDocument();
  });

  it("keeps the raking context on a raking automatic miss", async () => {
    mockedApi.getCombatPreview.mockResolvedValue(
      preview({ range: 4, guns_firing: 2, rake: true, base_table: -3, final_table: null })
    );
    renderControls([vengeur], arc([vengeur], [vengeur], [vengeur]));

    await selectTarget("Vengeur");

    expect(
      await screen.findByText("Range 4, 2 guns, Table -2: automatic miss, raking")
    ).toBeInTheDocument();
    expect(screen.getByText("RAKE")).toBeInTheDocument();
  });

  it("keeps the rake bonus note on a raking initial automatic miss", async () => {
    mockedApi.getCombatPreview.mockResolvedValue(
      preview({
        range: 4,
        guns_firing: 2,
        rake: true,
        initial: true,
        base_table: -2,
        shifts: [{ label: "Initial broadside", value: 1 }],
        final_table: null,
      })
    );
    renderControls([vengeur], arc([vengeur], [vengeur], [vengeur]));

    await selectTarget("Vengeur");

    expect(
      await screen.findByText(
        "Range 4, 2 guns, Table -1: automatic miss, initial broadside " +
          "(rake bonus not used: initial broadside)"
      )
    ).toBeInTheDocument();
    expect(screen.queryByText("RAKE")).not.toBeInTheDocument();
  });

  it("shows nothing when the preview fails", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    mockedApi.getCombatPreview.mockRejectedValue(new Error("Server down"));
    const { container } = renderControls([vengeur], arc([vengeur], [vengeur]));

    await selectTarget("Vengeur");
    await waitFor(() => expect(console.error).toHaveBeenCalled());

    expect(container.querySelector("#combat-preview")).toBeNull();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("drops a preview that arrives after another target was chosen", async () => {
    let resolveFirst: (value: CombatPreviewResponse) => void = () => {};
    mockedApi.getCombatPreview
      .mockReturnValueOnce(new Promise((resolve) => (resolveFirst = resolve)))
      .mockResolvedValueOnce(preview({ range: 2, base_table: 4, final_table: 5 }));
    renderControls([vengeur, brave], arc([vengeur, brave], [vengeur, brave]));

    const user = await selectTarget("Vengeur");
    await user.click(screen.getByRole("button", { name: /^Target Brave,/ }));
    expect(await screen.findByText(/Table 5 /)).toBeInTheDocument();
    await act(async () => resolveFirst(preview({ range: 2, base_table: 0, final_table: 1 })));

    expect(screen.queryByText(/Table 1 /)).not.toBeInTheDocument();
    expect(screen.getByText(/Table 5 /)).toBeInTheDocument();
  });

  it("drops the old preview when the same target is chosen again and the retry fails", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    let rejectRetry: (reason: Error) => void = () => {};
    mockedApi.getCombatPreview
      .mockResolvedValueOnce(preview())
      .mockReturnValueOnce(new Promise((_, reject) => (rejectRetry = reject)));
    const { container } = renderControls([vengeur], arc([vengeur], [vengeur]));

    const user = await selectTarget("Vengeur");
    await screen.findByText(/^Range 3, 10 guns/);
    await user.click(screen.getByRole("radio", { name: /Port broadside/ }));
    await user.click(screen.getByRole("button", { name: /^Target Vengeur,/ }));

    expect(mockedApi.getCombatPreview).toHaveBeenCalledTimes(2);
    expect(container.querySelector("#combat-preview")).toBeNull();
    await act(async () => rejectRetry(new Error("Server down")));
    expect(container.querySelector("#combat-preview")).toBeNull();
  });

  it("keeps the preview when the chosen target is clicked again", async () => {
    renderControls([vengeur], arc([vengeur], [vengeur]));

    const user = await selectTarget("Vengeur");
    await screen.findByText(/^Range 3, 10 guns/);
    await user.click(screen.getByRole("button", { name: /^Target Vengeur,/ }));

    expect(mockedApi.getCombatPreview).toHaveBeenCalledTimes(1);
    expect(screen.getByText(/^Range 3, 10 guns/)).toBeInTheDocument();
  });

  it("does not ask again when a poll brings a new game", async () => {
    const arcData = arc([vengeur], [vengeur]);
    const { rerender } = render(controls(combatGame([vengeur]), arcData));

    await selectTarget("Vengeur");
    await screen.findByText(/^Range 3, 10 guns/);
    rerender(controls(combatGame([vengeur], { revision: 5 }), arcData));

    expect(mockedApi.getCombatPreview).toHaveBeenCalledTimes(1);
    expect(screen.getByText(/^Range 3, 10 guns/)).toBeInTheDocument();
  });
});

describe("CombatControls target list", () => {
  it("measures and sorts targets ship to ship", async () => {
    // Bow to bow 3 hexes, but its stern at (5, 2) is 2 from the firer's bow
    const sternNear = enemy("p2_stern", "Sterling", [5, 1], [5, 2]);
    const farther = enemy("p2_far", "Farther", [6, 3], [6, 2]);
    render(controls(combatGame([farther, sternNear]), arc([farther, sternNear], [sternNear])));

    await userEvent.setup().click(screen.getByRole("radio", { name: /Port broadside/ }));

    const labels = screen
      .getAllByRole("button", { name: /^Target / })
      .map((button) => button.getAttribute("aria-label")?.split(", Hull")[0]);
    expect(labels).toEqual(["Target Sterling, 2 hexes away", "Target Farther, 3 hexes away"]);
  });

  it("says an enemy no gun can reach is out of reach, not farther", async () => {
    renderControls([vengeur], arc([vengeur], []));

    await userEvent.setup().click(screen.getByRole("radio", { name: /Port broadside/ }));

    expect(screen.getByText("Out of reach of this broadside")).toBeInTheDocument();
    expect(screen.queryByText("Not closest target")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Target Vengeur,/ })).toBeDisabled();
  });

  it("says an enemy behind a nearer valid target is not the closest target", async () => {
    renderControls([vengeur, hercule], arc([vengeur, hercule], [vengeur]));

    await userEvent.setup().click(screen.getByRole("radio", { name: /Port broadside/ }));

    expect(screen.getByText("Not closest target")).toBeInTheDocument();
    expect(screen.queryByText("Out of reach of this broadside")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Target Hercule,/ })).toHaveAccessibleName(
      /not valid - not closest target$/
    );
  });

  it("marks a target this broadside would rake", async () => {
    renderControls([vengeur, brave], arc([vengeur, brave], [vengeur, brave], [vengeur]));

    await userEvent.setup().click(screen.getByRole("radio", { name: /Port broadside/ }));

    const raked = screen.getByRole("button", { name: /^Target Vengeur,/ });
    expect(raked).toHaveAccessibleName(/, valid target, rake$/);
    expect(within(raked).getByText("Rake")).toBeInTheDocument();
    const plain = screen.getByRole("button", { name: /^Target Brave,/ });
    expect(plain).toHaveAccessibleName(/, valid target$/);
    expect(within(plain).queryByText("Rake")).not.toBeInTheDocument();
  });

  it("shows the range band legend with the arc", async () => {
    renderControls([vengeur], arc([vengeur], [vengeur]));
    expect(screen.queryByRole("list", { name: "Range bands" })).not.toBeInTheDocument();

    await userEvent.setup().click(screen.getByRole("radio", { name: /Port broadside/ }));

    expect(screen.getByRole("list", { name: "Range bands" })).toBeInTheDocument();
  });
});

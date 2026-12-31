import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { api } from "../api/client";
import { makeGame } from "../test/gamePageHarness";
import { PlanningControls } from "./PlanningControls";

vi.mock("../api/client");

const mockedApi = vi.mocked(api);

async function submitTyped(text: string) {
  const user = userEvent.setup();
  const game = makeGame();
  mockedApi.submitOrders.mockResolvedValue({ state: game } as Awaited<ReturnType<typeof api.submitOrders>>);
  render(<PlanningControls ship={game.ships.p1_frigate} game={game} onGameUpdate={() => {}} />);

  await user.type(screen.getByRole("textbox", { name: "Movement orders input" }), text);
  await user.click(screen.getByRole("button", { name: "Submit movement orders" }));
  await waitFor(() => expect(mockedApi.submitOrders).toHaveBeenCalledTimes(1));

  const [, , request] = mockedApi.submitOrders.mock.calls[0];
  return request.orders.find((o) => o.ship_id === "p1_frigate")?.movement_string;
}

describe("PlanningControls order submission", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("sends a lower-case order in upper case", async () => {
    expect(await submitTyped("l2")).toBe("L2");
  });

  it("sends an order without its surrounding spaces", async () => {
    expect(await submitTyped(" 3 ")).toBe("3");
  });
});

describe("PlanningControls movement draft", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  function withP1Order(movement: string, revision: number) {
    return makeGame({
      revision,
      p1_orders: {
        turn_number: 1,
        side: "P1",
        orders: [{ ship_id: "p1_frigate", movement_string: movement }],
        ready: false,
      },
    });
  }

  function controls(game: ReturnType<typeof makeGame>) {
    return <PlanningControls ship={game.ships.p1_frigate} game={game} onGameUpdate={() => {}} />;
  }

  function input() {
    return screen.getByRole("textbox", { name: "Movement orders input" });
  }

  it("keeps a typed draft when a poll returns the same submitted orders", async () => {
    const user = userEvent.setup();
    const { rerender } = render(controls(withP1Order("2", 1)));
    expect(input()).toHaveValue("2");

    await user.clear(input());
    await user.type(input(), "L1");
    rerender(controls(withP1Order("2", 2)));

    expect(input()).toHaveValue("L1");
  });

  it("shows the submitted order when that ship's order changes", async () => {
    const user = userEvent.setup();
    const { rerender } = render(controls(withP1Order("2", 1)));

    await user.clear(input());
    await user.type(input(), "L1");
    rerender(controls(withP1Order("R3", 2)));

    expect(input()).toHaveValue("R3");
  });
});

describe("PlanningControls wind attitude", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  function input() {
    return screen.getByRole("textbox", { name: "Movement orders input" });
  }

  function submitButton() {
    return screen.getByRole("button", { name: "Submit movement orders" });
  }

  it("shows the attitude and allowance from the ship's facing and the wind", () => {
    // Facing S with the wind from N: the wind is dead astern, attitude B, speed 4 - 1
    const game = makeGame({ wind_direction: "N" });
    game.ships.p1_frigate.facing = "S";
    render(<PlanningControls ship={game.ships.p1_frigate} game={game} onGameUpdate={() => {}} />);

    expect(screen.getByText("Attitude B: 3 movement factors")).toBeInTheDocument();
  });

  it("shows attitude A with the full battle sail speed", () => {
    // Facing N with the wind from SE: the wind is 120 degrees off the bow
    const game = makeGame({ wind_direction: "SE" });
    render(<PlanningControls ship={game.ships.p1_frigate} game={game} onGameUpdate={() => {}} />);

    expect(screen.getByText("Attitude A: 4 movement factors")).toBeInTheDocument();
    expect(
      screen.getByText("Each hex and each turn costs 1; one turn per hex; turning into the wind stops the ship.")
    ).toBeInTheDocument();
  });

  it("shows an illegal order's reason and disables Submit", async () => {
    const user = userEvent.setup();
    const game = makeGame();
    render(<PlanningControls ship={game.ships.p1_frigate} game={game} onGameUpdate={() => {}} />);

    await user.type(input(), "ll1");

    const alert = screen.getByRole("alert");
    expect(alert).toHaveAttribute("id", "movement-validation");
    expect(alert).toHaveTextContent("One turn per hex: move at least one hex between turns");
    expect(input()).toHaveAttribute("aria-invalid", "true");
    expect(submitButton()).toBeDisabled();
    expect(screen.queryByText("Valid movement notation")).toBeNull();
  });

  it("refuses an order over the allowance", async () => {
    const user = userEvent.setup();
    // Far enough from the north edge that all 5 hexes stay on the map
    const game = makeGame({ map_height: 20 });
    game.ships.p1_frigate.bow_hex = { col: 3, row: 10 };
    game.ships.p1_frigate.stern_hex = { col: 3, row: 11 };
    render(<PlanningControls ship={game.ships.p1_frigate} game={game} onGameUpdate={() => {}} />);

    await user.type(input(), "5");

    expect(screen.getByRole("alert")).toHaveTextContent("Attitude A allows 4 movement factors; this order uses 5");
    expect(submitButton()).toBeDisabled();
  });

  it("submits a legal order", async () => {
    expect(await submitTyped("L1R1")).toBe("L1R1");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  function renderWithPreview(battleSailSpeed?: number) {
    const user = userEvent.setup();
    const onPreviewPath = vi.fn();
    const game = makeGame();
    if (battleSailSpeed !== undefined) game.ships.p1_frigate.battle_sail_speed = battleSailSpeed;
    render(
      <PlanningControls ship={game.ships.p1_frigate} game={game} onGameUpdate={() => {}} onPreviewPath={onPreviewPath} />
    );
    return { user, onPreviewPath };
  }

  it("clears the path preview when an order becomes illegal", async () => {
    // Attitude A at speed 2: '1' is legal, '12' uses 3 factors and is refused
    const { user, onPreviewPath } = renderWithPreview(2);

    await user.type(input(), "1");
    expect(onPreviewPath).toHaveBeenLastCalledWith("p1_frigate", "1");

    await user.type(input(), "2");
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(onPreviewPath).toHaveBeenLastCalledWith(null, "");
  });

  it("does not preview an illegal order when the box regains focus", async () => {
    const { user, onPreviewPath } = renderWithPreview(2);

    await user.type(input(), "12");
    await user.tab();
    onPreviewPath.mockClear();
    await user.click(input());

    expect(onPreviewPath).toHaveBeenLastCalledWith(null, "");
  });

  it("previews a legal order when the box regains focus", async () => {
    const { user, onPreviewPath } = renderWithPreview();

    await user.type(input(), "2");
    await user.tab();
    onPreviewPath.mockClear();
    await user.click(input());

    expect(onPreviewPath).toHaveBeenLastCalledWith("p1_frigate", "2");
  });

  it("shows no attitude line for a fouled ship", () => {
    const game = makeGame();
    game.ships.p1_frigate.fouled = true;
    render(<PlanningControls ship={game.ships.p1_frigate} game={game} onGameUpdate={() => {}} />);

    expect(screen.getByText("Fouled: cannot move or turn")).toBeInTheDocument();
    expect(screen.queryByText(/^Attitude /)).toBeNull();
  });

  it("shows no attitude line for a struck ship", () => {
    const game = makeGame();
    game.ships.p1_frigate.struck = true;
    render(<PlanningControls ship={game.ships.p1_frigate} game={game} onGameUpdate={() => {}} />);

    expect(screen.queryByText(/^Attitude /)).toBeNull();
  });
});

describe("PlanningControls map edges", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  function input() {
    return screen.getByRole("textbox", { name: "Movement orders input" });
  }

  function submitButton() {
    return screen.getByRole("button", { name: /movement orders$/ });
  }

  it("refuses a turn that swings the stern off the map, like a wind rule", async () => {
    const user = userEvent.setup();
    const game = makeGame();
    // p1 at the east edge of the 10-column map, facing N: turning L puts the stern in column 10
    game.ships.p1_frigate.bow_hex = { col: 9, row: 4 };
    game.ships.p1_frigate.stern_hex = { col: 9, row: 5 };
    render(<PlanningControls ship={game.ships.p1_frigate} game={game} onGameUpdate={() => {}} />);

    await user.type(input(), "L");

    expect(screen.getByRole("alert")).toHaveTextContent("A turn here would swing the stern off the map");
    expect(submitButton()).toBeDisabled();
  });

  it("warns, without blocking, of an order that sails the ship off the map", async () => {
    const user = userEvent.setup();
    const game = makeGame();
    const onPreviewPath = vi.fn();
    // p1 at (3, 3) facing N: 5 hexes north leave the map after row 0, within the allowance
    render(
      <PlanningControls
        ship={game.ships.p1_frigate}
        game={game}
        onGameUpdate={() => {}}
        onPreviewPath={onPreviewPath}
      />
    );

    await user.type(input(), "5");

    expect(screen.getByRole("status")).toHaveTextContent(
      "This order sails HMS Swift off the map; she will leave the battle."
    );
    expect(screen.queryByRole("alert")).toBeNull();
    expect(submitButton()).toBeEnabled();
    expect(onPreviewPath).toHaveBeenLastCalledWith("p1_frigate", "5");
  });

  it("lets a ready side edit and resubmit its order, which clears ready", async () => {
    const user = userEvent.setup();
    const ready = makeGame({
      p1_orders: {
        turn_number: 1,
        side: "P1",
        orders: [{ ship_id: "p1_frigate", movement_string: "1" }],
        ready: true,
      },
    });
    const resubmitted = makeGame({
      revision: ready.revision + 1,
      p1_orders: { ...ready.p1_orders!, orders: [{ ship_id: "p1_frigate", movement_string: "2" }], ready: false },
    });
    mockedApi.submitOrders.mockResolvedValue({ state: resubmitted } as Awaited<ReturnType<typeof api.submitOrders>>);
    const onGameUpdate = vi.fn();
    const { rerender } = render(
      <PlanningControls ship={ready.ships.p1_frigate} game={ready} onGameUpdate={onGameUpdate} />
    );

    expect(input()).toBeEnabled();
    await user.clear(input());
    await user.type(input(), "2");
    await user.click(screen.getByRole("button", { name: "Update movement orders" }));

    await waitFor(() => expect(mockedApi.submitOrders).toHaveBeenCalledTimes(1));
    expect(mockedApi.submitOrders.mock.calls[0][2].orders).toEqual([
      { ship_id: "p1_frigate", movement_string: "2" },
    ]);
    expect(onGameUpdate).toHaveBeenCalledWith(resubmitted);

    rerender(<PlanningControls ship={resubmitted.ships.p1_frigate} game={resubmitted} onGameUpdate={onGameUpdate} />);
    expect(screen.getByRole("button", { name: "Mark orders as ready" })).toBeEnabled();
  });
});

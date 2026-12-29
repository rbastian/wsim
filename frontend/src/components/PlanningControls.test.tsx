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

  function renderControls(game: ReturnType<typeof makeGame>) {
    return render(
      <PlanningControls ship={game.ships.p1_frigate} game={game} onGameUpdate={() => {}} />
    );
  }

  function input() {
    return screen.getByRole("textbox", { name: "Movement orders input" });
  }

  it("keeps a typed draft when a poll returns the same submitted orders", async () => {
    const user = userEvent.setup();
    const { rerender } = renderControls(withP1Order("2", 1));
    expect(input()).toHaveValue("2");

    await user.clear(input());
    await user.type(input(), "L1");
    const polled = withP1Order("2", 2);
    rerender(<PlanningControls ship={polled.ships.p1_frigate} game={polled} onGameUpdate={() => {}} />);

    expect(input()).toHaveValue("L1");
  });

  it("shows the submitted order when that ship's order changes", async () => {
    const user = userEvent.setup();
    const { rerender } = renderControls(withP1Order("2", 1));

    await user.clear(input());
    await user.type(input(), "L1");
    const polled = withP1Order("R3", 2);
    rerender(<PlanningControls ship={polled.ships.p1_frigate} game={polled} onGameUpdate={() => {}} />);

    expect(input()).toHaveValue("R3");
  });
});

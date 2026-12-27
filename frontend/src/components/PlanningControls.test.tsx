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

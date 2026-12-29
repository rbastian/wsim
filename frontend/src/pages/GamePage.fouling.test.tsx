import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { api } from "../api/client";
import { makeEvent, makeGame, makeShip, renderGamePage } from "../test/gamePageHarness";
import type { Game } from "../types/game";

vi.mock("../api/client");

const mockedApi = vi.mocked(api);

const SWIFT = "HMS Swift";
const VENGEUR = "FS Vengeur";
const BRAVE = "FS Brave";

// Turn 2, HMS Swift and FS Vengeur fouled on turn 1
function fouledGame(overrides: Partial<Game> = {}): Game {
  const game = makeGame({ turn_number: 2, ...overrides });
  game.ships.p1_frigate.fouled = true;
  game.ships.p1_frigate.fouled_with = { p2_frigate: 1 };
  game.ships.p2_frigate.fouled = true;
  game.ships.p2_frigate.fouled_with = { p1_frigate: 1 };
  return game;
}

// HMS Swift fouled with both FS Vengeur and FS Brave; the scenario lists Vengeur before Brave
function threeShipGame(overrides: Partial<Game> = {}): Game {
  const base = fouledGame(overrides);
  const brave = makeShip({
    id: "p2_brig",
    name: BRAVE,
    side: "P2",
    bow_hex: { col: 4, row: 5 },
    stern_hex: { col: 4, row: 6 },
    fouled: true,
    fouled_with: { p1_frigate: 1 },
  });
  base.ships.p1_frigate.fouled_with = { p2_brig: 1, p2_frigate: 1 };
  return { ...base, ships: { ...base.ships, [brave.id]: brave } };
}

function shipPanel() {
  return document.getElementById("ship-actions") as HTMLElement;
}

function liveRegion() {
  return document.getElementById("sr-live-region") as HTMLElement;
}

async function findUnfoulingPanel() {
  return screen.findByRole("complementary", { name: "Unfouling panel" });
}

function queryUnfoulingPanel() {
  return screen.queryByRole("complementary", { name: "Unfouling panel" });
}

function pairRow(panel: HTMLElement, ship: string, partner: string) {
  return within(panel).getByRole("group", { name: `${ship} fouled with ${partner}` });
}

describe("GamePage fouled status", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("marks a fouled ship on the map and in its panel", async () => {
    const user = userEvent.setup();
    mockedApi.getGame.mockResolvedValue(fouledGame());
    renderGamePage();

    const swift = await screen.findByRole("button", { name: /^HMS Swift, P1/ });
    expect(swift).toHaveAccessibleName(expect.stringContaining(`fouled with ${VENGEUR}`));
    expect(within(swift).getByTestId("fouled-badge")).toBeInTheDocument();

    await user.click(swift);
    expect(within(shipPanel()).getByText(`Fouled with ${VENGEUR}`)).toBeInTheDocument();
  });

  it("lists two partners in the scenario's ship order", async () => {
    const user = userEvent.setup();
    mockedApi.getGame.mockResolvedValue(threeShipGame());
    renderGamePage();

    const swift = await screen.findByRole("button", { name: /^HMS Swift, P1/ });
    expect(swift).toHaveAccessibleName(
      expect.stringContaining(`fouled with ${VENGEUR}, ${BRAVE}`)
    );

    await user.click(swift);
    expect(
      within(shipPanel()).getByText(`Fouled with ${VENGEUR}, ${BRAVE}`)
    ).toBeInTheDocument();
  });

  it("hides the badge of a struck ship but still names its partner in the panel", async () => {
    const user = userEvent.setup();
    const game = fouledGame();
    game.ships.p1_frigate.struck = true;
    mockedApi.getGame.mockResolvedValue(game);
    renderGamePage();

    const swift = await screen.findByRole("button", { name: /^HMS Swift, P1/ });
    expect(within(swift).queryByTestId("fouled-badge")).toBeNull();

    await user.click(swift);
    expect(within(shipPanel()).getByText(`Fouled with ${VENGEUR}`)).toBeInTheDocument();
  });

  it("shows no fouled line or badge for a ship that is not fouled", async () => {
    const user = userEvent.setup();
    mockedApi.getGame.mockResolvedValue(makeGame());
    renderGamePage();

    const swift = await screen.findByRole("button", { name: /^HMS Swift, P1/ });
    expect(swift).not.toHaveAccessibleName(/fouled/);
    expect(within(swift).queryByTestId("fouled-badge")).toBeNull();

    await user.click(swift);
    expect(within(shipPanel()).queryByText(/Fouled with/)).toBeNull();
  });
});

describe("GamePage orders for a fouled ship", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("locks the order at 0 and submits 0 even over a stored order", async () => {
    const user = userEvent.setup();
    const game = fouledGame({
      p1_orders: {
        turn_number: 2,
        side: "P1",
        orders: [{ ship_id: "p1_frigate", movement_string: "2" }],
        ready: false,
      },
    });
    mockedApi.getGame.mockResolvedValue(game);
    mockedApi.submitOrders.mockResolvedValue({ state: game, orders_submitted: true });
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1/ }));
    const panel = shipPanel();
    const input = within(panel).getByRole("textbox", { name: /movement orders/i });
    expect(input).toBeDisabled();
    expect(input).toHaveValue("0");
    expect(within(panel).getByText("Fouled: cannot move or turn")).toBeInTheDocument();

    const submit = within(panel).getByRole("button", { name: /update movement orders/i });
    expect(submit).toBeEnabled();
    await user.click(submit);

    expect(mockedApi.submitOrders).toHaveBeenCalledWith("test-game", 2, {
      side: "P1",
      orders: [{ ship_id: "p1_frigate", movement_string: "0" }],
    });
  });

  it("enables Submit at once for a fouled ship with no stored order", async () => {
    const user = userEvent.setup();
    mockedApi.getGame.mockResolvedValue(fouledGame());
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1/ }));
    expect(
      within(shipPanel()).getByRole("button", { name: "Submit movement orders" })
    ).toBeEnabled();
  });
});

describe("GamePage unfouling phase", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows the panel without a selected ship and sends an attempt", async () => {
    const user = userEvent.setup();
    const game = fouledGame({ phase: "unfouling" });
    mockedApi.getGame.mockResolvedValue(game);
    mockedApi.attemptUnfouling.mockResolvedValue({ state: game, events: [] });
    renderGamePage();

    const panel = await findUnfoulingPanel();
    expect(pairRow(panel, VENGEUR, SWIFT)).toBeInTheDocument();
    const row = pairRow(panel, SWIFT, VENGEUR);
    await user.click(within(row).getByRole("checkbox", { name: "Cut one rigging square (+1)" }));
    await user.click(within(row).getByRole("button", { name: /Attempt to unfoul/ }));

    expect(mockedApi.attemptUnfouling).toHaveBeenCalledWith("test-game", 2, {
      ship_id: "p1_frigate",
      partner_ship_id: "p2_frigate",
      cut_rigging: true,
    });
  });

  it("does not list a pair that fouled this turn", async () => {
    const game = fouledGame({ phase: "unfouling" });
    game.ships.p1_frigate.fouled_with = { p2_frigate: 2 };
    game.ships.p2_frigate.fouled_with = { p1_frigate: 2 };
    mockedApi.getGame.mockResolvedValue(game);
    renderGamePage();

    const panel = await findUnfoulingPanel();
    expect(within(panel).queryByRole("group", { name: /fouled with/ })).toBeNull();
  });

  it("disables the checkbox with no rigging and after a cut this turn", async () => {
    const game = threeShipGame({
      phase: "unfouling",
      unfouling_attempts: [
        { ship_id: "p1_frigate", partner_ship_id: "p2_brig", cut_rigging: true },
      ],
    });
    game.ships.p2_frigate.rigging = 0;
    mockedApi.getGame.mockResolvedValue(game);
    renderGamePage();

    const panel = await findUnfoulingPanel();
    const cut = (ship: string, partner: string) =>
      within(pairRow(panel, ship, partner)).getByRole("checkbox");
    expect(cut(VENGEUR, SWIFT)).toBeDisabled();
    expect(cut(SWIFT, VENGEUR)).toBeDisabled();
    expect(cut(BRAVE, SWIFT)).toBeEnabled();
  });

  it("disables the attempt after one with that partner, for a struck ship and a done side", async () => {
    const game = threeShipGame({
      phase: "unfouling",
      unfouling_attempts: [
        { ship_id: "p1_frigate", partner_ship_id: "p2_brig", cut_rigging: false },
      ],
    });
    mockedApi.getGame.mockResolvedValue(game);
    const { unmount } = renderGamePage();

    let panel = await findUnfoulingPanel();
    const attempt = (ship: string, partner: string) =>
      within(pairRow(panel, ship, partner)).getByRole("button", { name: /Attempt to unfoul/ });
    expect(attempt(SWIFT, BRAVE)).toBeDisabled();
    expect(attempt(SWIFT, VENGEUR)).toBeEnabled();
    expect(attempt(VENGEUR, SWIFT)).toBeEnabled();
    unmount();

    const struckAndDone = threeShipGame({
      phase: "unfouling",
      unfouling_done: { P1: false, P2: true },
    });
    struckAndDone.ships.p1_frigate.struck = true;
    mockedApi.getGame.mockResolvedValue(struckAndDone);
    renderGamePage();

    panel = await findUnfoulingPanel();
    expect(attempt(SWIFT, VENGEUR)).toBeDisabled();
    expect(attempt(VENGEUR, SWIFT)).toBeDisabled();
    expect(attempt(BRAVE, SWIFT)).toBeDisabled();
  });

  it("finishes a side, shows a done side, and gives way to planning", async () => {
    const user = userEvent.setup();
    const game = fouledGame({ phase: "unfouling", unfouling_done: { P1: false, P2: true } });
    const planning: Game = {
      ...game,
      revision: 1,
      phase: "planning",
      unfouling_done: { P1: true, P2: true },
    };
    mockedApi.getGame.mockResolvedValue(game);
    mockedApi.finishUnfouling.mockResolvedValue({ state: planning });
    renderGamePage();

    const panel = await findUnfoulingPanel();
    expect(within(panel).getByRole("button", { name: "P2 done" })).toBeDisabled();
    await user.click(within(panel).getByRole("button", { name: /P1.*Done unfouling/ }));

    expect(mockedApi.finishUnfouling).toHaveBeenCalledWith("test-game", 2, "P1");
    await waitFor(() => expect(queryUnfoulingPanel()).toBeNull());
    expect(document.querySelector(".phase-badge")).toHaveTextContent(/^planning$/i);
  });

  it("shows the last result for a pair from the event log", async () => {
    const result = "HMS Swift tries to unfoul from FS Vengeur: rolled 2 and 3, total 5: the ships stay fouled.";
    const game = fouledGame({
      phase: "unfouling",
      event_log: [
        makeEvent({
          turn_number: 2,
          phase: "unfouling",
          event_type: "unfouling_attempt",
          summary: result,
          metadata: { ship_id: "p1_frigate", partner_ship_id: "p2_frigate", dice: [2, 3], modifiers: {}, total: 5 },
        }),
      ],
    });
    mockedApi.getGame.mockResolvedValue(game);
    renderGamePage();

    const panel = await findUnfoulingPanel();
    expect(within(pairRow(panel, SWIFT, VENGEUR)).getByText(new RegExp(result.slice(0, 30)))).toBeInTheDocument();
    expect(within(pairRow(panel, VENGEUR, SWIFT)).queryByText(/tries to unfoul/)).toBeNull();
  });

  it("colours the phase badge and disables the phase button", async () => {
    mockedApi.getGame.mockResolvedValue(fouledGame({ phase: "unfouling" }));
    renderGamePage();

    await findUnfoulingPanel();
    expect(document.querySelector(".phase-badge")).toHaveStyle({ background: "#6b4a9e" });
    const button = screen.getByRole("button", { name: "Finish unfouling in the panel" });
    expect(button).toHaveTextContent("Unfouling");
    expect(button).toBeDisabled();
  });

  it("shows an error's detail in the panel", async () => {
    const user = userEvent.setup();
    mockedApi.getGame.mockResolvedValue(fouledGame({ phase: "unfouling" }));
    mockedApi.attemptUnfouling.mockRejectedValue(new Error("HMS Swift has struck"));
    renderGamePage();

    const panel = await findUnfoulingPanel();
    await user.click(
      within(pairRow(panel, SWIFT, VENGEUR)).getByRole("button", { name: /Attempt to unfoul/ })
    );
    expect(await within(panel).findByText("HMS Swift has struck")).toBeInTheDocument();
  });

  it("announces an attempt's summary in the polite live region", async () => {
    const user = userEvent.setup();
    const summary = "HMS Swift tries to unfoul from FS Vengeur: rolled 6 and 5, total 11: the ships unfoul!";
    const game = fouledGame({ phase: "unfouling" });
    const attemptEvent = makeEvent({
      turn_number: 2,
      phase: "unfouling",
      event_type: "unfouling_attempt",
      summary,
      metadata: { ship_id: "p1_frigate", partner_ship_id: "p2_frigate", dice: [6, 5], modifiers: {}, total: 11 },
    });
    const unfouledEvent = makeEvent({
      turn_number: 2,
      phase: "unfouling",
      event_type: "unfouled",
      summary: "HMS Swift and FS Vengeur are no longer fouled",
    });
    const after: Game = {
      ...makeGame({ turn_number: 2, revision: 1 }),
      event_log: [attemptEvent, unfouledEvent],
    };
    mockedApi.getGame.mockResolvedValue(game);
    mockedApi.attemptUnfouling.mockResolvedValue({ state: after, events: [attemptEvent, unfouledEvent] });
    renderGamePage();

    const panel = await findUnfoulingPanel();
    await user.click(
      within(pairRow(panel, SWIFT, VENGEUR)).getByRole("button", { name: /Attempt to unfoul/ })
    );
    await waitFor(() => expect(liveRegion()).toHaveTextContent(summary));
    expect(liveRegion()).toHaveAttribute("aria-live", "polite");
    expect(queryUnfoulingPanel()).toBeNull();
  });
});

describe("GamePage event log dice details", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows dice, modifiers and total from a fouling check's metadata", async () => {
    mockedApi.getGame.mockResolvedValue(
      makeGame({
        event_log: [
          makeEvent({
            event_type: "fouling_check",
            summary: "The ships came together",
            metadata: { dice: [3, 6], modifiers: { speed: 2 }, total: 11 },
          }),
        ],
      })
    );
    renderGamePage();

    const log = await screen.findByRole("region", { name: /event log/i });
    const entry = within(log).getByRole("listitem");
    expect(within(entry).getByText("Dice 3 + 6")).toBeInTheDocument();
    expect(within(entry).getByText("speed +2")).toBeInTheDocument();
    expect(within(entry).getByText("Total 11")).toBeInTheDocument();
  });

  it("offers an unfouling phase filter", async () => {
    mockedApi.getGame.mockResolvedValue(makeGame());
    renderGamePage();

    const filter = await screen.findByRole("combobox", { name: /filter events by phase/i });
    expect(within(filter).getByRole("option", { name: "Unfouling" })).toBeInTheDocument();
  });
});

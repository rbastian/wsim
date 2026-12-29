// GamePage keeps up with the other player: it polls the game, shows only newer revisions,
// and refetches after a refused action
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, fireEvent, screen } from "@testing-library/react";
import { api } from "../api/client";
import { POLL_INTERVAL_MS } from "../hooks/useGamePolling";
import { makeEvent, makeGame, renderGamePage } from "../test/gamePageHarness";
import type { Game } from "../types/game";

vi.mock("../api/client");

const mockedApi = vi.mocked(api);

const CONNECTION_LOST = "Connection lost, retrying";
const MOVE_SUMMARY = "HMS Swift moved 2 hexes";
const REFUSED = "Cannot resolve movement in phase combat";

let visibility: DocumentVisibilityState = "visible";

function setVisibility(state: DocumentVisibilityState) {
  visibility = state;
  document.dispatchEvent(new Event("visibilitychange"));
}

// Runs due timers and lets the resulting promises settle
async function advance(ms: number) {
  await act(() => vi.advanceTimersByTimeAsync(ms));
}

// Both sides ready in planning, so Resolve Movement is enabled
function readyGame(overrides: Partial<Game> = {}): Game {
  return makeGame({
    p1_orders: { turn_number: 1, side: "P1", orders: [], ready: true },
    p2_orders: { turn_number: 1, side: "P2", orders: [], ready: true },
    ...overrides,
  });
}

function combatGame(revision: number): Game {
  return makeGame({
    revision,
    phase: "combat",
    event_log: [makeEvent({ summary: MOVE_SUMMARY })],
  });
}

function resolveButton() {
  return screen.queryByRole("button", { name: /resolve movement/i });
}

function inCombat() {
  return screen.queryByRole("button", { name: "P1: Done firing" }) !== null;
}

async function loadPage(initial: Game) {
  mockedApi.getGame.mockResolvedValue(initial);
  renderGamePage();
  await advance(0);
  expect(mockedApi.getGame).toHaveBeenCalledTimes(1);
}

describe("GamePage polling", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    visibility = "visible";
    Object.defineProperty(document, "visibilityState", {
      configurable: true,
      get: () => visibility,
    });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows the other player's move within one poll interval", async () => {
    await loadPage(readyGame());
    expect(resolveButton()).not.toBeNull();

    mockedApi.getGame.mockResolvedValue(combatGame(1));
    await advance(POLL_INTERVAL_MS);

    expect(inCombat()).toBe(true);
    expect(resolveButton()).toBeNull();
    expect(screen.getByRole("region", { name: /event log/i })).toHaveTextContent(MOVE_SUMMARY);
  });

  it("announces a polled phase change as for the player's own action", async () => {
    await loadPage(readyGame());

    mockedApi.getGame.mockResolvedValue(combatGame(1));
    await advance(POLL_INTERVAL_MS);
    await advance(200);

    expect(document.getElementById("sr-alert-region")).toHaveTextContent(
      "Phase changed to Combat Phase"
    );
  });

  it("ignores a polled state whose revision is not newer", async () => {
    await loadPage(readyGame({ revision: 4 }));

    mockedApi.getGame.mockResolvedValue(combatGame(4));
    await advance(POLL_INTERVAL_MS);
    expect(inCombat()).toBe(false);

    mockedApi.getGame.mockResolvedValue(combatGame(3));
    await advance(POLL_INTERVAL_MS);
    expect(inCombat()).toBe(false);
    expect(resolveButton()).not.toBeNull();
  });

  it("ignores an action response whose revision is not newer than the state on screen", async () => {
    await loadPage(readyGame());
    let respond: (game: Game) => void = () => {};
    mockedApi.resolveMovement.mockReturnValue(
      new Promise((resolve) => (respond = (state) => resolve({ state, events: [] })))
    );
    fireEvent.click(resolveButton()!);

    // A poll brings revision 2 while the action is in flight; its late response is revision 1
    // (the button reads "Advancing..." in the reload phase until the action settles)
    const polled = makeGame({ revision: 2, phase: "reload" });
    mockedApi.getGame.mockResolvedValue(polled);
    await advance(POLL_INTERVAL_MS);
    expect(screen.getByRole("button", { name: /advancing/i })).toBeInTheDocument();

    await act(async () => respond(combatGame(1)));
    await advance(0);

    expect(inCombat()).toBe(false);
    expect(screen.getByRole("button", { name: /advance to turn 2/i })).toBeInTheDocument();
  });

  it("applies an action response with a newer revision", async () => {
    await loadPage(readyGame());
    mockedApi.resolveMovement.mockResolvedValue({ state: combatGame(1), events: [] });

    fireEvent.click(resolveButton()!);
    await advance(0);

    expect(inCombat()).toBe(true);
  });

  it("does not poll once the game is over", async () => {
    await loadPage(makeGame({ phase: "combat", game_ended: true, winner: "P1" }));

    await advance(POLL_INTERVAL_MS * 3);

    expect(mockedApi.getGame).toHaveBeenCalledTimes(1);
  });

  it("does not poll while hidden, and polls at once when visible again", async () => {
    await loadPage(readyGame());
    act(() => setVisibility("hidden"));

    await advance(POLL_INTERVAL_MS * 3);
    expect(mockedApi.getGame).toHaveBeenCalledTimes(1);

    mockedApi.getGame.mockResolvedValue(combatGame(1));
    act(() => setVisibility("visible"));
    await advance(0);

    expect(mockedApi.getGame).toHaveBeenCalledTimes(2);
    expect(inCombat()).toBe(true);
  });

  it("refetches at once after a 400, and the stale error clears when the phase changes", async () => {
    await loadPage(readyGame());
    mockedApi.resolveMovement.mockRejectedValue(
      Object.assign(new Error(REFUSED), { status: 400 })
    );
    let refetched: (game: Game) => void = () => {};
    mockedApi.getGame.mockReturnValue(new Promise((resolve) => (refetched = resolve)));

    fireEvent.click(resolveButton()!);
    await advance(0);

    expect(mockedApi.getGame).toHaveBeenCalledTimes(2);
    expect(screen.getByText(REFUSED)).toBeInTheDocument();

    await act(async () => refetched(combatGame(1)));
    await advance(0);

    expect(inCombat()).toBe(true);
    expect(screen.queryByText(REFUSED)).toBeNull();
  });

  it("does not refetch at once after an error that is not a 400", async () => {
    await loadPage(readyGame());
    mockedApi.resolveMovement.mockRejectedValue(new Error("Network error: offline"));

    fireEvent.click(resolveButton()!);
    await advance(0);

    expect(mockedApi.getGame).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Network error: offline")).toBeInTheDocument();
  });

  it("keeps the game on screen when polls fail, and notes a lost connection after three", async () => {
    await loadPage(readyGame());
    mockedApi.getGame.mockRejectedValue(new Error("Network error: offline"));

    await advance(POLL_INTERVAL_MS * 2);
    expect(resolveButton()).not.toBeNull();
    expect(screen.queryByText(CONNECTION_LOST)).toBeNull();

    await advance(POLL_INTERVAL_MS);
    expect(resolveButton()).not.toBeNull();
    expect(screen.queryByRole("heading", { name: "Error" })).toBeNull();
    expect(screen.getByText(CONNECTION_LOST)).toBeInTheDocument();

    mockedApi.getGame.mockResolvedValue(readyGame());
    await advance(POLL_INTERVAL_MS);
    expect(screen.queryByText(CONNECTION_LOST)).toBeNull();
  });
});

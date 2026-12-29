// GamePage keeps up with the other player: it polls the game, shows only newer revisions,
// and refetches after a refused action
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { StrictMode } from "react";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { POLL_INTERVAL_MS } from "../hooks/useGamePolling";
import { GamePage } from "./GamePage";
import { makeEvent, makeGame, renderGamePage, TEST_GAME_ID } from "../test/gamePageHarness";
import { advance, setUpPolling, setVisibility } from "../test/pollingHarness";
import type { Game } from "../types/game";

vi.mock("../api/client");

const mockedApi = vi.mocked(api);

const CONNECTION_LOST = "Connection lost, retrying";
const MOVE_SUMMARY = "HMS Swift moved 2 hexes";
const REFUSED = "Cannot resolve movement in phase combat";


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
    setUpPolling();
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
    const polled = makeGame({ revision: 2, phase: "reload" });
    mockedApi.getGame.mockResolvedValue(polled);
    await advance(POLL_INTERVAL_MS);
    expect(screen.getByRole("button", { name: /advance to turn 2/i })).toBeInTheDocument();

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

  describe("when a poll skips to the next turn", () => {
    function shipPanel() {
      return document.getElementById("ship-actions") as HTMLElement;
    }

    function movementInput() {
      return within(shipPanel()).getByRole("textbox", { name: "Movement orders input" });
    }

    async function openSwift() {
      fireEvent.click(screen.getByRole("button", { name: /^HMS Swift, P1/ }));
      await advance(0);
    }

    it("starts a fresh movement draft for the new turn", async () => {
      await loadPage(makeGame({ revision: 1 }));
      await openSwift();
      fireEvent.change(movementInput(), { target: { value: "L1" } });
      expect(movementInput()).toHaveValue("L1");

      mockedApi.getGame.mockResolvedValue(makeGame({ revision: 5, turn_number: 2 }));
      await advance(POLL_INTERVAL_MS);

      expect(movementInput()).toHaveValue("");
    });

    it("clears the planning error of the last turn", async () => {
      await loadPage(makeGame({ revision: 1 }));
      await openSwift();
      mockedApi.submitOrders.mockRejectedValue(new Error("Network error: offline"));
      fireEvent.change(movementInput(), { target: { value: "1" } });
      fireEvent.click(within(shipPanel()).getByRole("button", { name: "Submit movement orders" }));
      await advance(0);
      expect(within(shipPanel()).getByText("Network error: offline")).toBeInTheDocument();

      mockedApi.getGame.mockResolvedValue(makeGame({ revision: 5, turn_number: 2 }));
      await advance(POLL_INTERVAL_MS);

      expect(within(shipPanel()).queryByText("Network error: offline")).toBeNull();
    });

    it("clears the combat error of the last turn", async () => {
      await loadPage(makeGame({ revision: 1, phase: "combat" }));
      mockedApi.getBroadsideArc.mockResolvedValue({
        arc_hexes: [],
        ships_in_arc: ["p2_frigate"],
        valid_targets: ["p2_frigate"],
        closest_distance: 2,
      });
      mockedApi.fireBroadside.mockRejectedValue(new Error("Network error: offline"));
      await openSwift();
      fireEvent.click(within(shipPanel()).getByRole("radio", { name: /^Port broadside/ }));
      await advance(0);
      fireEvent.click(within(shipPanel()).getByRole("button", { name: /^Target FS Vengeur/ }));
      fireEvent.click(within(shipPanel()).getByRole("button", { name: /^Fire port broadside/ }));
      await advance(0);
      expect(within(shipPanel()).getByText("Network error: offline")).toBeInTheDocument();

      mockedApi.getGame.mockResolvedValue(makeGame({ revision: 5, phase: "combat", turn_number: 2 }));
      await advance(POLL_INTERVAL_MS);

      expect(within(shipPanel()).queryByText("Network error: offline")).toBeNull();
    });
  });

  it("drops a slow first load in StrictMode once a newer state is on screen", async () => {
    let firstLoad: (game: Game) => void = () => {};
    mockedApi.getGame
      .mockReturnValueOnce(new Promise((resolve) => (firstLoad = resolve)))
      .mockResolvedValueOnce(readyGame());
    mockedApi.resolveMovement.mockResolvedValue({ state: combatGame(1), events: [] });
    render(
      <StrictMode>
        <MemoryRouter initialEntries={[`/game/${TEST_GAME_ID}`]}>
          <Routes>
            <Route path="/game/:gameId" element={<GamePage />} />
          </Routes>
        </MemoryRouter>
      </StrictMode>
    );
    await advance(0);
    expect(mockedApi.getGame).toHaveBeenCalledTimes(2);

    fireEvent.click(resolveButton()!);
    await advance(0);
    expect(inCombat()).toBe(true);

    await act(async () => firstLoad(readyGame()));
    await advance(0);

    expect(inCombat()).toBe(true);
  });

  it("drops an action response for a game the page no longer shows", async () => {
    const OTHER_GAME_ID = "other-game";
    function GoToOtherGame() {
      const navigate = useNavigate();
      return <button onClick={() => navigate(`/game/${OTHER_GAME_ID}`)}>Other game</button>;
    }
    mockedApi.getGame.mockImplementation(async (id: string) =>
      id === OTHER_GAME_ID ? readyGame({ id: OTHER_GAME_ID }) : readyGame({ revision: 9 })
    );
    let respond: (game: Game) => void = () => {};
    mockedApi.resolveMovement.mockReturnValue(
      new Promise((resolve) => (respond = (state) => resolve({ state, events: [] })))
    );
    render(
      <MemoryRouter initialEntries={[`/game/${TEST_GAME_ID}`]}>
        <GoToOtherGame />
        <Routes>
          <Route path="/game/:gameId" element={<GamePage />} />
        </Routes>
      </MemoryRouter>
    );
    await advance(0);
    fireEvent.click(resolveButton()!);

    fireEvent.click(screen.getByRole("button", { name: "Other game" }));
    await advance(0);
    expect(mockedApi.getGame).toHaveBeenLastCalledWith(OTHER_GAME_ID);

    await act(async () => respond(combatGame(10)));
    await advance(0);

    expect(inCombat()).toBe(false);
    expect(resolveButton()).not.toBeNull();
  });
});

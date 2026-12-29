import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { api } from "../api/client";
import { makeGame } from "../test/gamePageHarness";
import type { Game } from "../types/game";
import { POLL_FAILURES_BEFORE_NOTICE, POLL_INTERVAL_MS, useGamePolling } from "./useGamePolling";

vi.mock("../api/client");

const mockedApi = vi.mocked(api);

let visibility: DocumentVisibilityState = "visible";

function setVisibility(state: DocumentVisibilityState) {
  visibility = state;
  document.dispatchEvent(new Event("visibilitychange"));
}

// Runs due timers and lets the resulting promises settle
async function advance(ms: number) {
  await act(() => vi.advanceTimersByTimeAsync(ms));
}

function renderPolling(active = true, onState: (game: Game) => void = vi.fn()) {
  return renderHook(
    ({ gameId, active }) => useGamePolling(gameId, onState, active),
    { initialProps: { gameId: "game-1" as string | undefined, active } }
  );
}

describe("useGamePolling", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    visibility = "visible";
    Object.defineProperty(document, "visibilityState", {
      configurable: true,
      get: () => visibility,
    });
    mockedApi.getGame.mockResolvedValue(makeGame());
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("polls the game once per interval and passes each state on", async () => {
    const onState = vi.fn();
    const polled = makeGame({ revision: 3 });
    mockedApi.getGame.mockResolvedValue(polled);
    renderPolling(true, onState);
    expect(POLL_INTERVAL_MS).toBe(3000);

    await advance(POLL_INTERVAL_MS - 1);
    expect(mockedApi.getGame).not.toHaveBeenCalled();

    await advance(1);
    expect(mockedApi.getGame).toHaveBeenCalledTimes(1);
    expect(mockedApi.getGame).toHaveBeenCalledWith("game-1");
    expect(onState).toHaveBeenCalledWith(polled);

    await advance(POLL_INTERVAL_MS);
    expect(mockedApi.getGame).toHaveBeenCalledTimes(2);
  });

  it("calls the newest onState callback, not the one from the first render", async () => {
    const first = vi.fn();
    const second = vi.fn();
    const { rerender } = renderHook(
      ({ onState }) => useGamePolling("game-1", onState, true),
      { initialProps: { onState: first } }
    );
    rerender({ onState: second });

    await advance(POLL_INTERVAL_MS);

    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledTimes(1);
  });

  it("does not poll while inactive, and stops when it becomes inactive", async () => {
    const { rerender } = renderPolling(false);
    await advance(POLL_INTERVAL_MS * 3);
    expect(mockedApi.getGame).not.toHaveBeenCalled();

    rerender({ gameId: "game-1", active: true });
    await advance(POLL_INTERVAL_MS);
    expect(mockedApi.getGame).toHaveBeenCalledTimes(1);

    rerender({ gameId: "game-1", active: false });
    await advance(POLL_INTERVAL_MS * 3);
    expect(mockedApi.getGame).toHaveBeenCalledTimes(1);
  });

  it("stops on unmount", async () => {
    const { unmount } = renderPolling();
    unmount();
    await advance(POLL_INTERVAL_MS * 3);
    expect(mockedApi.getGame).not.toHaveBeenCalled();
  });

  it("polls the new game after the game id changes", async () => {
    const { rerender } = renderPolling();
    rerender({ gameId: "game-2", active: true });

    await advance(POLL_INTERVAL_MS);

    expect(mockedApi.getGame).toHaveBeenCalledTimes(1);
    expect(mockedApi.getGame).toHaveBeenCalledWith("game-2");
  });

  it("does not poll while the document is hidden, and polls at once when it becomes visible", async () => {
    renderPolling();
    act(() => setVisibility("hidden"));

    await advance(POLL_INTERVAL_MS * 3);
    expect(mockedApi.getGame).not.toHaveBeenCalled();

    act(() => setVisibility("visible"));
    await advance(0);
    expect(mockedApi.getGame).toHaveBeenCalledTimes(1);

    await advance(POLL_INTERVAL_MS);
    expect(mockedApi.getGame).toHaveBeenCalledTimes(2);
  });

  it("reports the connection lost after three failed polls in a row, until a poll succeeds", async () => {
    const onState = vi.fn();
    mockedApi.getGame.mockRejectedValue(new Error("Network error: offline"));
    const { result } = renderPolling(true, onState);

    await advance(POLL_INTERVAL_MS * (POLL_FAILURES_BEFORE_NOTICE - 1));
    expect(result.current.connectionLost).toBe(false);

    await advance(POLL_INTERVAL_MS);
    expect(POLL_FAILURES_BEFORE_NOTICE).toBe(3);
    expect(result.current.connectionLost).toBe(true);
    expect(onState).not.toHaveBeenCalled();

    mockedApi.getGame.mockResolvedValue(makeGame());
    await advance(POLL_INTERVAL_MS);
    expect(result.current.connectionLost).toBe(false);
    expect(onState).toHaveBeenCalledTimes(1);
  });

  it("refetches at once on request", async () => {
    const onState = vi.fn();
    const { result } = renderPolling(true, onState);

    act(() => {
      result.current.refetch();
    });
    await advance(0);

    expect(mockedApi.getGame).toHaveBeenCalledTimes(1);
    expect(onState).toHaveBeenCalledTimes(1);
  });
});

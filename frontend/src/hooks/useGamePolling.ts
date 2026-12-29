// Polls the game so a player sees what the other player did without a refresh

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { Game } from "../types/game";

export const POLL_INTERVAL_MS = 3000;
export const POLL_FAILURES_BEFORE_NOTICE = 3;

// Calls api.getGame every POLL_INTERVAL_MS while active and the document is visible, and at once
// when it becomes visible; passes each state to onState. A failed poll changes nothing but the
// failure count; connectionLost is true after POLL_FAILURES_BEFORE_NOTICE failures in a row.
// refetch polls at once, outside the timer.
export function useGamePolling(
  gameId: string | undefined,
  onState: (game: Game) => void,
  active: boolean
) {
  // The game whose polls have failed too often in a row, so a new game starts connected
  const [lostGameId, setLostGameId] = useState<string | null>(null);
  const onStateRef = useRef(onState);
  const failuresRef = useRef(0);
  const gameIdRef = useRef(gameId);

  useEffect(() => {
    onStateRef.current = onState;
  }, [onState]);

  const refetch = useCallback(async () => {
    if (!gameId) return;
    try {
      const game = await api.getGame(gameId);
      // Drop a response for a game the page no longer shows
      if (gameIdRef.current !== gameId) return;
      failuresRef.current = 0;
      setLostGameId(null);
      onStateRef.current(game);
    } catch {
      if (gameIdRef.current !== gameId) return;
      failuresRef.current += 1;
      if (failuresRef.current >= POLL_FAILURES_BEFORE_NOTICE) setLostGameId(gameId);
    }
  }, [gameId]);

  useEffect(() => {
    gameIdRef.current = gameId;
    failuresRef.current = 0;
  }, [gameId]);

  useEffect(() => {
    if (!gameId || !active) return;
    let stopped = false;
    let inFlight = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const poll = async () => {
      clearTimeout(timer);
      if (inFlight || document.visibilityState !== "visible") return;
      inFlight = true;
      await refetch();
      inFlight = false;
      if (!stopped) timer = setTimeout(poll, POLL_INTERVAL_MS);
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === "visible") poll();
      else clearTimeout(timer);
    };

    timer = setTimeout(poll, POLL_INTERVAL_MS);
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [gameId, active, refetch]);

  return { connectionLost: gameId !== undefined && lostGameId === gameId, refetch };
}

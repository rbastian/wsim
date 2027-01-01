// Test harness for GamePage: fixtures plus a render helper that wraps the page
// in a MemoryRouter so useParams finds the game ID.
// Tests that use it must mock the api client first: vi.mock("../api/client").

import { StrictMode, type ReactNode } from "react";
import { render } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { GamePage } from "../pages/GamePage";
import type { EventLogEntry, Game, Ship } from "../types/game";

export const TEST_GAME_ID = "test-game";

export function makeShip(overrides: Partial<Ship> = {}): Ship {
  return {
    id: "p1_frigate",
    name: "HMS Swift",
    side: "P1",
    bow_hex: { col: 3, row: 3 },
    stern_hex: { col: 3, row: 4 },
    facing: "N",
    battle_sail_speed: 4,
    guns_L: 10,
    guns_R: 10,
    carronades_L: 0,
    carronades_R: 0,
    hull: 12,
    rigging: 10,
    crew: 10,
    marines: 2,
    hull_max: 12,
    rigging_max: 10,
    crew_max: 10,
    marines_max: 2,
    crew_quality: "crack",
    fired_L: false,
    fired_R: false,
    load_L: "R",
    load_R: "R",
    fouled: false,
    fouled_with: {},
    struck: false,
    escaped: false,
    turns_without_bow_advance: 0,
    ...overrides,
  };
}

export function makeEvent(overrides: Partial<EventLogEntry> = {}): EventLogEntry {
  return {
    turn_number: 1,
    phase: "movement",
    event_type: "movement",
    summary: "HMS Swift moved 2 hexes",
    ...overrides,
  };
}

export function makeGame(overrides: Partial<Game> = {}): Game {
  const p1 = makeShip();
  const p2 = makeShip({
    id: "p2_frigate",
    name: "Vengeur",
    side: "P2",
    bow_hex: { col: 5, row: 3 },
    stern_hex: { col: 5, row: 2 },
    facing: "S",
  });
  return {
    id: TEST_GAME_ID,
    scenario_id: "frigate_duel",
    revision: 0,
    seed: null,
    rolls_used: 0,
    turn_number: 1,
    phase: "planning",
    map_width: 10,
    map_height: 8,
    // Wind from SE: p1 (facing N) is in attitude A with 4 factors, p2 (facing S) in C with 1
    wind_direction: "SE",
    ships: { [p1.id]: p1, [p2.id]: p2 },
    p1_orders: null,
    p2_orders: null,
    unfouling_done: { P1: false, P2: false },
    unfouling_attempts: [],
    pending_broadsides: [],
    combat_done: { P1: false, P2: false },
    event_log: [],
    turn_limit: null,
    victory_condition: "first_struck",
    game_ended: false,
    winner: null,
    ...overrides,
  };
}

// Text of the stand-in for the home page, so tests can check navigation to "/"
export const HOME_PAGE_PROBE = "Home page probe";

// strict renders in StrictMode; extra renders inside the router, beside the routes
export function renderGamePage(
  gameId: string = TEST_GAME_ID,
  { strict = false, extra }: { strict?: boolean; extra?: ReactNode } = {}
) {
  const page = (
    <MemoryRouter initialEntries={[`/game/${gameId}`]}>
      {extra}
      <Routes>
        <Route path="/" element={<p>{HOME_PAGE_PROBE}</p>} />
        <Route path="/game/:gameId" element={<GamePage />} />
      </Routes>
    </MemoryRouter>
  );
  return render(strict ? <StrictMode>{page}</StrictMode> : page);
}

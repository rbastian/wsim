import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { api } from "../api/client";
import {
  HOME_PAGE_PROBE,
  makeEvent,
  makeGame,
  makeShip,
  renderGamePage,
} from "../test/gamePageHarness";
import type { Game, GamePhase } from "../types/game";
import { MIN_SCREEN_HEX_PX, hexToPixel, mapLayout } from "../types/hex";
import { POLL_INTERVAL_MS } from "../hooks/useGamePolling";

vi.mock("../api/client");

const mockedApi = vi.mocked(api);

// The fire preview stays pending in these tests, so the combat controls show none
beforeEach(() => {
  mockedApi.getCombatPreview.mockReturnValue(new Promise(() => {}));
});

const MOVE_SUMMARY = "HMS Swift moved 2 hexes";
const DRIFT_SUMMARY = "Vengeur drifted 1 hex";
const FIRE_SUMMARY =
  "HMS Swift fired L broadside at Vengeur (aiming at hull): 4 hits, 2 crew casualties";
const PENDING_FIRE_SUMMARY =
  "HMS Swift fired L broadside at Vengeur: 10 guns at range 2, Table 4 (base 2, Crack +1, " +
  "Initial broadside +1), rolled 4: Hull -2, Crew -1, Guns -2";

// The metadata of a pending broadside_fire event that rolled the given hits
function pendingFire(hull: number, rigging: number, crew: number, guns: number, aim = "hull") {
  return {
    aim,
    pending: true,
    guns_firing: 10,
    range: 2,
    rake: false,
    initial: true,
    base_table: 2,
    shifts: [
      { label: "Crack", value: 1 },
      { label: "Initial broadside", value: 1 },
    ],
    final_table: 4,
    die_roll: 4,
    hull_hits: hull,
    rigging_hits: rigging,
    crew_hits: crew,
    gun_hits: guns,
    gun_broadside: "R",
  };
}
const DAMAGE_SUMMARY = "Vengeur takes Hull -4, Crew -3 (from HMS Swift)";

function damageEvent() {
  return makeEvent({
    phase: "combat",
    event_type: "damage_applied",
    summary: DAMAGE_SUMMARY,
    metadata: {
      target_ship_id: "p2_frigate",
      hull_lost: 4,
      rigging_lost: 0,
      crew_lost: 3,
      guns_lost: 0,
      firing_ship_ids: ["p1_frigate"],
      target_state_after: { hull: 8, rigging: 10, crew: 7, guns_L: 10, guns_R: 10, struck: false },
    },
  });
}

function twoTurnLog() {
  return [
    makeEvent({ turn_number: 1, event_type: "movement", summary: MOVE_SUMMARY }),
    makeEvent({ turn_number: 1, event_type: "drift", summary: DRIFT_SUMMARY }),
    makeEvent({
      turn_number: 2,
      phase: "combat",
      event_type: "broadside_fire",
      summary: FIRE_SUMMARY,
      metadata: { hits: 4, crew_casualties: 2 },
    }),
  ];
}

async function findEventLog() {
  return screen.findByRole("region", { name: /event log/i });
}

function logEntries(log: HTMLElement) {
  return within(log)
    .getAllByRole("listitem")
    .map((item) => item.textContent ?? "");
}

function liveRegion() {
  return document.getElementById("sr-live-region") as HTMLElement;
}

function alertRegion() {
  return document.getElementById("sr-alert-region") as HTMLElement;
}

function shipPanel() {
  return document.getElementById("ship-actions") as HTMLElement;
}

// The victory banner holds the winner heading and everything under it
async function endBanner() {
  const heading = await screen.findByRole("heading", { name: "P1 WINS!" });
  return heading.parentElement as HTMLElement;
}

describe("GamePage event log", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows the log outside the ship action panel, newest first", async () => {
    mockedApi.getGame.mockResolvedValue(
      makeGame({ turn_number: 2, phase: "combat", event_log: twoTurnLog() })
    );
    renderGamePage();

    const log = await findEventLog();
    expect(log.closest(".ship-action-panel")).toBeNull();

    const entries = logEntries(log);
    expect(entries).toHaveLength(3);
    expect(entries[0]).toContain(FIRE_SUMMARY);
    expect(entries[1]).toContain(DRIFT_SUMMARY);
    expect(entries[2]).toContain(MOVE_SUMMARY);
    expect(screen.getAllByRole("region", { name: /event log/i })).toHaveLength(1);
  });

  it("shows hits and crew casualties for a broadside", async () => {
    mockedApi.getGame.mockResolvedValue(
      makeGame({ turn_number: 2, phase: "combat", event_log: twoTurnLog() })
    );
    renderGamePage();

    const log = await findEventLog();
    const fireEntry = within(log).getAllByRole("listitem")[0];
    expect(within(fireEntry).getByText("Hits: 4")).toBeInTheDocument();
    expect(within(fireEntry).getByText("Crew casualties: 2")).toBeInTheDocument();
  });

  it("shows what a hull broadside took off the target", async () => {
    mockedApi.getGame.mockResolvedValue(
      makeGame({
        phase: "combat",
        event_log: [
          makeEvent({
            phase: "combat",
            event_type: "broadside_fire",
            summary: "HMS Swift fired L broadside at Vengeur (aimed at hull): Hull -2, Crew -2",
            metadata: {
              aim: "hull",
              hits: 2,
              crew_casualties: 2,
              gun_damage: 0,
              hull_lost: 2,
              rigging_lost: 0,
              crew_lost: 2,
              guns_lost: 0,
              target_state_after: { hull: 7, rigging: 10, crew: 7 },
            },
          }),
        ],
      })
    );
    renderGamePage();

    const log = await findEventLog();
    const fireEntry = within(log).getAllByRole("listitem")[0];
    expect(within(fireEntry).getByText("Aimed at hull")).toBeInTheDocument();
    expect(within(fireEntry).getByText("Hull -2")).toBeInTheDocument();
    expect(within(fireEntry).getByText("Crew -2")).toBeInTheDocument();
    expect(within(fireEntry).getByText("Target after: Hull 7, Rigging 10, Crew 7")).toBeInTheDocument();
    expect(within(fireEntry).queryByText(/Hits:/)).toBeNull();
    expect(within(fireEntry).queryByText(/Rigging -/)).toBeNull();
  });

  it("shows what a rigging broadside took off the target", async () => {
    mockedApi.getGame.mockResolvedValue(
      makeGame({
        phase: "combat",
        event_log: [
          makeEvent({
            phase: "combat",
            event_type: "broadside_fire",
            summary: "HMS Swift fired L broadside at Vengeur (aimed at rigging): Rigging -3",
            metadata: {
              aim: "rigging",
              hits: 3,
              crew_casualties: 0,
              gun_damage: 0,
              hull_lost: 0,
              rigging_lost: 3,
              crew_lost: 0,
              guns_lost: 0,
            },
          }),
        ],
      })
    );
    renderGamePage();

    const log = await findEventLog();
    const fireEntry = within(log).getAllByRole("listitem")[0];
    expect(within(fireEntry).getByText("Aimed at rigging")).toBeInTheDocument();
    expect(within(fireEntry).getByText("Rigging -3")).toBeInTheDocument();
    expect(within(fireEntry).queryByText(/Hull -/)).toBeNull();
  });

  it("says no damage when a broadside took nothing off the target", async () => {
    mockedApi.getGame.mockResolvedValue(
      makeGame({
        phase: "combat",
        event_log: [
          makeEvent({
            phase: "combat",
            event_type: "broadside_fire",
            summary: "HMS Swift fired L broadside at Vengeur (aimed at hull): no damage",
            metadata: { aim: "hull", hull_lost: 0, rigging_lost: 0, crew_lost: 0, guns_lost: 0 },
          }),
        ],
      })
    );
    renderGamePage();

    const log = await findEventLog();
    const fireEntry = within(log).getAllByRole("listitem")[0];
    expect(within(fireEntry).getByText("No damage")).toBeInTheDocument();
  });

  it("shows only the summary when broadside metadata is missing", async () => {
    mockedApi.getGame.mockResolvedValue(
      makeGame({
        phase: "combat",
        event_log: [
          makeEvent({ phase: "combat", event_type: "broadside_fire", summary: FIRE_SUMMARY }),
        ],
      })
    );
    renderGamePage();

    const log = await findEventLog();
    expect(within(log).getByText(FIRE_SUMMARY)).toBeInTheDocument();
    expect(within(log).queryByText(/Hits:/)).toBeNull();
    expect(within(log).queryByText(/Crew casualties:/)).toBeNull();
  });

  it("shows a pending broadside's rolled losses at end of combat, never Hits:", async () => {
    mockedApi.getGame.mockResolvedValue(
      makeGame({
        phase: "combat",
        event_log: [
          makeEvent({
            phase: "combat",
            event_type: "broadside_fire",
            summary: PENDING_FIRE_SUMMARY,
            metadata: pendingFire(2, 1, 1, 2),
          }),
        ],
      })
    );
    renderGamePage();

    const log = await findEventLog();
    const fireEntry = within(log).getAllByRole("listitem")[0];
    expect(within(fireEntry).getByText("Aimed at hull")).toBeInTheDocument();
    expect(
      within(fireEntry).getByText("Rolled: Hull -2, Rigging -1, Crew -1, Guns -2 at end of combat")
    ).toBeInTheDocument();
    expect(within(fireEntry).queryByText(/Hits:/)).toBeNull();
    expect(within(fireEntry).queryByText(/Crew casualties:/)).toBeNull();
  });

  it("shows the rolled losses of a pending broadside fired before the Hit Tables", async () => {
    mockedApi.getGame.mockResolvedValue(
      makeGame({
        phase: "combat",
        event_log: [
          makeEvent({
            phase: "combat",
            event_type: "broadside_fire",
            summary: "HMS Swift fired L broadside at Vengeur (aimed at rigging): Rigging -3, Crew -1",
            metadata: { aim: "rigging", hits: 3, crew_casualties: 1, gun_damage: 0, pending: true },
          }),
        ],
      })
    );
    renderGamePage();

    const log = await findEventLog();
    const fireEntry = within(log).getAllByRole("listitem")[0];
    expect(
      within(fireEntry).getByText("Rolled: Rigging -3, Crew -1 at end of combat")
    ).toBeInTheDocument();
  });

  it("says a pending broadside rolled no damage", async () => {
    mockedApi.getGame.mockResolvedValue(
      makeGame({
        phase: "combat",
        event_log: [
          makeEvent({
            phase: "combat",
            event_type: "broadside_fire",
            summary:
              "HMS Swift fired L broadside at Vengeur: 10 guns at range 2, Table 4 (base 2, " +
              "Crack +1, Initial broadside +1), rolled 1: no effect",
            metadata: pendingFire(0, 0, 0, 0, "rigging"),
          }),
        ],
      })
    );
    renderGamePage();

    const log = await findEventLog();
    const fireEntry = within(log).getAllByRole("listitem")[0];
    expect(within(fireEntry).getByText("Rolled: no damage at end of combat")).toBeInTheDocument();
    expect(within(fireEntry).queryByText(/Hits:/)).toBeNull();
  });

  it("shows what a target lost when combat ends", async () => {
    mockedApi.getGame.mockResolvedValue(
      makeGame({ phase: "reload", event_log: [damageEvent()] })
    );
    renderGamePage();

    const log = await findEventLog();
    const entry = within(log).getAllByRole("listitem")[0];
    expect(within(entry).getByText(DAMAGE_SUMMARY)).toBeInTheDocument();
    expect(within(entry).getByText("Hull -4")).toBeInTheDocument();
    expect(within(entry).getByText("Crew -3")).toBeInTheDocument();
    expect(within(entry).getByText("Target after: Hull 8, Rigging 10, Crew 7")).toBeInTheDocument();
    expect(within(entry).queryByText(/Aimed at/)).toBeNull();
  });

  it("leaves the target's hull alone after a fire and lands it when combat ends", async () => {
    const user = userEvent.setup();
    const before = makeGame({ phase: "combat" });
    const fired: Game = {
      ...before,
      revision: 1,
      ships: { ...before.ships, p1_frigate: { ...before.ships.p1_frigate, load_L: "E" } },
      event_log: [
        makeEvent({
          phase: "combat",
          event_type: "broadside_fire",
          summary: PENDING_FIRE_SUMMARY,
          metadata: pendingFire(4, 0, 3, 0),
        }),
      ],
    };
    const p1Done: Game = { ...fired, revision: 2, combat_done: { P1: true, P2: false } };
    const ended: Game = {
      ...p1Done,
      revision: 3,
      phase: "reload",
      combat_done: { P1: true, P2: true },
      ships: { ...fired.ships, p2_frigate: { ...fired.ships.p2_frigate, hull: 8, crew: 7 } },
      event_log: [
        ...fired.event_log,
        damageEvent(),
        makeEvent({ phase: "reload", event_type: "reload", summary: "HMS Swift: Reloaded broadside(s) L with roundshot" }),
      ],
    };
    mockedApi.getGame.mockResolvedValue(before);
    mockedApi.getBroadsideArc.mockResolvedValue({
      arc_hexes: [],
      ships_in_arc: ["p2_frigate"],
      valid_targets: ["p2_frigate"],
      raking_targets: [],
      closest_distance: 2,
    });
    mockedApi.fireBroadside.mockResolvedValue({ state: fired, events: [] });
    mockedApi.finishCombat
      .mockResolvedValueOnce({ state: p1Done, events: [] })
      .mockResolvedValueOnce({ state: ended, events: ended.event_log.slice(1) });
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1/ }));
    await user.click(await screen.findByRole("radio", { name: /^Port broadside/ }));
    await user.click(await screen.findByRole("button", { name: /^Target Vengeur/ }));
    await user.click(screen.getByRole("button", { name: /^Fire port broadside/ }));

    const log = await findEventLog();
    expect(
      await within(log).findByText("Rolled: Hull -4, Crew -3 at end of combat")
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Vengeur, P2, Hull 12/ })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "P1: Done firing" }));
    await user.click(await screen.findByRole("button", { name: "P2: Done firing" }));

    expect(await screen.findByRole("button", { name: /^Vengeur, P2, Hull 8/ })).toBeInTheDocument();
    expect(within(log).getByText(DAMAGE_SUMMARY)).toBeInTheDocument();
    await waitFor(() => expect(liveRegion()).toHaveTextContent(DAMAGE_SUMMARY));
  });

  it("disables fire controls for a side that is done firing, with the reason", async () => {
    const user = userEvent.setup();
    mockedApi.getGame.mockResolvedValue(
      makeGame({ phase: "combat", combat_done: { P1: true, P2: false } })
    );
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1/ }));

    expect(within(shipPanel()).getByRole("radio", { name: /^Port broadside/ })).toBeDisabled();
    expect(within(shipPanel()).getByRole("radio", { name: /^Starboard broadside/ })).toBeDisabled();
    expect(within(shipPanel()).getByText("P1 is done firing")).toBeInTheDocument();
  });

  // Port answers at once; starboard waits, so its arc request is still in flight when the side finishes
  function mockArcWithLateStarboard() {
    const arc = (hex: [number, number]) => ({
      arc_hexes: [hex],
      ships_in_arc: ["p2_frigate"],
      valid_targets: ["p2_frigate"],
      raking_targets: [],
      closest_distance: 2,
    });
    const late: { resolve: (() => void) | null } = { resolve: null };
    mockedApi.getBroadsideArc.mockImplementation((_gameId, _shipId, broadside) =>
      broadside === "L"
        ? Promise.resolve(arc([5, 3]))
        : new Promise((resolve) => (late.resolve = () => resolve(arc([5, 4]))))
    );
    return late;
  }

  function expectNoArcOnMap(container: HTMLElement) {
    // Arc hexes are drawn with a combat red border, and valid targets pulse their stroke
    expect(container.querySelectorAll('polygon[stroke="#a74a4a"]')).toHaveLength(0);
    expect(container.querySelectorAll('animate[attributeName="stroke-width"]')).toHaveLength(0);
  }

  // Selects HMS Swift's port broadside and target, starts a starboard arc request, and has P1
  // finish firing before that request answers
  async function selectThenFinishWithArcInFlight(
    user: ReturnType<typeof userEvent.setup>,
    late: { resolve: (() => void) | null }
  ) {
    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1/ }));
    await user.click(within(shipPanel()).getByRole("radio", { name: /^Port broadside/ }));
    await user.click(await within(shipPanel()).findByRole("button", { name: /^Target Vengeur/ }));
    await user.click(within(shipPanel()).getByRole("radio", { name: /^Starboard broadside/ }));
    expect(late.resolve).not.toBeNull();

    // Pressed from the keyboard: a mouse click outside the panel closes it once its 100 ms
    // click-outside delay has passed, and on a slow run the panel would then hide its controls
    screen.getByRole("button", { name: "P1: Done firing" }).focus();
    await user.keyboard("{Enter}");
    await act(async () => late.resolve?.());
  }

  it("clears the selected broadside, target and arc when that side finishes first", async () => {
    const user = userEvent.setup();
    const before = makeGame({ phase: "combat" });
    const late = mockArcWithLateStarboard();
    mockedApi.getGame.mockResolvedValue(before);
    mockedApi.finishCombat.mockResolvedValue({
      state: { ...before, revision: 1, combat_done: { P1: true, P2: false } },
      events: [],
    });
    const { container } = renderGamePage();

    await selectThenFinishWithArcInFlight(user, late);

    const panel = shipPanel();
    expect(await within(panel).findByText("P1 is done firing")).toBeInTheDocument();
    for (const radio of within(panel).getAllByRole("radio")) {
      expect(radio).toHaveAttribute("aria-checked", "false");
    }
    expect(within(panel).queryByRole("button", { name: /^Target / })).toBeNull();
    expect(within(panel).queryByRole("radiogroup", { name: "Select aim point" })).toBeNull();
    expectNoArcOnMap(container);
  });

  it("clears the broadside arc and target when the selected side finishes last", async () => {
    const user = userEvent.setup();
    const before = makeGame({ phase: "combat", combat_done: { P1: false, P2: true } });
    const late = mockArcWithLateStarboard();
    mockedApi.getGame.mockResolvedValue(before);
    mockedApi.finishCombat.mockResolvedValue({
      state: { ...before, revision: 1, phase: "reload", combat_done: { P1: true, P2: true } },
      events: [],
    });
    const { container } = renderGamePage();

    await selectThenFinishWithArcInFlight(user, late);

    await waitFor(() => expect(within(shipPanel()).queryByRole("radio")).toBeNull());
    expect(screen.queryByRole("button", { name: /done firing/i })).toBeNull();
    expectNoArcOnMap(container);
  });

  it("collapses and expands with a named button", async () => {
    const user = userEvent.setup();
    mockedApi.getGame.mockResolvedValue(makeGame({ event_log: twoTurnLog() }));
    renderGamePage();

    const log = await findEventLog();
    const collapse = within(log).getByRole("button", { name: /collapse event log/i });
    expect(collapse).toHaveAttribute("aria-expanded", "true");
    expect(within(log).getByText(MOVE_SUMMARY)).toBeVisible();

    await user.click(collapse);
    const expand = within(log).getByRole("button", { name: /expand event log/i });
    expect(expand).toHaveAttribute("aria-expanded", "false");
    expect(within(log).queryByText(MOVE_SUMMARY)).not.toBeVisible();

    await user.click(expand);
    expect(within(log).getByText(MOVE_SUMMARY)).toBeVisible();
  });

  it("adds and announces a new broadside after firing, without remounting", async () => {
    const user = userEvent.setup();
    const before = makeGame({
      phase: "combat",
      event_log: [makeEvent({ summary: MOVE_SUMMARY })],
    });
    const after: Game = {
      ...before,
      revision: 1,
      ships: {
        ...before.ships,
        p1_frigate: { ...before.ships.p1_frigate, load_L: "E" },
      },
      event_log: [
        ...before.event_log,
        makeEvent({
          phase: "combat",
          event_type: "broadside_fire",
          summary: FIRE_SUMMARY,
          metadata: { hits: 4, crew_casualties: 2 },
        }),
      ],
    };
    mockedApi.getGame.mockResolvedValue(before);
    mockedApi.getBroadsideArc.mockResolvedValue({
      arc_hexes: [],
      ships_in_arc: ["p2_frigate"],
      valid_targets: ["p2_frigate"],
      raking_targets: [],
      closest_distance: 2,
    });
    mockedApi.fireBroadside.mockResolvedValue({ state: after, events: [] });
    renderGamePage();

    const log = await findEventLog();
    expect(within(log).queryByText(FIRE_SUMMARY)).toBeNull();

    await user.click(screen.getByRole("button", { name: /^HMS Swift, P1/ }));
    await user.click(await screen.findByRole("radio", { name: /^Port broadside/ }));
    await user.click(await screen.findByRole("button", { name: /^Target Vengeur/ }));
    await user.click(screen.getByRole("button", { name: /^Fire port broadside/ }));

    expect(await within(log).findByText(FIRE_SUMMARY)).toBeInTheDocument();
    expect(screen.getByRole("region", { name: /event log/i })).toBe(log);
    await waitFor(() => expect(liveRegion()).toHaveTextContent(FIRE_SUMMARY));
    expect(liveRegion()).toHaveAttribute("aria-live", "polite");
  });

  it("announces the newest event after movement resolves", async () => {
    const user = userEvent.setup();
    const before = makeGame({
      p1_orders: { turn_number: 1, side: "P1", orders: [], ready: true },
      p2_orders: { turn_number: 1, side: "P2", orders: [], ready: true },
    });
    const after: Game = {
      ...before,
      revision: 1,
      phase: "combat",
      event_log: [
        makeEvent({ summary: MOVE_SUMMARY }),
        makeEvent({ event_type: "drift", summary: DRIFT_SUMMARY }),
      ],
    };
    mockedApi.getGame.mockResolvedValue(before);
    mockedApi.resolveMovement.mockResolvedValue({ state: after, events: after.event_log });
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /resolve movement/i }));

    const log = await findEventLog();
    expect(await within(log).findByText(DRIFT_SUMMARY)).toBeInTheDocument();
    await waitFor(() => expect(liveRegion()).toHaveTextContent(DRIFT_SUMMARY));
    expect(liveRegion()).toHaveAttribute("aria-live", "polite");
    expect(liveRegion()).not.toHaveTextContent(/phase changed/i);
    await waitFor(() => expect(alertRegion()).toHaveTextContent("Phase changed to Combat Phase"));
    expect(alertRegion()).not.toHaveTextContent(DRIFT_SUMMARY);
  });

  it("keeps the selected ship's panel open when the log is clicked", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    mockedApi.getGame.mockResolvedValue(makeGame({ event_log: twoTurnLog() }));
    renderGamePage();

    const log = await findEventLog();
    await user.click(screen.getByRole("button", { name: /^HMS Swift, P1/ }));
    expect(shipPanel()).toHaveClass("open");

    // The panel starts listening for outside clicks 100ms after it opens
    act(() => vi.advanceTimersByTime(150));
    await user.click(within(log).getByRole("button", { name: /collapse event log/i }));

    // A dismissal would clear the selection 300ms later and unmount the panel
    act(() => vi.advanceTimersByTime(400));
    expect(shipPanel()).toHaveClass("open");
  });
});

const END_REASON = "Vengeur struck its colours";
const PHASE_BUTTON = /resolve movement|done firing|advance to turn|movement complete|continue/i;

function endedGame(overrides: Partial<Game> = {}): Game {
  const game = makeGame({ phase: "combat", game_ended: true, winner: "P1" });
  return {
    ...game,
    ships: {
      ...game.ships,
      p2_frigate: { ...game.ships.p2_frigate, struck: true },
    },
    event_log: [
      makeEvent({ phase: "combat", event_type: "game_end", summary: END_REASON }),
    ],
    ...overrides,
  };
}

describe("GamePage after the game ends", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("hides the phase button, gives the reason and offers a new game", async () => {
    const user = userEvent.setup();
    mockedApi.getGame.mockResolvedValue(endedGame());
    renderGamePage();

    const banner = await endBanner();
    expect(within(banner).getByText("Game Over")).toBeInTheDocument();
    expect(within(banner).getByText(END_REASON)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: PHASE_BUTTON })).toBeNull();

    await user.click(screen.getByRole("button", { name: "New game" }));
    expect(await screen.findByText(HOME_PAGE_PROBE)).toBeInTheDocument();
  });

  it("shows no order or fire controls for a selected ship", async () => {
    const user = userEvent.setup();
    mockedApi.getGame.mockResolvedValue(endedGame());
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1/ }));
    expect(shipPanel()).toHaveClass("open");
    expect(screen.queryByRole("button", { name: /submit|update movement orders/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /mark orders as ready/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /fire .* broadside/i })).toBeNull();
    expect(screen.queryByRole("radiogroup", { name: /select broadside/i })).toBeNull();
  });

  it("shows DRAW! and the reason when both sides struck", async () => {
    mockedApi.getGame.mockResolvedValue(
      endedGame({
        winner: null,
        event_log: [
          makeEvent({ phase: "combat", event_type: "game_end", summary: "Both sides struck: draw" }),
        ],
      })
    );
    renderGamePage();

    const heading = await screen.findByRole("heading", { name: "DRAW!" });
    expect(
      within(heading.parentElement as HTMLElement).getByText("Both sides struck: draw")
    ).toBeInTheDocument();
  });

  it("names the struck ship when the log has no game_end event", async () => {
    mockedApi.getGame.mockResolvedValue(endedGame({ event_log: [] }));
    renderGamePage();

    expect(within(await endBanner()).getByText("Vengeur struck")).toBeInTheDocument();
  });

  it("clears the broadside arc and targets when a winning shot ends the game", async () => {
    const user = userEvent.setup();
    const before = makeGame({ phase: "combat" });
    const won = endedGame({ revision: 1 });
    let resolveStarboardArc: (() => void) | null = null;
    mockedApi.getBroadsideArc.mockImplementation((_gameId, _shipId, broadside) =>
      broadside === "L"
        ? Promise.resolve({
            arc_hexes: [[5, 3]],
            ships_in_arc: ["p2_frigate"],
            valid_targets: ["p2_frigate"],
            raking_targets: [],
            closest_distance: 2,
          })
        : new Promise((resolve) => {
            resolveStarboardArc = () =>
              resolve({
                arc_hexes: [[5, 4]],
                ships_in_arc: ["p2_frigate"],
                valid_targets: ["p2_frigate"],
                raking_targets: [],
                closest_distance: 2,
              });
          })
    );
    let resolveFire: () => void = () => {};
    mockedApi.fireBroadside.mockImplementation(
      () => new Promise((resolve) => (resolveFire = () => resolve({ state: won, events: [] })))
    );
    mockedApi.getGame.mockResolvedValue(before);
    const { container } = renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1/ }));
    await user.click(within(shipPanel()).getByRole("radio", { name: /^Port broadside/ }));
    await user.click(await within(shipPanel()).findByRole("button", { name: /^Target Vengeur/ }));
    await user.click(within(shipPanel()).getByRole("button", { name: /^Fire port broadside/ }));
    // Another arc request is still in flight when the winning shot lands
    await user.click(within(shipPanel()).getByRole("radio", { name: /^Starboard broadside/ }));
    expect(resolveStarboardArc).not.toBeNull();

    await act(async () => resolveFire());
    await act(async () => resolveStarboardArc?.());

    expect(await endBanner()).toBeInTheDocument();
    // Arc hexes are drawn with a combat red border, and valid targets pulse their stroke
    expect(container.querySelectorAll('polygon[stroke="#a74a4a"]')).toHaveLength(0);
    expect(container.querySelectorAll('animate[attributeName="stroke-width"]')).toHaveLength(0);
  });
});

describe("GamePage ship selection", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("switches to another ship with one click", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    mockedApi.getGame.mockResolvedValue(makeGame());
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1/ }));
    expect(shipPanel()).toHaveClass("open");

    // The panel starts listening for outside clicks 100ms after it opens
    act(() => vi.advanceTimersByTime(150));
    await user.click(screen.getByRole("button", { name: /^Vengeur, P2/ }));

    // A dismissal would clear the selection 300ms later
    act(() => vi.advanceTimersByTime(500));
    expect(shipPanel()).toHaveClass("open");
    expect(within(shipPanel()).getByRole("heading", { name: "Vengeur" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Vengeur, P2/ })).toHaveAttribute(
      "aria-pressed",
      "true"
    );
  });

  it("announces the selected ship's tracks out of their starting values", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const game = makeGame();
    game.ships.p1_frigate = makeShip({ hull: 10, crew: 9 });
    mockedApi.getGame.mockResolvedValue(game);
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1/ }));

    await waitFor(() =>
      expect(liveRegion()).toHaveTextContent(
        "Selected HMS Swift, P1. Hull 10 of 12, Rigging 10 of 10, Crew 9 of 10, Marines 2 of 2."
      )
    );
  });

  it("does not carry a movement draft over to the next ship", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    mockedApi.getGame.mockResolvedValue(makeGame({ phase: "planning" }));
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1/ }));
    await user.type(within(shipPanel()).getByRole("textbox", { name: /movement orders/i }), "1");
    expect(within(shipPanel()).getByRole("button", { name: "Submit movement orders" })).toBeEnabled();

    act(() => vi.advanceTimersByTime(150));
    await user.click(screen.getByRole("button", { name: /^Vengeur, P2/ }));
    act(() => vi.advanceTimersByTime(500));

    expect(within(shipPanel()).getByRole("heading", { name: "Vengeur" })).toBeInTheDocument();
    expect(within(shipPanel()).getByRole("textbox", { name: /movement orders/i })).toHaveValue("");
    expect(within(shipPanel()).getByRole("button", { name: "Submit movement orders" })).toBeDisabled();
  });

  it("keeps a ship selected right after Escape closes the panel", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    mockedApi.getGame.mockResolvedValue(makeGame());
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1/ }));
    await user.keyboard("{Escape}");
    expect(shipPanel()).not.toHaveClass("open");

    await user.click(screen.getByRole("button", { name: /^Vengeur, P2/ }));
    act(() => vi.advanceTimersByTime(500));

    expect(shipPanel()).toHaveClass("open");
    expect(within(shipPanel()).getByRole("heading", { name: "Vengeur" })).toBeInTheDocument();
  });

  it("ignores a late broadside arc response after switching ships", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const pending: Array<() => void> = [];
    mockedApi.getBroadsideArc.mockImplementation(
      () =>
        new Promise((resolve) => {
          pending.push(() =>
            resolve({
              arc_hexes: [[5, 3]],
              ships_in_arc: ["p2_frigate"],
              valid_targets: ["p2_frigate"],
              raking_targets: [],
              closest_distance: 2,
            })
          );
        })
    );
    mockedApi.getGame.mockResolvedValue(makeGame({ phase: "combat" }));
    const { container } = renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1/ }));
    await user.click(within(shipPanel()).getByRole("radio", { name: /^Port broadside/ }));
    expect(pending.length).toBeGreaterThan(0);

    act(() => vi.advanceTimersByTime(150));
    await user.click(screen.getByRole("button", { name: /^Vengeur, P2/ }));
    act(() => vi.advanceTimersByTime(500));

    // The arc request for HMS Swift answers only now
    await act(async () => pending.forEach((resolve) => resolve()));

    const panel = shipPanel();
    expect(within(panel).getByRole("heading", { name: "Vengeur" })).toBeInTheDocument();
    for (const radio of within(panel).getAllByRole("radio")) {
      expect(radio).toHaveAttribute("aria-checked", "false");
    }
    expect(within(panel).queryByRole("button", { name: /^Target / })).toBeNull();
    // Arc hexes are drawn with a combat red border, and valid targets pulse their stroke
    expect(container.querySelectorAll('polygon[stroke="#a74a4a"]')).toHaveLength(0);
    expect(container.querySelectorAll('animate[attributeName="stroke-width"]')).toHaveLength(0);
  });

  it("keeps the broadside arc when the selected ship is clicked again", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    mockedApi.getBroadsideArc.mockResolvedValue({
      arc_hexes: [[5, 3]],
      ships_in_arc: ["p2_frigate"],
      valid_targets: ["p2_frigate"],
      raking_targets: [],
      closest_distance: 2,
    });
    mockedApi.getGame.mockResolvedValue(makeGame({ phase: "combat" }));
    const { container } = renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1/ }));
    await user.click(within(shipPanel()).getByRole("radio", { name: /^Port broadside/ }));
    expect(await within(shipPanel()).findByRole("button", { name: /^Target Vengeur/ })).toBeInTheDocument();

    act(() => vi.advanceTimersByTime(150));
    await user.click(screen.getByRole("button", { name: /^HMS Swift, P1/ }));
    act(() => vi.advanceTimersByTime(500));

    const panel = shipPanel();
    expect(within(panel).getByRole("radio", { name: /^Port broadside/ })).toHaveAttribute(
      "aria-checked",
      "true"
    );
    expect(within(panel).getByRole("button", { name: /^Target Vengeur/ })).toBeInTheDocument();
    expect(container.querySelectorAll('polygon[stroke="#a74a4a"]').length).toBeGreaterThan(0);
  });

  it("keeps the next ship's broadside arc when a late fire succeeds", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const before = makeGame({ phase: "combat" });
    // The fire response is deserialized afresh, so every ship in it is a new object
    const after: Game = JSON.parse(JSON.stringify(before));
    after.revision = 1;
    after.ships.p1_frigate.load_L = "E";
    let resolveVengeurArc: () => void = () => {};
    mockedApi.getBroadsideArc.mockImplementation((_gameId, shipId) =>
      shipId === "p1_frigate"
        ? Promise.resolve({
            arc_hexes: [[5, 3]],
            ships_in_arc: ["p2_frigate"],
            valid_targets: ["p2_frigate"],
            raking_targets: [],
            closest_distance: 2,
          })
        : new Promise((resolve) => {
            resolveVengeurArc = () =>
              resolve({
                arc_hexes: [[3, 3]],
                ships_in_arc: ["p1_frigate"],
                valid_targets: ["p1_frigate"],
                raking_targets: [],
                closest_distance: 2,
              });
          })
    );
    let resolveFire: () => void = () => {};
    mockedApi.fireBroadside.mockImplementation(
      () => new Promise((resolve) => (resolveFire = () => resolve({ state: after, events: [] })))
    );
    mockedApi.getGame.mockResolvedValue(before);
    renderGamePage();

    // HMS Swift fires, and the answer is held back
    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1/ }));
    await user.click(within(shipPanel()).getByRole("radio", { name: /^Port broadside/ }));
    await user.click(await within(shipPanel()).findByRole("button", { name: /^Target Vengeur/ }));
    await user.click(within(shipPanel()).getByRole("button", { name: /^Fire port broadside/ }));

    // Vengeur picks a broadside while its arc request is still pending
    act(() => vi.advanceTimersByTime(150));
    await user.click(screen.getByRole("button", { name: /^Vengeur, P2/ }));
    act(() => vi.advanceTimersByTime(500));
    await user.click(within(shipPanel()).getByRole("radio", { name: /^Port broadside/ }));

    await act(async () => resolveFire());
    await act(async () => resolveVengeurArc());

    const panel = shipPanel();
    expect(within(panel).getByRole("heading", { name: "Vengeur" })).toBeInTheDocument();
    expect(within(panel).getByRole("radio", { name: /^Port broadside/ })).toHaveAttribute(
      "aria-checked",
      "true"
    );
    expect(within(panel).getByRole("button", { name: /^Target HMS Swift/ })).toBeInTheDocument();
  });
});

describe("GamePage readiness indicators", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  const READY_GREEN = "#4a8f4a";

  function readyGame(phase: GamePhase): Game {
    return makeGame({
      phase,
      p1_orders: {
        turn_number: 1,
        side: "P1",
        orders: [{ ship_id: "p1_frigate", movement_string: "1" }],
        ready: true,
      },
    });
  }

  // The ready stroke, its pulse and the checkmark badge
  function readinessMarks(ship: HTMLElement) {
    return [
      ship.querySelector(`circle[stroke="${READY_GREEN}"]`),
      ship.querySelector('animate[attributeName="opacity"]'),
      ship.querySelector(`circle[fill="${READY_GREEN}"]`),
    ];
  }

  async function findSwift() {
    return screen.findByRole("button", { name: /^HMS Swift, P1/ });
  }

  it("shows the stroke, pulse, badge and label in the planning phase", async () => {
    mockedApi.getGame.mockResolvedValue(readyGame("planning"));
    renderGamePage();

    // The ready state is set in an effect after the game loads
    const swift = await findSwift();
    await waitFor(() => expect(swift).toHaveAccessibleName(/, Ready$/));
    readinessMarks(swift).forEach((mark) => expect(mark).not.toBeNull());
  });

  it.each(["movement", "combat", "reload"] as const)(
    "shows none of them in the %s phase",
    async (phase) => {
      mockedApi.getGame.mockResolvedValue(readyGame(phase));
      renderGamePage();

      const swift = await findSwift();
      // Let the effect that sets the ready state run before checking
      await act(async () => {});
      expect(swift).not.toHaveAccessibleName(/ready/i);
      readinessMarks(swift).forEach((mark) => expect(mark).toBeNull());
    }
  );
});

describe("GamePage with a side whose ships have all struck", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("enables Resolve Movement when P1 is ready and P2 is auto-submitted", async () => {
    const game = makeGame({
      p1_orders: {
        turn_number: 1,
        side: "P1",
        orders: [{ ship_id: "p1_frigate", movement_string: "1" }],
        ready: true,
      },
      // The backend stores an all-struck side as submitted and ready with no orders
      p2_orders: { turn_number: 1, side: "P2", orders: [], ready: true },
    });
    game.ships.p2_frigate.struck = true;
    mockedApi.getGame.mockResolvedValue(game);
    renderGamePage();

    expect(await screen.findByRole("button", { name: /resolve movement/i })).toBeEnabled();
  });
});

describe("GamePage with a ship that sailed off the map", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  const HOLDS_THE_FIELD = "Vengeur has left the battle. The British hold the field.";

  it("does not draw the ship, lists it in the HUD and announces who holds the field", async () => {
    const user = userEvent.setup();
    const before = makeGame({
      p1_orders: { turn_number: 1, side: "P1", orders: [], ready: true },
      p2_orders: { turn_number: 1, side: "P2", orders: [], ready: true },
    });
    const after: Game = {
      ...before,
      revision: 1,
      phase: "reload",
      game_ended: true,
      winner: "P1",
      ships: { ...before.ships, p2_frigate: { ...before.ships.p2_frigate, escaped: true } },
      event_log: [
        makeEvent({ event_type: "ship_escaped", summary: "Vengeur sails off the map and leaves the battle" }),
        makeEvent({ event_type: "game_end", summary: HOLDS_THE_FIELD }),
      ],
    };
    mockedApi.getGame.mockResolvedValue(before);
    mockedApi.resolveMovement.mockResolvedValue({ state: after, events: after.event_log });
    renderGamePage();

    expect(await screen.findByRole("button", { name: /^Vengeur, / })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /resolve movement/i }));

    expect(within(await endBanner()).getByText(HOLDS_THE_FIELD)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Vengeur, / })).toBeNull();
    expect(screen.getByRole("button", { name: /^HMS Swift, / })).toBeInTheDocument();
    const escaped = screen.getByRole("list", { name: "Ships that left the battle" });
    expect(within(escaped).getByText("Vengeur (escaped)")).toBeInTheDocument();
    await waitFor(() => expect(alertRegion()).toHaveTextContent(HOLDS_THE_FIELD));
  });
});

describe("GamePage when the selected ship sails off the map", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("clears the selection and closes its panel while its side fights on", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const brig = makeShip({ id: "p2_brig", name: "Hardi", side: "P2", bow_hex: { col: 12, row: 4 }, stern_hex: { col: 12, row: 5 } });
    const before = makeGame({ phase: "movement" });
    before.ships.p2_brig = brig;
    const after: Game = {
      ...before,
      revision: 1,
      phase: "combat",
      ships: { ...before.ships, p2_frigate: { ...before.ships.p2_frigate, escaped: true } },
      event_log: [
        makeEvent({ event_type: "ship_escaped", summary: "Vengeur sails off the map and leaves the battle" }),
      ],
    };
    mockedApi.getGame.mockResolvedValue(before);
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^Vengeur, P2/ }));
    expect(shipPanel()).toHaveClass("open");

    // The other player resolved movement; the next poll brings the escape
    mockedApi.getGame.mockResolvedValue(after);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS);
    });

    // With no ship selected the panel is not rendered at all
    await waitFor(() => expect(shipPanel()).toBeNull());
    expect(screen.queryByRole("button", { name: /^Vengeur, / })).toBeNull();
    expect(screen.getByRole("button", { name: /^Hardi, P2/ })).toHaveAttribute("aria-pressed", "false");
  });
});

describe("GamePage map scale", () => {
  const MAP_AREA = { width: 1600, height: 650 };
  const HEX_SIZE = 38;

  // jsdom does no layout, so give the map container a size; the default is a 1600x1000 window's map area
  function stubMapArea(area = MAP_AREA) {
    const size = (dim: "width" | "height") =>
      function (this: HTMLElement) {
        return this.classList.contains("hex-map-container") ? area[dim] : 0;
      };
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(size("width"));
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockImplementation(size("height"));
  }

  // Two sloops whose bows sit in adjacent hexes near column 40, as in Crossing Paths
  function crossingGame(): Game {
    const p1 = makeShip({
      id: "p1_sloop",
      name: "HMS Wasp",
      bow_hex: { col: 40, row: 10 },
      stern_hex: { col: 40, row: 11 },
    });
    const p2 = makeShip({
      id: "p2_sloop",
      name: "FS Guêpe",
      side: "P2",
      bow_hex: { col: 41, row: 10 },
      stern_hex: { col: 41, row: 9 },
      facing: "S",
    });
    return makeGame({ map_width: 80, map_height: 20, ships: { [p1.id]: p1, [p2.id]: p2 } });
  }

  function mapContainer() {
    return document.querySelector(".hex-map-container") as HTMLElement;
  }

  function mapSvg() {
    return mapContainer().querySelector("svg") as SVGSVGElement;
  }

  beforeEach(() => {
    vi.clearAllMocks();
    stubMapArea();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("scrolls an 80-column map at the minimum hex size, centred on the ships", async () => {
    mockedApi.getGame.mockResolvedValue(crossingGame());
    renderGamePage();
    await screen.findByRole("button", { name: /^HMS Wasp, P1/ });

    const scale = MIN_SCREEN_HEX_PX / HEX_SIZE;
    const svg = mapSvg();
    expect(svg.getAttribute("width")).toMatch(/^\d+$/);
    expect(Number(svg.getAttribute("width"))).toBeGreaterThan(MAP_AREA.width);

    const layout = mapLayout(HEX_SIZE);
    const midX =
      ((hexToPixel({ col: 40, row: 10 }, layout).x + hexToPixel({ col: 41, row: 10 }, layout).x) / 2) *
      scale;
    const visibleCentre = mapContainer().scrollLeft + MAP_AREA.width / 2;
    expect(Math.abs(visibleCentre - midX)).toBeLessThanOrEqual(1.5 * MIN_SCREEN_HEX_PX);
  });

  it("selects each of two ships in adjacent hexes by a click on its hull", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    mockedApi.getGame.mockResolvedValue(crossingGame());
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Wasp, P1/ }));
    expect(shipPanel()).toHaveClass("open");
    expect(within(shipPanel()).getByRole("heading", { name: "HMS Wasp" })).toBeInTheDocument();

    // The panel starts listening for outside clicks 100ms after it opens
    act(() => vi.advanceTimersByTime(150));
    await user.click(screen.getByRole("button", { name: /^FS Guêpe, P2/ }));
    act(() => vi.advanceTimersByTime(500));
    expect(shipPanel()).toHaveClass("open");
    expect(within(shipPanel()).getByRole("heading", { name: "FS Guêpe" })).toBeInTheDocument();
  });

  it("fits a 25-column map to the screen without scrolling", async () => {
    mockedApi.getGame.mockResolvedValue(
      makeGame({ map_width: 25, map_height: 20 })
    );
    renderGamePage();
    await screen.findByRole("button", { name: /^HMS Swift, P1/ });

    const svg = mapSvg();
    expect(svg).toHaveAttribute("viewBox");
    expect(svg).toHaveAttribute("width", "100%");
    expect(svg).toHaveAttribute("height", "100%");
    expect(mapContainer().scrollLeft).toBe(0);
    expect(mapContainer().scrollTop).toBe(0);
  });

  it("keeps a map that scrolls only vertically centred horizontally", async () => {
    // A 1600x1000 window's map area with the game-over banner showing
    stubMapArea({ width: 1600, height: 475 });
    mockedApi.getGame.mockResolvedValue(makeGame({ map_width: 25, map_height: 20 }));
    renderGamePage();
    await screen.findByRole("button", { name: /^HMS Swift, P1/ });

    expect(mapContainer().style.justifyContent).toBe("center");
    expect(mapContainer().style.alignItems).toBe("flex-start");
  });

  it("keeps a map that scrolls only horizontally centred vertically", async () => {
    mockedApi.getGame.mockResolvedValue(crossingGame());
    renderGamePage();
    await screen.findByRole("button", { name: /^HMS Wasp, P1/ });

    expect(mapContainer().style.justifyContent).toBe("flex-start");
    expect(mapContainer().style.alignItems).toBe("center");
  });
});

describe("GamePage nations", () => {
  const nationalities = { P1: "british", P2: "french" } as const;

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows the side's flag and nation in the ship panel", async () => {
    const user = userEvent.setup();
    mockedApi.getGame.mockResolvedValue(makeGame({ nationalities }));
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, British, Hull/ }));

    const panel = shipPanel();
    expect(within(panel).getByRole("img", { name: "British ensign" })).toBeInTheDocument();
    expect(within(panel).getByText("British")).toBeInTheDocument();
    expect(within(panel).queryByText("P1")).toBeNull();
    await waitFor(() => expect(liveRegion()).toHaveTextContent(/^Selected HMS Swift, British\./));

    await user.click(screen.getByRole("button", { name: /^Vengeur, French, Hull/ }));
    expect(within(panel).getByRole("img", { name: "French tricolour" })).toBeInTheDocument();
    expect(within(panel).getByText("French")).toBeInTheDocument();
  });

  it("shows P1 and no flag for a side with no nation", async () => {
    const user = userEvent.setup();
    mockedApi.getGame.mockResolvedValue(makeGame());
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, P1, Hull/ }));

    const panel = shipPanel();
    expect(within(panel).getByText("P1")).toBeInTheDocument();
    expect(within(panel).queryByRole("img", { name: /ensign|tricolour/ })).toBeNull();
  });

  it("names the winning nation with its flag when the game ends", async () => {
    mockedApi.getGame.mockResolvedValue(endedGame({ nationalities }));
    renderGamePage();

    const heading = await screen.findByRole("heading", { name: "THE BRITISH WIN!" });
    const banner = heading.parentElement as HTMLElement;
    expect(within(banner).getByRole("img", { name: "British ensign" })).toBeInTheDocument();
  });

  it("announces the winning nation", async () => {
    const live = makeGame({ phase: "combat", nationalities, combat_done: { P1: true, P2: false } });
    const ended = endedGame({ nationalities, revision: 1 });
    mockedApi.getGame.mockResolvedValue(live);
    mockedApi.finishCombat.mockResolvedValue({ state: ended, events: [] });
    const user = userEvent.setup();
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: "French: Done firing" }));

    await waitFor(() => expect(alertRegion()).toHaveTextContent("The British win!"));
  });

  it("names each side's Done firing button by its nation", async () => {
    const user = userEvent.setup();
    mockedApi.getGame.mockResolvedValue(makeGame({ phase: "combat", nationalities }));
    renderGamePage();

    await user.click(await screen.findByRole("button", { name: /^HMS Swift, British/ }));
    expect(screen.getByRole("button", { name: "British: Done firing" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "French: Done firing" })).toBeInTheDocument();
  });
});

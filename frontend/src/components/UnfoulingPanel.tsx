// Unfouling phase panel - shown in the ship action panel's slot while the phase is 'unfouling'.
// Lists each ship of every pair fouled before this turn, with its attempt controls and last result.

import { useState } from "react";
import { api } from "../api/client";
import type { EventLogEntry, Game, Ship, Side } from "../types/game";
import { fouledPartners } from "../types/fouling";
import { SHIP_ACTION_PANEL_WIDTH } from "./ShipActionPanel";
import { sideLabel, sideVerb } from "../utils/nations";

interface UnfoulingPanelProps {
  game: Game;
  onGameUpdate: (game: Game) => void;
  // Told of each failed action, so the page can refetch a game that changed under it
  onActionError?: (err: unknown) => void;
}

interface PairRow {
  ship: Ship;
  partner: Ship;
}

const SIDES: Side[] = ["P1", "P2"];

// One row per ship of each pair fouled before this turn, in the scenario's ship order
function pairRows(game: Game): PairRow[] {
  return Object.values(game.ships).flatMap((ship) =>
    fouledPartners(ship, game.ships)
      .filter((partner) => ship.fouled_with[partner.id] < game.turn_number)
      .map((partner) => ({ ship, partner }))
  );
}

// The newest unfouling attempt this turn by the ship against the partner
function lastAttempt(game: Game, shipId: string, partnerId: string): EventLogEntry | undefined {
  return [...game.event_log]
    .reverse()
    .find(
      (e) =>
        e.event_type === "unfouling_attempt" &&
        e.turn_number === game.turn_number &&
        e.metadata?.ship_id === shipId &&
        e.metadata?.partner_ship_id === partnerId
    );
}

// Why the ship cannot attempt to unfoul from the partner, or null when it can
function attemptBlockedReason(game: Game, ship: Ship, partner: Ship): string | null {
  if (ship.struck) return `${ship.name} has struck`;
  if (game.unfouling_done[ship.side]) {
    return `${sideLabel(game, ship.side, true)} ${sideVerb(game, ship.side, "are", "is")} done unfouling`;
  }
  const attempted = game.unfouling_attempts.some(
    (a) => a.ship_id === ship.id && a.partner_ship_id === partner.id
  );
  if (attempted) return `Already tried with ${partner.name} this turn`;
  return null;
}

function canCutRigging(game: Game, ship: Ship): boolean {
  return ship.rigging > 0 && !game.unfouling_attempts.some((a) => a.ship_id === ship.id && a.cut_rigging);
}

const buttonStyle = (enabled: boolean): React.CSSProperties => ({
  padding: "8px 12px",
  fontFamily: "'Cinzel', serif",
  fontSize: "13px",
  fontWeight: 600,
  background: enabled ? "#6b4a9e" : "#d4c5a9",
  color: enabled ? "white" : "#5a4a3a",
  border: `2px solid ${enabled ? "#2c1810" : "#8b7355"}`,
  borderRadius: "4px",
  cursor: enabled ? "pointer" : "not-allowed",
});

export function UnfoulingPanel({ game, onGameUpdate, onActionError }: UnfoulingPanelProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Cut rigging checkbox state, by "<ship>:<partner>"
  const [cutRigging, setCutRigging] = useState<Record<string, boolean>>({});

  const run = async (request: () => Promise<{ state: Game }>, fallback: string) => {
    setBusy(true);
    setError(null);
    try {
      const response = await request();
      onGameUpdate(response.state);
    } catch (err) {
      setError(err instanceof Error ? err.message : fallback);
      onActionError?.(err);
    } finally {
      setBusy(false);
    }
  };

  const handleAttempt = (ship: Ship, partner: Ship, cut: boolean) =>
    run(
      () =>
        api.attemptUnfouling(game.id, game.turn_number, {
          ship_id: ship.id,
          partner_ship_id: partner.id,
          cut_rigging: cut,
        }),
      "Failed to attempt unfouling"
    );

  const handleDone = (side: Side) =>
    run(() => api.finishUnfouling(game.id, game.turn_number, side), "Failed to finish unfouling");

  const rows = pairRows(game);

  return (
    <aside
      role="complementary"
      aria-label="Unfouling panel"
      // The ship action panel's classes give it the same responsive layout
      className="ship-action-panel open unfouling-panel"
      style={{
        position: "fixed",
        right: 0,
        top: "80px",
        width: SHIP_ACTION_PANEL_WIDTH,
        height: "calc(100vh - 80px)",
        boxSizing: "border-box",
        background: "#f2ebdc",
        borderLeft: "3px solid #8b7355",
        boxShadow: "-4px 0 16px rgba(0, 0, 0, 0.3)",
        overflowY: "auto",
        padding: "18px",
        zIndex: 999,
        color: "#2c1810",
      }}
    >
      <h2
        style={{
          margin: "0 0 16px 0",
          paddingBottom: "12px",
          borderBottom: "2px solid #8b7355",
          fontFamily: "'IM Fell English', serif",
          fontSize: "22px",
          fontWeight: 700,
        }}
      >
        Unfouling
      </h2>

      {rows.map(({ ship, partner }) => {
        const key = `${ship.id}:${partner.id}`;
        const blocked = attemptBlockedReason(game, ship, partner);
        const cutAllowed = canCutRigging(game, ship);
        const cut = cutAllowed && (cutRigging[key] ?? false);
        const result = lastAttempt(game, ship.id, partner.id);
        const reasonId = `unfoul-reason-${ship.id}-${partner.id}`;
        return (
          <fieldset
            key={key}
            style={{
              margin: "0 0 12px 0",
              padding: "10px 12px",
              background: "rgba(255, 255, 255, 0.4)",
              border: "1px solid #8b7355",
              borderRadius: "4px",
            }}
          >
            <legend style={{ fontWeight: 700, fontSize: "13px", padding: "0 4px" }}>
              {ship.name} fouled with {partner.name}
            </legend>
            <label style={{ display: "flex", alignItems: "center", gap: "6px", fontSize: "12px", marginBottom: "8px" }}>
              <input
                type="checkbox"
                checked={cut}
                disabled={!cutAllowed || busy}
                onChange={(e) => setCutRigging((prev) => ({ ...prev, [key]: e.target.checked }))}
              />
              Cut one rigging square (+1)
            </label>
            <button
              type="button"
              onClick={() => handleAttempt(ship, partner, cut)}
              disabled={blocked !== null || busy}
              aria-describedby={blocked ? reasonId : undefined}
              style={buttonStyle(blocked === null && !busy)}
            >
              Attempt to unfoul
            </button>
            {blocked && (
              <div id={reasonId} style={{ marginTop: "6px", fontSize: "12px", color: "#5a4a3a" }}>
                {blocked}
              </div>
            )}
            {result && (
              <div style={{ marginTop: "6px", fontSize: "12px" }}>
                Last result: {result.summary}
              </div>
            )}
          </fieldset>
        );
      })}

      <div style={{ display: "flex", gap: "8px", marginTop: "16px" }}>
        {SIDES.map((side) => {
          const done = game.unfouling_done[side];
          return (
            <button
              key={side}
              type="button"
              onClick={() => handleDone(side)}
              disabled={done || busy}
              style={{ ...buttonStyle(!done && !busy), flex: 1 }}
            >
              {done ? `${sideLabel(game, side)} done` : `${sideLabel(game, side)}: Done unfouling`}
            </button>
          );
        })}
      </div>

      {error && (
        <div
          role="alert"
          style={{
            marginTop: "12px",
            padding: "8px",
            backgroundColor: "rgba(167, 74, 74, 0.1)",
            border: "1px solid #a74a4a",
            borderRadius: "4px",
            fontSize: "12px",
            color: "#a74a4a",
          }}
        >
          {error}
        </div>
      )}
    </aside>
  );
}

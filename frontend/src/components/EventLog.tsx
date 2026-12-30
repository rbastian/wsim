// Event log component for displaying game events, newest first

import { memo, useState } from "react";
import type { EventLogEntry, GamePhase } from "../types/game";

interface EventLogProps {
  events: EventLogEntry[];
  currentTurn: number;
}

type FilterOption = "all" | GamePhase;

// Memoized: it stays mounted under the map, and GamePage re-renders often
// (ship selection, path preview) while the events stay the same.
export const EventLog = memo(function EventLog({ events, currentTurn }: EventLogProps) {
  const [filter, setFilter] = useState<FilterOption>("all");
  const [typeFilter, setTypeFilter] = useState<string>("all");
  const [isOpen, setIsOpen] = useState(true);

  // Filter events by phase
  const filteredEvents = events.filter((event) => {
    if (filter !== "all" && event.phase !== filter) {
      return false;
    }
    if (typeFilter !== "all" && event.event_type !== typeFilter) {
      return false;
    }
    return true;
  });

  // Get unique event types for type filter dropdown
  const eventTypes = Array.from(new Set(events.map((e) => e.event_type))).sort();

  // Group events by turn
  const eventsByTurn = filteredEvents.reduce(
    (acc, event) => {
      if (!acc[event.turn_number]) {
        acc[event.turn_number] = [];
      }
      acc[event.turn_number].push(event);
      return acc;
    },
    {} as Record<number, EventLogEntry[]>
  );

  const phaseColors: Record<GamePhase, string> = {
    unfouling: "#6b4a9e",
    planning: "#2f5f9e",
    movement: "#2f7a4a",
    combat: "#a74a4a",
    reload: "#a0601a",
  };

  const formatDiceRoll = (event: EventLogEntry): string | null => {
    if (!event.dice_roll) return null;
    const { num_dice, die_type, rolls, total } = event.dice_roll;
    const rollsStr = rolls.join(", ");
    return `${num_dice}d${die_type}: [${rollsStr}] = ${total}`;
  };

  const formatModifiers = (modifiers?: Record<string, number>): string | null => {
    if (!modifiers || Object.keys(modifiers).length === 0) return null;
    const modStrs = Object.entries(modifiers).map(([key, value]) => {
      const sign = value >= 0 ? "+" : "";
      return `${key}: ${sign}${value}`;
    });
    return modStrs.join(", ");
  };

  const selectStyle = {
    padding: "2px 6px",
    fontSize: "12px",
    backgroundColor: "rgba(255, 255, 255, 0.5)",
    color: "#2c1810",
    border: "1px solid #8b7355",
    borderRadius: "4px",
    cursor: "pointer",
  };

  return (
    <section
      aria-labelledby="event-log-heading"
      style={{
        display: "flex",
        flexDirection: "column",
        height: isOpen ? "25vh" : "auto",
        background: "#f2ebdc",
        borderTop: "3px solid #8b7355",
        boxShadow: "0 -4px 16px rgba(0, 0, 0, 0.3)",
        color: "#2c1810",
        overflow: "hidden",
      }}
    >
      {/* Header */}
      <header
        style={{
          display: "flex",
          alignItems: "center",
          gap: "12px",
          padding: "6px 16px",
          borderBottom: isOpen ? "2px solid #8b7355" : "none",
          flexWrap: "wrap",
        }}
      >
        <button
          type="button"
          onClick={() => setIsOpen(!isOpen)}
          aria-expanded={isOpen}
          aria-controls="event-log-body"
          aria-label={isOpen ? "Collapse event log" : "Expand event log"}
          style={{ ...selectStyle, background: "none", padding: "2px 8px" }}
        >
          {isOpen ? "▼" : "▲"}
        </button>
        <h2
          id="event-log-heading"
          style={{
            margin: 0,
            fontFamily: "'Cinzel', serif",
            fontSize: "14px",
            fontWeight: 600,
            color: "#5a4a3a",
            textTransform: "uppercase",
            letterSpacing: "0.5px",
          }}
        >
          Event Log
        </h2>

        {isOpen && (
          <>
            <select
              aria-label="Filter events by phase"
              value={filter}
              onChange={(e) => setFilter(e.target.value as FilterOption)}
              style={selectStyle}
            >
              <option value="all">All Phases</option>
              <option value="unfouling">Unfouling</option>
              <option value="planning">Planning</option>
              <option value="movement">Movement</option>
              <option value="combat">Combat</option>
              <option value="reload">Reload</option>
            </select>

            <select
              aria-label="Filter events by type"
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
              style={selectStyle}
            >
              <option value="all">All Types</option>
              {eventTypes.map((type) => (
                <option key={type} value={type}>
                  {type}
                </option>
              ))}
            </select>

            <span style={{ fontSize: "12px", color: "#5a4a3a" }}>
              {filteredEvents.length} events
            </span>
          </>
        )}
      </header>

      {/* Events list, newest turn first and newest event first within a turn */}
      <div
        id="event-log-body"
        hidden={!isOpen}
        style={{
          flex: 1,
          overflowY: "auto",
          padding: "8px 16px",
        }}
      >
        {Object.keys(eventsByTurn).length === 0 ? (
          <p
            style={{
              textAlign: "center",
              margin: "1rem 0",
              color: "#5a4a3a",
              fontSize: "13px",
              fontStyle: "italic",
            }}
          >
            No events to display
          </p>
        ) : (
          Object.entries(eventsByTurn)
            .sort(([a], [b]) => Number(b) - Number(a))
            .map(([turn, turnEvents]) => (
              <div key={turn} style={{ marginBottom: "12px" }}>
                {/* Turn header */}
                <h3
                  style={{
                    margin: "0 0 6px 0",
                    padding: "4px 10px",
                    backgroundColor: Number(turn) === currentTurn ? "rgba(74, 143, 74, 0.2)" : "rgba(139, 125, 107, 0.2)",
                    borderLeft: "3px solid #8b7355",
                    fontFamily: "'Cinzel', serif",
                    fontSize: "12px",
                    fontWeight: "bold",
                    color: "#2c1810",
                    letterSpacing: "0.5px",
                  }}
                >
                  TURN {turn}
                  {Number(turn) === currentTurn && (
                    <span style={{ marginLeft: "8px", color: "#2f7a4a" }}>(CURRENT)</span>
                  )}
                </h3>

                {/* Events for this turn */}
                <ol style={{ listStyle: "none", margin: 0, padding: 0 }}>
                  {[...turnEvents]
                    .reverse()
                    .map((event, i) => (
                      <li
                        key={`${turn}-${turnEvents.length - 1 - i}`}
                        style={{
                          marginBottom: "6px",
                          padding: "8px 10px",
                          backgroundColor: "rgba(255, 255, 255, 0.4)",
                          border: "1px solid #8b7355",
                          borderRadius: "4px",
                          fontSize: "12px",
                        }}
                      >
                        {/* Phase badge and event type */}
                        <div style={{ display: "flex", gap: "8px", marginBottom: "4px" }}>
                          <span
                            style={{
                              padding: "2px 6px",
                              backgroundColor: phaseColors[event.phase] + "20",
                              color: phaseColors[event.phase],
                              borderRadius: "3px",
                              fontSize: "10px",
                              fontWeight: "bold",
                              textTransform: "uppercase",
                              letterSpacing: "0.5px",
                            }}
                          >
                            {event.phase}
                          </span>
                          <span style={tagStyle}>
                            {event.event_type}
                          </span>
                          {event.event_type === "broadside_fire" &&
                            fireTags(event.metadata).map((tag) => (
                              <span key={tag} style={tagStyle}>
                                {tag}
                              </span>
                            ))}
                        </div>

                        {/* Summary */}
                        <div style={{ lineHeight: "1.5" }}>{event.summary}</div>

                        {/* Broadside results, and the damage that lands when combat ends */}
                        {(event.event_type === "broadside_fire" ||
                          event.event_type === "damage_applied") && (
                          <BroadsideDetails metadata={event.metadata} />
                        )}

                        {/* Fouling and unfouling rolls */}
                        {(event.event_type === "fouling_check" ||
                          event.event_type === "unfouling_attempt") && (
                          <RollDetails metadata={event.metadata} />
                        )}

                        {/* Dice roll */}
                        {event.dice_roll && (
                          <div
                            style={{
                              color: "#2f5f9e",
                              fontSize: "11px",
                              fontFamily: "monospace",
                              marginTop: "4px",
                            }}
                          >
                            🎲 {formatDiceRoll(event)}
                          </div>
                        )}

                        {/* Modifiers */}
                        {event.modifiers && Object.keys(event.modifiers).length > 0 && (
                          <div
                            style={{
                              color: "#a0601a",
                              fontSize: "11px",
                              fontFamily: "monospace",
                              marginTop: "4px",
                            }}
                          >
                            ⚙️ {formatModifiers(event.modifiers)}
                          </div>
                        )}
                      </li>
                    ))}
                </ol>
              </div>
            ))
        )}
      </div>
    </section>
  );
});

const tagStyle = {
  padding: "2px 6px",
  backgroundColor: "rgba(139, 125, 107, 0.2)",
  color: "#4a3a2a",
  borderRadius: "3px",
  fontSize: "10px",
};

// A broadside rolls the raking number only when it rakes and is not an initial
// broadside, which rolls the plain number with the initial shift instead.
function isRakingShot(metadata?: Record<string, unknown>): boolean {
  return metadata?.rake === true && metadata.initial !== true;
}

// The tags of a broadside_fire card: "Rake" for a raking shot, "Initial broadside"
// for an initial broadside.
function fireTags(metadata?: Record<string, unknown>): string[] {
  if (isRakingShot(metadata)) return ["Rake"];
  if (metadata?.initial === true) return ["Initial broadside"];
  return [];
}

// The Hit Table a broadside rolled on, or "Automatic miss"; null when the metadata
// has no table (older games).
function tableDetail(metadata: Record<string, unknown>): string | null {
  if (metadata.final_table === null) return "Automatic miss";
  if (typeof metadata.final_table !== "number") return null;
  return `Table ${metadata.final_table}${isRakingShot(metadata) ? " (raking)" : ""}`;
}

const BROADSIDE_LOSSES = [
  ["Hull", "hull_lost"],
  ["Rigging", "rigging_lost"],
  ["Crew", "crew_lost"],
  ["Guns", "guns_lost"],
] as const;

// ["Hull -2", "Crew -2"] from [name, amount] pairs, leaving out zeros
function lossList(losses: [string, unknown][]): string[] {
  return losses.filter(([, lost]) => lost !== 0).map(([name, lost]) => `${name} -${lost}`);
}

// The hits a pending broadside rolled. A broadside fired before the Hit Tables
// (older games) gave its hits on the aim point, with crew casualties and gun damage.
function pendingHits(metadata: Record<string, unknown>): [string, unknown][] {
  if (typeof metadata.hull_hits === "number") {
    return [
      ["Hull", metadata.hull_hits],
      ["Rigging", metadata.rigging_hits],
      ["Crew", metadata.crew_hits],
      ["Guns", metadata.gun_hits],
    ];
  }
  return [
    [metadata.aim === "rigging" ? "Rigging" : "Hull", metadata.hits ?? 0],
    ["Crew", metadata.crew_casualties ?? 0],
    ["Guns", metadata.gun_damage ?? 0],
  ];
}

// The aim, what the target lost and the target's state after a broadside or after
// combat ends, from the event's metadata. A pending broadside shows the losses it
// rolled, which land at the end of combat. Events without the loss keys (older
// games) show the raw hits and casualties instead. Each field shows only when the
// metadata has it.
function BroadsideDetails({ metadata }: { metadata?: Record<string, unknown> }) {
  if (!metadata) return null;

  const details: string[] = [];
  if (metadata.pending === true) {
    if (typeof metadata.aim === "string") details.push(`Aimed at ${metadata.aim}`);
    const table = tableDetail(metadata);
    if (table) details.push(table);
    const rolled = lossList(pendingHits(metadata));
    details.push(`Rolled: ${rolled.join(", ") || "no damage"} at end of combat`);
  } else if (BROADSIDE_LOSSES.every(([, key]) => typeof metadata[key] === "number")) {
    if (typeof metadata.aim === "string") details.push(`Aimed at ${metadata.aim}`);
    const losses = lossList(BROADSIDE_LOSSES.map(([name, key]) => [name, metadata[key]]));
    details.push(...(losses.length > 0 ? losses : ["No damage"]));
  } else {
    if (typeof metadata.hits === "number") details.push(`Hits: ${metadata.hits}`);
    if (typeof metadata.crew_casualties === "number") {
      details.push(`Crew casualties: ${metadata.crew_casualties}`);
    }
    if (typeof metadata.gun_damage === "number") details.push(`Gun damage: ${metadata.gun_damage}`);
  }

  const after = metadata.target_state_after as
    | { hull?: number; rigging?: number; crew?: number; struck?: boolean }
    | undefined;
  if (after && typeof after === "object") {
    const parts: string[] = [];
    if (typeof after.hull === "number") parts.push(`Hull ${after.hull}`);
    if (typeof after.rigging === "number") parts.push(`Rigging ${after.rigging}`);
    if (typeof after.crew === "number") parts.push(`Crew ${after.crew}`);
    if (after.struck) parts.push("struck");
    if (parts.length > 0) details.push(`Target after: ${parts.join(", ")}`);
  }

  if (details.length === 0) return null;

  return (
    <div style={{ display: "flex", gap: "12px", flexWrap: "wrap", marginTop: "4px", fontWeight: 600, color: "#a74a4a" }}>
      {details.map((detail) => (
        <span key={detail}>{detail}</span>
      ))}
    </div>
  );
}

// The dice, each modifier and the total of a fouling or unfouling roll, from the
// event's metadata. Each part shows only when the metadata has it.
function RollDetails({ metadata }: { metadata?: Record<string, unknown> }) {
  if (!metadata) return null;

  const details: string[] = [];
  const { dice, modifiers, total } = metadata;
  if (Array.isArray(dice) && dice.length > 0) details.push(`Dice ${dice.join(" + ")}`);
  if (modifiers && typeof modifiers === "object") {
    for (const [name, value] of Object.entries(modifiers as Record<string, number>)) {
      details.push(`${name} ${value >= 0 ? "+" : ""}${value}`);
    }
  }
  if (typeof total === "number") details.push(`Total ${total}`);

  if (details.length === 0) return null;

  return (
    <div style={{ display: "flex", gap: "12px", flexWrap: "wrap", marginTop: "4px", fontWeight: 600, color: "#6b4a9e" }}>
      {details.map((detail) => (
        <span key={detail}>{detail}</span>
      ))}
    </div>
  );
}

// Combat controls component for the combat phase
// Provides broadside selector, target selector, aim point selector, and fire button
// Styled with combat red theme and period typography per UX_REDESIGN.md Phase 4, Bead 8

import { useState, useEffect, useRef } from "react";
import type {
  Ship,
  Game,
  Broadside,
  AimPoint,
  BroadsideArcResponse,
  CombatPreviewResponse,
} from "../types/game";
import { api } from "../api/client";
import { shipRange } from "../utils/hexDistance";
import { sideSubject } from "../utils/nations";
import { HULL_MAX_RANGE } from "../utils/rangeBands";
import { RangeBandLegend } from "./RangeBandLegend";

interface CombatControlsProps {
  ship: Ship;
  game: Game;
  onGameUpdate: (game: Game) => void;
  // Told of each failed action, so the page can refetch a game that changed under it
  onActionError?: (err: unknown) => void;
  onBroadsideSelected: (shipId: string, broadside: Broadside) => void;
  onClearArc: () => void;
  onTargetSelected?: (targetId: string | null) => void;
  arcData: BroadsideArcResponse | null;
}

// Helper to check if broadside is loaded
function isBroadsideLoaded(ship: Ship, broadside: Broadside): boolean {
  const loadState = broadside === "L" ? ship.load_L : ship.load_R;
  return loadState === "R"; // R = Roundshot (loaded)
}

// The preview line, worded like the broadside_fire log line, for example
// 'Range 3, 10 guns, Table 2 (base 1, Crack +1), raking'
function previewText(preview: CombatPreviewResponse): string {
  const number = preview.base_table + preview.shifts.reduce((sum, shift) => sum + shift.value, 0);
  const head = `Range ${preview.range}, ${preview.guns_firing} guns`;
  if (preview.final_table === null) return `${head}, Table ${number}: automatic miss`;

  const parts = [
    `base ${preview.base_table}`,
    ...preview.shifts.map((shift) => `${shift.label} ${shift.value > 0 ? "+" : ""}${shift.value}`),
  ];
  if (number > preview.final_table) parts.push(`capped at ${preview.final_table}`);
  return (
    `${head}, Table ${preview.final_table} (${parts.join(", ")})` +
    (isRakingShot(preview) ? ", raking" : "") +
    (preview.initial ? ", initial broadside" : "") +
    (preview.rake && preview.initial ? " (rake bonus not used: initial broadside)" : "")
  );
}

// An initial broadside that rakes rolls the plain number with the initial shift,
// so only a rake that is not an initial broadside uses the raking number.
function isRakingShot(preview: CombatPreviewResponse): boolean {
  return preview.rake && !preview.initial;
}

const tagStyle = {
  padding: "1px 5px",
  background: "#a73a3a",
  color: "white",
  borderRadius: "3px",
  fontSize: "10px",
  fontWeight: 700,
  letterSpacing: "0.5px",
};

export function CombatControls({
  ship,
  game,
  onGameUpdate,
  onActionError,
  onBroadsideSelected,
  onClearArc,
  onTargetSelected,
  arcData,
}: CombatControlsProps) {
  const [selectedBroadside, setSelectedBroadside] = useState<Broadside | null>(null);
  const [selectedTarget, setSelectedTarget] = useState<string | null>(null);
  const [selectedAim, setSelectedAim] = useState<AimPoint>("hull");
  const [firing, setFiring] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The preview of the chosen broadside and target
  const [preview, setPreview] = useState<CombatPreviewResponse | null>(null);
  // Counts preview requests; a response whose number is no longer current is dropped
  const previewRequestRef = useRef(0);

  // Reset selections when ship changes
  useEffect(() => {
    setSelectedBroadside(null);
    setSelectedTarget(null);
    setSelectedAim("hull");
    setError(null);
    onClearArc();
  }, [ship.id, onClearArc]);

  // Clear the arc when these controls unmount, for example when combat ends
  useEffect(() => onClearArc, [onClearArc]);

  // Update arc visualization when broadside is selected
  useEffect(() => {
    if (selectedBroadside) {
      onBroadsideSelected(ship.id, selectedBroadside);
    } else {
      onClearArc();
    }
  }, [ship.id, selectedBroadside, onBroadsideSelected, onClearArc]);

  // Notify parent of target selection changes
  useEffect(() => {
    if (onTargetSelected) {
      onTargetSelected(selectedTarget);
    }
  }, [selectedTarget, onTargetSelected]);

  // Fetch the preview when a broadside and target are chosen; a poll does not fetch it again
  useEffect(() => {
    const requestId = ++previewRequestRef.current;
    // The old preview must not show while a new one loads or after it fails
    setPreview(null);
    if (!selectedBroadside || !selectedTarget) return;
    api
      .getCombatPreview(game.id, game.turn_number, ship.id, selectedBroadside, selectedTarget)
      .then((data) => {
        if (requestId === previewRequestRef.current) setPreview(data);
      })
      .catch((err) => console.error("Failed to fetch combat preview:", err));
  }, [game.id, game.turn_number, ship.id, selectedBroadside, selectedTarget]);

  const handleBroadsideSelect = (broadside: Broadside) => {
    if (!isBroadsideLoaded(ship, broadside)) return;
    setSelectedBroadside(broadside);
    setSelectedTarget(null); // Reset target when changing broadside
  };

  const handleFire = async () => {
    if (!selectedBroadside || !selectedTarget) {
      setError("Please select a broadside and target");
      return;
    }

    setFiring(true);
    setError(null);

    try {
      const response = await api.fireBroadside(game.id, game.turn_number, {
        ship_id: ship.id,
        broadside: selectedBroadside,
        target_ship_id: selectedTarget,
        aim: selectedAim,
      });

      // Update game state
      onGameUpdate(response.state);

      // Reset selections after successful fire. Clearing the broadside clears the arc through
      // the effect above, which does not run once another ship's controls have replaced these.
      setSelectedBroadside(null);
      setSelectedTarget(null);
      setSelectedAim("hull");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fire broadside");
      onActionError?.(err);
      console.error("Failed to fire broadside:", err);
    } finally {
      setFiring(false);
    }
  };

  // A side that is done firing cannot fire again this combat phase
  const sideDone = game.combat_done[ship.side];

  // Check if ship has any loaded broadsides
  const hasLoadedBroadsides =
    isBroadsideLoaded(ship, "L") || isBroadsideLoaded(ship, "R");

  if (!hasLoadedBroadsides) {
    return (
      <section style={{ marginTop: "24px" }}>
        <p
          style={{
            fontSize: "13px",
            color: "#5a4a3a",
            fontStyle: "italic",
            textAlign: "center",
            padding: "16px",
            backgroundColor: "rgba(255, 255, 255, 0.3)",
            border: "2px solid #8b7355",
            borderRadius: "6px",
          }}
        >
          No loaded broadsides available
        </p>
      </section>
    );
  }

  // Get target ships from arc data, by the same ship-to-ship range as the gunnery tables
  const shipsInArc =
    selectedBroadside && arcData
      ? arcData.ships_in_arc
          .filter((shipId) => game.ships[shipId])
          .map((shipId) => {
            const targetShip = game.ships[shipId];
            const isValid = arcData.valid_targets.includes(shipId);
            const isRake = arcData.raking_targets.includes(shipId);
            const distance = shipRange(ship, targetShip);
            return { ship: targetShip, distance, isValid, isRake };
          })
          .sort((a, b) => a.distance - b.distance)
      : [];
  const nearestValid = Math.min(
    ...shipsInArc.filter((target) => target.isValid).map((target) => target.distance)
  );
  // Why a ship in the arc is not a valid target
  const targetShips = shipsInArc.map((target) => {
    let reason: string | null = null;
    if (!target.isValid) {
      if (target.distance > nearestValid) reason = "Not closest target";
      else if (target.ship.side !== ship.side && !target.ship.struck)
        reason = "Out of reach of this broadside";
      else reason = "Not a valid target";
    }
    return { ...target, reason };
  });

  const targetRange = targetShips.find((target) => target.ship.id === selectedTarget)?.distance;
  const riggingOnly = targetRange !== undefined && targetRange > HULL_MAX_RANGE;

  const handleTargetSelect = (targetId: string, distance: number) => {
    setSelectedTarget(targetId);
    if (distance > HULL_MAX_RANGE) setSelectedAim("rigging");
  };

  return (
    <section
      aria-labelledby="combat-heading"
      style={{
        marginTop: "24px",
        fontFamily: "'Cinzel', serif",
      }}
    >
      <h3
        id="combat-heading"
        style={{
          margin: "0 0 16px 0",
          fontSize: "14px",
          fontWeight: 600,
          color: "#5a4a3a",
          textTransform: "uppercase",
          letterSpacing: "0.5px",
        }}
      >
        Combat Actions
      </h3>

      {sideDone && (
        <p
          id="combat-done-reason"
          style={{ margin: "0 0 12px 0", fontSize: "13px", color: "#5a4a3a", fontStyle: "italic" }}
        >
          {sideSubject(game, ship.side, "are", "is")} done firing
        </p>
      )}

      {/* Broadside Selector */}
      <div
        role="radiogroup"
        aria-label="Select broadside"
        style={{ display: "flex", gap: "12px", marginBottom: "16px", opacity: sideDone ? 0.4 : 1 }}
      >
        {/* Port (L) */}
        <button
          className="broadside-button"
          role="radio"
          aria-checked={selectedBroadside === "L"}
          aria-label={`Port broadside, ${ship.guns_L} guns, ${
            isBroadsideLoaded(ship, "L") ? "Loaded" : "Empty"
          }`}
          onClick={() => handleBroadsideSelect("L")}
          disabled={sideDone || !isBroadsideLoaded(ship, "L")}
          aria-describedby={sideDone ? "combat-done-reason" : undefined}
          style={{
            flex: 1,
            padding: "16px",
            fontFamily: "'Cinzel', serif",
            fontSize: "16px",
            fontWeight: 700,
            background:
              isBroadsideLoaded(ship, "L") && selectedBroadside === "L"
                ? "#a74a4a"
                : isBroadsideLoaded(ship, "L")
                  ? "#d4c5a9"
                  : "rgba(139, 125, 107, 0.3)",
            color:
              isBroadsideLoaded(ship, "L") && selectedBroadside === "L"
                ? "white"
                : isBroadsideLoaded(ship, "L")
                  ? "#2c1810"
                  : "#8b7d6b",
            border:
              selectedBroadside === "L"
                ? "2px solid #f4d03f"
                : "2px solid #8b7355",
            borderRadius: "6px",
            cursor: isBroadsideLoaded(ship, "L") ? "pointer" : "not-allowed",
            transition: "all 0.2s",
            position: "relative",
            opacity: isBroadsideLoaded(ship, "L") ? 1 : 0.4,
            transform:
              isBroadsideLoaded(ship, "L") && selectedBroadside === "L"
                ? "scale(1.05)"
                : "scale(1)",
            boxShadow:
              isBroadsideLoaded(ship, "L") && selectedBroadside === "L"
                ? "0 0 12px rgba(244, 208, 63, 0.5)"
                : "none",
          }}
          onMouseEnter={(e) => {
            if (isBroadsideLoaded(ship, "L") && selectedBroadside !== "L") {
              e.currentTarget.style.transform = "translateY(-2px)";
              e.currentTarget.style.boxShadow = "0 4px 12px rgba(0, 0, 0, 0.2)";
            }
          }}
          onMouseLeave={(e) => {
            if (selectedBroadside !== "L") {
              e.currentTarget.style.transform = "scale(1)";
              e.currentTarget.style.boxShadow = "none";
            }
          }}
        >
          <div>PORT (L)</div>
          <div style={{ fontSize: "12px", marginTop: "4px", fontWeight: 400 }}>
            {ship.guns_L} guns
          </div>
          {/* Load badge */}
          {isBroadsideLoaded(ship, "L") && (
            <div
              style={{
                position: "absolute",
                top: "-8px",
                right: "-8px",
                width: "24px",
                height: "24px",
                borderRadius: "50%",
                background: "#4a8f4a",
                border: "2px solid #f2ebdc",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                fontSize: "10px",
                fontWeight: 700,
                color: "white",
              }}
            >
              ●
            </div>
          )}
        </button>

        {/* Starboard (R) */}
        <button
          className="broadside-button"
          role="radio"
          aria-checked={selectedBroadside === "R"}
          aria-label={`Starboard broadside, ${ship.guns_R} guns, ${
            isBroadsideLoaded(ship, "R") ? "Loaded" : "Empty"
          }`}
          onClick={() => handleBroadsideSelect("R")}
          disabled={sideDone || !isBroadsideLoaded(ship, "R")}
          aria-describedby={sideDone ? "combat-done-reason" : undefined}
          style={{
            flex: 1,
            padding: "16px",
            fontFamily: "'Cinzel', serif",
            fontSize: "16px",
            fontWeight: 700,
            background:
              isBroadsideLoaded(ship, "R") && selectedBroadside === "R"
                ? "#a74a4a"
                : isBroadsideLoaded(ship, "R")
                  ? "#d4c5a9"
                  : "rgba(139, 125, 107, 0.3)",
            color:
              isBroadsideLoaded(ship, "R") && selectedBroadside === "R"
                ? "white"
                : isBroadsideLoaded(ship, "R")
                  ? "#2c1810"
                  : "#8b7d6b",
            border:
              selectedBroadside === "R"
                ? "2px solid #f4d03f"
                : "2px solid #8b7355",
            borderRadius: "6px",
            cursor: isBroadsideLoaded(ship, "R") ? "pointer" : "not-allowed",
            transition: "all 0.2s",
            position: "relative",
            opacity: isBroadsideLoaded(ship, "R") ? 1 : 0.4,
            transform:
              isBroadsideLoaded(ship, "R") && selectedBroadside === "R"
                ? "scale(1.05)"
                : "scale(1)",
            boxShadow:
              isBroadsideLoaded(ship, "R") && selectedBroadside === "R"
                ? "0 0 12px rgba(244, 208, 63, 0.5)"
                : "none",
          }}
          onMouseEnter={(e) => {
            if (isBroadsideLoaded(ship, "R") && selectedBroadside !== "R") {
              e.currentTarget.style.transform = "translateY(-2px)";
              e.currentTarget.style.boxShadow = "0 4px 12px rgba(0, 0, 0, 0.2)";
            }
          }}
          onMouseLeave={(e) => {
            if (selectedBroadside !== "R") {
              e.currentTarget.style.transform = "scale(1)";
              e.currentTarget.style.boxShadow = "none";
            }
          }}
        >
          <div>STARBOARD (R)</div>
          <div style={{ fontSize: "12px", marginTop: "4px", fontWeight: 400 }}>
            {ship.guns_R} guns
          </div>
          {/* Load badge */}
          {isBroadsideLoaded(ship, "R") && (
            <div
              style={{
                position: "absolute",
                top: "-8px",
                right: "-8px",
                width: "24px",
                height: "24px",
                borderRadius: "50%",
                background: "#4a8f4a",
                border: "2px solid #f2ebdc",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                fontSize: "10px",
                fontWeight: 700,
                color: "white",
              }}
            >
              ●
            </div>
          )}
        </button>
      </div>

      {/* The arc on the map is shaded in these range bands */}
      {selectedBroadside && <RangeBandLegend />}

      {/* Target Selector */}
      {selectedBroadside && (
        <div
          style={{
            marginTop: "20px",
            padding: "16px",
            background: "rgba(255, 255, 255, 0.3)",
            border: "2px solid #8b7355",
            borderRadius: "6px",
          }}
        >
          <h4
            style={{
              margin: "0 0 12px 0",
              fontSize: "13px",
              fontWeight: 600,
              color: "#2c1810",
              textTransform: "uppercase",
              letterSpacing: "0.5px",
            }}
          >
            Select Target
          </h4>
          {targetShips.length === 0 ? (
            <p
              style={{
                fontSize: "13px",
                color: "#5a4a3a",
                fontStyle: "italic",
                margin: 0,
              }}
            >
              No valid targets in arc
            </p>
          ) : (
            <div
              style={{
                maxHeight: "200px",
                overflowY: "auto",
                display: "flex",
                flexDirection: "column",
                gap: "8px",
              }}
            >
              {targetShips.map(({ ship: targetShip, distance, isValid, isRake, reason }) => (
                <button
                  className="target-item"
                  key={targetShip.id}
                  onClick={() => isValid && handleTargetSelect(targetShip.id, distance)}
                  disabled={!isValid}
                  aria-label={`Target ${targetShip.name}, ${distance} hexes away, Hull ${targetShip.hull}, Rigging ${targetShip.rigging}${reason ? `, not valid - ${reason.toLowerCase()}` : ', valid target'}${isRake ? ", rake" : ""}`}
                  aria-pressed={selectedTarget === targetShip.id}
                  style={{
                    padding: "12px",
                    background:
                      selectedTarget === targetShip.id
                        ? "rgba(244, 208, 63, 0.1)"
                        : "white",
                    border:
                      selectedTarget === targetShip.id
                        ? "2px solid #f4d03f"
                        : "2px solid #8b7355",
                    borderRadius: "4px",
                    cursor: isValid ? "pointer" : "not-allowed",
                    textAlign: "left",
                    transition: "all 0.2s",
                    opacity: isValid ? 1 : 0.5,
                    boxShadow:
                      selectedTarget === targetShip.id
                        ? "0 0 8px rgba(244, 208, 63, 0.3)"
                        : "none",
                  }}
                  onMouseEnter={(e) => {
                    if (isValid && selectedTarget !== targetShip.id) {
                      e.currentTarget.style.borderColor = "#a74a4a";
                      e.currentTarget.style.transform = "translateX(4px)";
                    }
                  }}
                  onMouseLeave={(e) => {
                    if (selectedTarget !== targetShip.id) {
                      e.currentTarget.style.borderColor = "#8b7355";
                      e.currentTarget.style.transform = "translateX(0)";
                    }
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      marginBottom: "4px",
                    }}
                  >
                    <span
                      style={{
                        fontSize: "13px",
                        fontWeight: 600,
                        color: "#2c1810",
                      }}
                    >
                      {targetShip.name}
                      {isRake && <span style={{ ...tagStyle, marginLeft: "6px" }}>Rake</span>}
                    </span>
                    <span
                      style={{
                        fontSize: "11px",
                        fontWeight: 600,
                        color: isValid ? "#4a8f4a" : "#8b7d6b",
                      }}
                    >
                      {distance} hexes {isValid && "✓"}
                    </span>
                  </div>
                  <div
                    style={{
                      fontSize: "11px",
                      color: "#5a4a3a",
                    }}
                  >
                    Hull: {targetShip.hull} | Rigging: {targetShip.rigging}
                  </div>
                  {reason && (
                    <div
                      style={{
                        fontSize: "10px",
                        color: "#a74a4a",
                        marginTop: "4px",
                        fontStyle: "italic",
                      }}
                    >
                      {reason}
                    </div>
                  )}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Aim Point Selector */}
      {selectedBroadside && selectedTarget && (
        <div style={{ marginTop: "16px" }}>
          <h4
            style={{
              margin: "0 0 8px 0",
              fontSize: "13px",
              fontWeight: 600,
              color: "#2c1810",
              textTransform: "uppercase",
              letterSpacing: "0.5px",
            }}
          >
            Aim Point
          </h4>
          <div role="radiogroup" aria-label="Select aim point" style={{ display: "flex", gap: "12px" }}>
            <button
              className="aim-button"
              role="radio"
              aria-checked={selectedAim === "hull"}
              onClick={() => setSelectedAim("hull")}
              disabled={riggingOnly}
              aria-describedby={riggingOnly ? "rigging-only-note" : undefined}
              style={{
                flex: 1,
                padding: "12px",
                fontFamily: "'Cinzel', serif",
                fontSize: "14px",
                fontWeight: 600,
                textTransform: "uppercase",
                background: selectedAim === "hull" ? "#a74a4a" : "white",
                color: selectedAim === "hull" ? "white" : "#2c1810",
                border:
                  selectedAim === "hull"
                    ? "2px solid #a74a4a"
                    : "2px solid #8b7355",
                borderRadius: "4px",
                cursor: riggingOnly ? "not-allowed" : "pointer",
                opacity: riggingOnly ? 0.4 : 1,
                transition: "all 0.2s",
              }}
            >
              Hull
            </button>
            <button
              className="aim-button"
              role="radio"
              aria-checked={selectedAim === "rigging"}
              onClick={() => setSelectedAim("rigging")}
              style={{
                flex: 1,
                padding: "12px",
                fontFamily: "'Cinzel', serif",
                fontSize: "14px",
                fontWeight: 600,
                textTransform: "uppercase",
                background: selectedAim === "rigging" ? "#a74a4a" : "white",
                color: selectedAim === "rigging" ? "white" : "#2c1810",
                border:
                  selectedAim === "rigging"
                    ? "2px solid #a74a4a"
                    : "2px solid #8b7355",
                borderRadius: "4px",
                cursor: "pointer",
                transition: "all 0.2s",
              }}
            >
              Rigging
            </button>
          </div>
          {riggingOnly && (
            <p
              id="rigging-only-note"
              style={{ margin: "8px 0 0 0", fontSize: "12px", color: "#5a4a3a", fontStyle: "italic" }}
            >
              Rigging only beyond range {HULL_MAX_RANGE}
            </p>
          )}
        </div>
      )}

      {/* What the broadside will roll on */}
      {preview && (
        <p
          id="combat-preview"
          aria-live="polite"
          style={{ margin: "12px 0 0 0", fontSize: "13px", color: "#2c1810", fontWeight: 600 }}
        >
          {isRakingShot(preview) && <span style={{ ...tagStyle, marginRight: "6px" }}>RAKE</span>}
          <span>{previewText(preview)}</span>
        </p>
      )}

      {/* Error Message */}
      {error && (
        <div
          role="alert"
          style={{
            marginTop: "16px",
            padding: "12px",
            background: "rgba(167, 74, 74, 0.1)",
            border: "2px solid #a74a4a",
            borderRadius: "4px",
            fontSize: "12px",
            color: "#a74a4a",
            fontWeight: 600,
          }}
        >
          {error}
        </div>
      )}

      {/* Fire Button */}
      {selectedBroadside && selectedTarget && (
        <button
          onClick={handleFire}
          disabled={firing || sideDone}
          className="fire-button"
          aria-label={`Fire ${selectedBroadside === "L" ? "port" : "starboard"} broadside at ${game.ships[selectedTarget]?.name}, aiming at ${selectedAim}`}
          style={{
            width: "100%",
            padding: "18px",
            marginTop: "20px",
            fontFamily: "'IM Fell English', serif",
            fontSize: "18px",
            fontWeight: 700,
            textTransform: "uppercase",
            letterSpacing: "2px",
            background: firing ? "#8b7355" : "#a74a4a",
            color: "white",
            border: "3px solid #2c1810",
            borderRadius: "6px",
            cursor: firing ? "not-allowed" : "pointer",
            transition: "all 0.2s",
            position: "relative",
            overflow: "hidden",
            opacity: firing ? 0.5 : 1,
          }}
          onMouseEnter={(e) => {
            if (!firing) {
              e.currentTarget.style.transform = "scale(1.05)";
              e.currentTarget.style.boxShadow =
                "0 6px 20px rgba(167, 74, 74, 0.4)";
            }
          }}
          onMouseLeave={(e) => {
            e.currentTarget.style.transform = "scale(1)";
            e.currentTarget.style.boxShadow = "none";
          }}
          onMouseDown={(e) => {
            if (!firing) {
              e.currentTarget.style.transform = "scale(0.98)";
            }
          }}
          onMouseUp={(e) => {
            if (!firing) {
              e.currentTarget.style.transform = "scale(1.05)";
            }
          }}
        >
          {firing ? "Firing..." : "🔥 Fire Broadside"}
        </button>
      )}

      {/* Add ripple effect animation for Fire Broadside button */}
      <style>{`
        .fire-broadside-button::before {
          content: '';
          position: absolute;
          top: 50%;
          left: 50%;
          width: 0;
          height: 0;
          border-radius: 50%;
          background: rgba(255, 255, 255, 0.3);
          transform: translate(-50%, -50%);
          transition: width 0.6s, height 0.6s;
        }

        .fire-broadside-button:hover:not(:disabled)::before {
          width: 300px;
          height: 300px;
        }
      `}</style>
    </section>
  );
}

// Ship action panel component - collapsible side panel for ship interactions
// Slides in from right when ship is selected, displays ship status and phase-specific controls

import { useEffect, useRef } from "react";
import type { CrewQuality, Ship, Game } from "../types/game";
import { fouledPartnerNames } from "../types/fouling";
import { DamageTrack } from "./DamageTrack";
import { getShipColor } from "../utils/sideColor";
import { sideLabel, sideNationality } from "../utils/nations";
import { Flag } from "./Flag";

// "crack" -> "Crack"
function crewQualityLabel(quality: CrewQuality): string {
  return quality.charAt(0).toUpperCase() + quality.slice(1);
}

// Width of the panel at desktop sizes. GamePage keeps the event log clear of it.
export const SHIP_ACTION_PANEL_WIDTH = "360px";

interface ShipActionPanelProps {
  id?: string;
  isOpen: boolean;
  selectedShip: Ship | null;
  game: Game;
  onClose: () => void;
  children?: React.ReactNode;
  isReady?: boolean;
  // Clicks inside this element do not count as clicks outside the panel
  ignoreClicksWithin?: React.RefObject<HTMLElement | null>;
}

export function ShipActionPanel({ id = "ship-action-panel", isOpen, selectedShip, game, onClose, children, isReady = false, ignoreClicksWithin }: ShipActionPanelProps) {
  const panelRef = useRef<HTMLDivElement>(null);

  // Handle ESC key press
  useEffect(() => {
    const handleEscape = (e: KeyboardEvent) => {
      if (e.key === "Escape" && isOpen) {
        onClose();
      }
    };

    document.addEventListener("keydown", handleEscape);
    return () => document.removeEventListener("keydown", handleEscape);
  }, [isOpen, onClose]);

  // Handle click outside panel
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        isOpen &&
        panelRef.current &&
        !panelRef.current.contains(target) &&
        !ignoreClicksWithin?.current?.contains(target)
      ) {
        onClose();
      }
    };

    // Add a slight delay to prevent immediate closing when opening the panel
    const timeoutId = setTimeout(() => {
      document.addEventListener("mousedown", handleClickOutside);
    }, 100);

    return () => {
      clearTimeout(timeoutId);
      document.removeEventListener("mousedown", handleClickOutside);
    };
  }, [isOpen, onClose, ignoreClicksWithin]);

  // Focus management
  useEffect(() => {
    if (isOpen && panelRef.current) {
      // Focus the panel when opened
      panelRef.current.focus();
    }
  }, [isOpen]);

  if (!selectedShip) {
    return null;
  }

  const partnerNames = fouledPartnerNames(selectedShip, game.ships);
  const nationality = sideNationality(game, selectedShip.side);

  return (
    <aside
      id={id}
      ref={panelRef}
      role="complementary"
      aria-label="Ship actions panel"
      aria-hidden={!isOpen}
      tabIndex={-1}
      className={`ship-action-panel ${isOpen ? 'open' : ''}`}
      style={{
        position: "fixed",
        right: 0,
        top: "80px",
        width: SHIP_ACTION_PANEL_WIDTH,
        height: "calc(100vh - 80px)",
        background: "#f2ebdc",
        borderLeft: "3px solid #8b7355",
        boxShadow: "-4px 0 16px rgba(0, 0, 0, 0.3)",
        overflowY: "auto",
        padding: "18px",
        transform: isOpen ? "translateX(0)" : "translateX(100%)",
        transition: "transform 0.3s cubic-bezier(0.4, 0, 0.2, 1)",
        zIndex: 999,
        outline: "none",
        // Paper texture overlay
        backgroundImage: `url("data:image/svg+xml,%3Csvg width='200' height='200' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='noise'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='4' /%3E%3CfeColorMatrix type='saturate' values='0'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23noise)' opacity='0.03'/%3E%3C/svg%3E")`,
      }}
    >
      {/* Panel Header */}
      <header
        className="panel-header"
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: "16px",
          paddingBottom: "12px",
          borderBottom: "2px solid #8b7355",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
          {nationality && <Flag nationality={nationality} height={18} />}
          <h2
            style={{
              margin: 0,
              fontFamily: "'IM Fell English', serif",
              fontSize: "22px",
              fontWeight: 700,
              color: "#2c1810",
            }}
          >
            {selectedShip.name}
          </h2>
          <span
            className="side-badge"
            style={{
              display: "inline-block",
              padding: "4px 12px",
              borderRadius: "4px",
              fontSize: "12px",
              fontWeight: 600,
              backgroundColor: getShipColor(selectedShip.side, false),
              color: "white",
            }}
          >
            {sideLabel(game, selectedShip.side)}
          </span>
          {isReady && game.phase === 'planning' && (
            <span
              style={{
                display: "inline-block",
                padding: "4px 12px",
                borderRadius: "4px",
                fontSize: "12px",
                fontWeight: 600,
                backgroundColor: "#4a8f4a",
                color: "white",
                border: "2px solid #2c1810",
              }}
              title="Ship orders submitted and marked ready"
            >
              ✓ Ready
            </span>
          )}
        </div>
        <button
          onClick={onClose}
          aria-label="Close panel"
          aria-keyshortcuts="Escape"
          style={{
            background: "none",
            border: "none",
            fontSize: "28px",
            color: "#2c1810",
            cursor: "pointer",
            padding: 0,
            width: "32px",
            height: "32px",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            transition: "color 0.2s",
          }}
          onMouseEnter={(e) => (e.currentTarget.style.color = "#1c1000")}
          onMouseLeave={(e) => (e.currentTarget.style.color = "#2c1810")}
        >
          ×
        </button>
      </header>

      {/* Status badges */}
      {(selectedShip.struck || selectedShip.fouled) && (
        <div style={{ display: "flex", gap: "8px", marginBottom: "12px" }}>
          {selectedShip.struck && (
            <span
              style={{
                padding: "4px 8px",
                backgroundColor: "#6a6a6a",
                borderRadius: "4px",
                fontSize: "11px",
                fontWeight: "bold",
                color: "#fff",
              }}
            >
              STRUCK
            </span>
          )}
          {selectedShip.fouled && (
            <span
              style={{
                padding: "4px 8px",
                backgroundColor: "#b86f3f",
                borderRadius: "4px",
                fontSize: "11px",
                fontWeight: "bold",
                color: "#fff",
              }}
            >
              FOULED
            </span>
          )}
        </div>
      )}

      {/* Ship Status Section */}
      <section aria-labelledby="status-heading" style={{ marginBottom: "18px" }}>
        <h3
          id="status-heading"
          className="ship-status-heading"
          style={{
            margin: "0 0 12px 0",
            fontSize: "14px",
            fontWeight: 600,
            color: "#5a4a3a",
            textTransform: "uppercase",
            letterSpacing: "0.5px",
            fontFamily: "'Cinzel', serif",
          }}
        >
          Ship Status
        </h3>

        {partnerNames.length > 0 && (
          <p style={{ margin: "0 0 12px 0", fontSize: "13px", fontWeight: 600, color: "#2c1810" }}>
            Fouled with {partnerNames.join(", ")}
          </p>
        )}

        {/* Damage Tracks */}
        <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
          <DamageTrack label="Hull" current={selectedShip.hull} max={selectedShip.hull_max} />
          <DamageTrack label="Rigging" current={selectedShip.rigging} max={selectedShip.rigging_max} />
          <DamageTrack label="Crew" current={selectedShip.crew} max={selectedShip.crew_max} />
          <DamageTrack label="Marines" current={selectedShip.marines} max={selectedShip.marines_max} />
        </div>

        <p style={{ margin: "12px 0 0 0", fontSize: "13px", fontWeight: 600, color: "#2c1810" }}>
          Crew quality: {crewQualityLabel(selectedShip.crew_quality)}
        </p>

        {/* Load Status */}
        <div className="armament-section" style={{ marginTop: "12px" }}>
          <h4
            style={{
              margin: "0 0 8px 0",
              fontSize: "12px",
              fontWeight: 600,
              color: "#5a4a3a",
              textTransform: "uppercase",
              letterSpacing: "0.5px",
            }}
          >
            Armament
          </h4>
          <div style={{ display: "flex", gap: "12px" }}>
            {/* Port (L) */}
            <div
              className="armament-box"
              style={{
                flex: 1,
                padding: "8px",
                backgroundColor: "rgba(255, 255, 255, 0.4)",
                border: "1px solid #8b7355",
                borderRadius: "4px",
              }}
            >
              <div style={{ fontSize: "11px", fontWeight: 600, color: "#2c1810", marginBottom: "4px" }}>
                Port (L)
              </div>
              <div style={{ fontSize: "10px", color: "#5a4a3a" }}>
                {selectedShip.guns_L} guns
              </div>
              <div
                style={{
                  fontSize: "10px",
                  fontWeight: "bold",
                  color: selectedShip.load_L === "R" ? "#4a8f4a" : "#6a6a6a",
                  marginTop: "4px",
                }}
              >
                {selectedShip.load_L === "R" ? "Loaded" : "Empty"}
              </div>
            </div>

            {/* Starboard (R) */}
            <div
              className="armament-box"
              style={{
                flex: 1,
                padding: "8px",
                backgroundColor: "rgba(255, 255, 255, 0.4)",
                border: "1px solid #8b7355",
                borderRadius: "4px",
              }}
            >
              <div style={{ fontSize: "11px", fontWeight: 600, color: "#2c1810", marginBottom: "4px" }}>
                Starboard (R)
              </div>
              <div style={{ fontSize: "10px", color: "#5a4a3a" }}>
                {selectedShip.guns_R} guns
              </div>
              <div
                style={{
                  fontSize: "10px",
                  fontWeight: "bold",
                  color: selectedShip.load_R === "R" ? "#4a8f4a" : "#6a6a6a",
                  marginTop: "4px",
                }}
              >
                {selectedShip.load_R === "R" ? "Loaded" : "Empty"}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Phase-specific content */}
      {children}

    </aside>
  );
}

// Main game page with board, ship inspector, orders panel, etc.

import { useNavigate, useParams } from "react-router-dom";
import { useState, useEffect, useLayoutEffect, useCallback, useRef } from "react";
import { HexGrid } from "../components/HexGrid";
import { TopHUD } from "../components/TopHUD";
import { ShipActionPanel, SHIP_ACTION_PANEL_WIDTH } from "../components/ShipActionPanel";
import { PlanningControls } from "../components/PlanningControls";
import { CombatControls } from "../components/CombatControls";
import { UnfoulingPanel } from "../components/UnfoulingPanel";
import { EventLog } from "../components/EventLog";
import { ScreenReaderLiveRegion } from "../components/ScreenReaderLiveRegion";
import { SkipLinks } from "../components/SkipLinks";
import { api } from "../api/client";
import { inBattle } from "../types/game";
import type { Game, Ship, Side, Broadside, BroadsideArcResponse } from "../types/game";
import { checkMapEdge, onMap } from "../utils/mapEdge";
import { simulateMovementPath, getPathHexes } from "../types/movementPreview";
import { fouledPartnerNames } from "../types/fouling";
import { computeMapScale, hexToPixel, mapLayout, mapPixelSize } from "../types/hex";
import { useKeyboardShortcuts } from "../hooks/useKeyboardShortcuts";
import { useScreenReader } from "../hooks/useScreenReader";
import { useGamePolling } from "../hooks/useGamePolling";
import { sideLabel, sideNationality, sideSubject } from "../utils/nations";
import { Flag } from "../components/Flag";

// Why the game ended: the newest game_end event's summary, or else one line per struck ship
function gameEndReasons(game: Game): string[] {
  const endEvent = [...game.event_log].reverse().find((e) => e.event_type === "game_end");
  if (endEvent) {
    return [endEvent.summary];
  }
  return Object.values(game.ships)
    .filter((ship) => ship.struck)
    .map((ship) => `${ship.name} struck`);
}

// 'The British win', or 'P1 wins' for a side with no nation
function winnerText(game: Game, winner: Side): string {
  return sideSubject(game, winner, "win", "wins");
}

const MAP_HEX_SIZE = 38;
const MAP_LAYOUT = mapLayout(MAP_HEX_SIZE);

// How the map is drawn in a container of the given size; pixelSize is set only when the map scrolls,
// and scrollsX and scrollsY say which axes scroll
function mapView(game: Game, containerWidth: number, containerHeight: number) {
  const units = mapPixelSize(game.map_width, game.map_height, MAP_HEX_SIZE);
  const { scale, scrollsX, scrollsY } = computeMapScale(
    units.width, units.height, containerWidth, containerHeight, MAP_HEX_SIZE
  );
  const pixelSize = scrollsX || scrollsY
    ? { width: Math.round(units.width * scale), height: Math.round(units.height * scale) }
    : null;
  return { scale, pixelSize, scrollsX, scrollsY };
}

export function GamePage() {
  const { gameId } = useParams<{ gameId: string }>();
  const navigate = useNavigate();
  const [game, setGame] = useState<Game | null>(null);
  // The game on screen and the game the route names, read by updates that arrive between renders
  const gameRef = useRef<Game | null>(null);
  const gameIdRef = useRef(gameId);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedShipId, setSelectedShipId] = useState<string | null>(null);
  const [isPanelOpen, setIsPanelOpen] = useState(false);
  const [arcData, setArcData] = useState<BroadsideArcResponse | null>(null);
  const [pathPreviewHexes, setPathPreviewHexes] = useState<[number, number][]>([]);
  const [selectedTargetId, setSelectedTargetId] = useState<string | null>(null);
  // Track which ships have submitted orders and marked ready
  const [shipReadyState, setShipReadyState] = useState<Map<string, boolean>>(new Map());

  // Screen reader announcements
  const { announce } = useScreenReader();
  const { announce: announceAlert } = useScreenReader({ liveRegionId: "sr-alert-region" });
  const eventLogRef = useRef<HTMLDivElement>(null);
  const panelCloseTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const mapContainerRef = useRef<HTMLDivElement>(null);
  const [mapArea, setMapArea] = useState({ width: 0, height: 0 });
  // The game whose map has been centred on its ships; centring happens once per game
  const centredGameIdRef = useRef<string | null>(null);
  // Counts arc requests; a response whose number is no longer current is dropped
  const arcRequestRef = useRef(0);
  // Clears the arc and drops any arc response still in flight
  const resetArc = useCallback(() => {
    arcRequestRef.current += 1;
    setArcData(null);
  }, []);

  // Keyboard shortcuts
  useKeyboardShortcuts({
    shortcuts: [
      {
        key: "Escape",
        description: "Close ship action panel",
        action: () => {
          if (isPanelOpen) {
            handlePanelClose();
            announce("Ship action panel closed", "polite");
          }
        },
      },
      {
        key: "?",
        shift: true,
        description: "Show keyboard shortcuts help",
        action: () => {
          announce(
            "Keyboard shortcuts: Escape to close panel, Tab to navigate, Enter or Space to select ships, Arrow keys to navigate between ships, Question mark for help",
            "polite"
          );
        },
      },
      {
        key: "h",
        description: "Focus on TopHUD",
        action: () => {
          const hud = document.querySelector(".top-hud") as HTMLElement;
          if (hud) {
            hud.focus();
            announce("Focused on game controls", "polite");
          }
        },
      },
      {
        key: "m",
        description: "Focus on hex map",
        action: () => {
          const map = document.querySelector(".hex-map-container") as HTMLElement;
          if (map) {
            const firstShip = document.querySelector('[role="button"][aria-pressed]') as HTMLElement;
            if (firstShip) {
              firstShip.focus();
              announce("Focused on hex map", "polite");
            }
          }
        },
      },
    ],
    enabled: !!game && !game.game_ended,
  });

  // Fetch game state on mount
  useEffect(() => {
    gameIdRef.current = gameId;
    // The game on screen belongs to the old route; revisions of another game do not compare
    gameRef.current = null;
    if (!gameId) {
      setError("No game ID provided");
      setLoading(false);
      return;
    }

    // Set when a newer load replaces this one, so its late response is dropped
    let superseded = false;
    const fetchGame = async () => {
      try {
        setLoading(true);
        setError(null);
        const gameData = await api.getGame(gameId);
        if (superseded) return;
        // A poll may already show this game at the same or a newer revision
        const shown = gameRef.current;
        if (shown && gameData.revision <= shown.revision) return;
        gameRef.current = gameData;
        setGame(gameData);
      } catch (err) {
        if (superseded) return;
        setError(err instanceof Error ? err.message : "Failed to load game");
        console.error("Failed to load game:", err);
      } finally {
        if (!superseded) setLoading(false);
      }
    };

    fetchGame();
    return () => {
      superseded = true;
    };
  }, [gameId]);

  // Update ship ready state when game state changes
  useEffect(() => {
    if (!game) return;

    const newReadyState = new Map<string, boolean>();

    // Check P1 ships
    if (game.p1_orders && game.p1_orders.ready) {
      game.p1_orders.orders.forEach(order => {
        newReadyState.set(order.ship_id, true);
      });
    }

    // Check P2 ships
    if (game.p2_orders && game.p2_orders.ready) {
      game.p2_orders.orders.forEach(order => {
        newReadyState.set(order.ship_id, true);
      });
    }

    setShipReadyState(newReadyState);
  }, [game]);

  // Measure the map container, and again whenever it changes size
  const mapMounted = !loading && game !== null;
  useLayoutEffect(() => {
    const container = mapContainerRef.current;
    if (!mapMounted || !container) return;
    const measure = () => {
      const width = container.clientWidth;
      const height = container.clientHeight;
      // Keep the old object when the size is unchanged, so React skips the render
      setMapArea((prev) => (prev.width === width && prev.height === height ? prev : { width, height }));
    };
    measure();
    if (typeof ResizeObserver !== "undefined") {
      const observer = new ResizeObserver(measure);
      observer.observe(container);
      return () => observer.disconnect();
    }
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, [mapMounted]);

  // After the first measurement for a game, scroll a map that does not fit to the middle of its ships
  useLayoutEffect(() => {
    const container = mapContainerRef.current;
    if (!game || !container || mapArea.width <= 0 || mapArea.height <= 0) return;
    if (centredGameIdRef.current === game.id) return;
    centredGameIdRef.current = game.id;

    const { scale, pixelSize } = mapView(game, mapArea.width, mapArea.height);
    if (!pixelSize) return;
    const bows = Object.values(game.ships)
      .filter(inBattle)
      .map((ship) => hexToPixel(ship.bow_hex, MAP_LAYOUT));
    if (bows.length === 0) return;

    const mid = (values: number[]) => ((Math.min(...values) + Math.max(...values)) / 2) * scale;
    const clamp = (value: number, max: number) => Math.min(Math.max(value, 0), Math.max(max, 0));
    container.scrollLeft = clamp(mid(bows.map((b) => b.x)) - mapArea.width / 2, pixelSize.width - mapArea.width);
    container.scrollTop = clamp(mid(bows.map((b) => b.y)) - mapArea.height / 2, pixelSize.height - mapArea.height);
  }, [game, mapArea]);

  const handleHexClick = () => {
    // Hex click handling can be implemented later if needed
  };

  const handleShipClick = (shipId: string) => {
    // A click on another ship first closes the open panel; keep that close from clearing the new selection
    clearTimeout(panelCloseTimeoutRef.current ?? undefined);
    panelCloseTimeoutRef.current = null;
    // Clear arc data when selecting a new ship; the same ship keeps its broadside and arc
    if (shipId !== selectedShipId) resetArc();
    setSelectedShipId(shipId);
    setIsPanelOpen(true);

    // Announce ship selection to screen readers
    if (game) {
      const ship = game.ships[shipId];
      if (ship) {
        announce(
          `Selected ${ship.name}, ${sideLabel(game, ship.side)}. Hull ${ship.hull} of ${ship.hull_max}, Rigging ${ship.rigging} of ${ship.rigging_max}, Crew ${ship.crew} of ${ship.crew_max}, Marines ${ship.marines} of ${ship.marines_max}.`,
          "polite"
        );
      }
    }
  };

  const handlePanelClose = () => {
    setIsPanelOpen(false);
    // Closing can run more than once in a row; keep only one pending timer
    clearTimeout(panelCloseTimeoutRef.current ?? undefined);
    // Clear selection after a short delay to allow for animation
    panelCloseTimeoutRef.current = setTimeout(() => {
      panelCloseTimeoutRef.current = null;
      setSelectedShipId(null);
      resetArc();
    }, 300);
  };

  // Shows a game state from a poll or an action response, unless it is for another game or the
  // screen already shows that revision of this game or a newer one
  const handleGameUpdate = (updatedGame: Game) => {
    if (updatedGame.id !== gameIdRef.current) return;
    const game = gameRef.current;
    if (game && updatedGame.revision <= game.revision) return;
    gameRef.current = updatedGame;

    // Phase, turn and game-end news is urgent and goes to the alert region.
    // Collect it into one message, because each announce call replaces the one before it.
    const urgent: string[] = [];

    // Announce phase changes
    if (game && game.phase !== updatedGame.phase) {
      const phaseNames: Record<string, string> = {
        unfouling: "Unfouling Phase",
        planning: "Planning Phase",
        movement: "Movement Phase",
        combat: "Combat Phase",
        reload: "Reload Phase",
      };
      urgent.push(`Phase changed to ${phaseNames[updatedGame.phase] || updatedGame.phase}.`);
    }

    // Announce turn changes
    if (game && game.turn_number !== updatedGame.turn_number) {
      urgent.push(`Advanced to Turn ${updatedGame.turn_number}.`);
    }

    // Announce game end
    if (updatedGame.game_ended && (!game || !game.game_ended)) {
      // The combat controls unmount, so drop their arc, target and any arc request in flight
      handleClearArc();
      const outcome = updatedGame.winner ? `${winnerText(updatedGame, updatedGame.winner)}!` : "Game ended in a draw!";
      // The reason too, as the banner shows it: a ship that struck, or one that left the battle
      urgent.push([outcome, ...gameEndReasons(updatedGame)].join(" "));
    }

    // A selected ship that leaves the battle drops its selection, panel, arc and target,
    // so no control can act on it
    if (selectedShipId && updatedGame.ships[selectedShipId]?.escaped) {
      handleClearArc();
      setSelectedShipId(null);
      setIsPanelOpen(false);
    }

    if (urgent.length > 0) {
      announceAlert(urgent.join(" "), "assertive");
    }

    // Announce the newest event politely after movement resolves or a broadside fires,
    // an unfouling attempt's own summary rather than the 'unfouled' event after it,
    // and the damage each ship takes when combat ends
    const newEvents = game ? updatedGame.event_log.slice(game.event_log.length) : [];
    const attempt = [...newEvents].reverse().find((e) => e.event_type === "unfouling_attempt");
    const damage = newEvents.filter((e) => e.event_type === "damage_applied");
    if (attempt) {
      announce(attempt.summary, "polite");
    } else if (damage.length > 0) {
      announce(damage.map((e) => e.summary).join(" "), "polite");
    } else if (newEvents.some((e) => e.phase === "movement" || e.event_type === "broadside_fire")) {
      announce(newEvents[newEvents.length - 1].summary, "polite");
    }

    setGame(updatedGame);
  };

  const { connectionLost, refetch } = useGamePolling(
    gameId,
    handleGameUpdate,
    game !== null && !game.game_ended
  );

  // A refused action means the screen is out of date, so fetch the game at once
  const handleActionError = (err: unknown) => {
    if ((err as { status?: unknown } | null)?.status === 400) refetch();
  };

  const handleBroadsideSelected = useCallback(async (shipId: string, broadside: Broadside) => {
    if (!gameId) return;

    const requestId = ++arcRequestRef.current;
    try {
      const arcResponse = await api.getBroadsideArc(gameId, shipId, broadside);
      if (requestId === arcRequestRef.current) setArcData(arcResponse);
    } catch (err) {
      console.error("Failed to fetch arc data:", err);
      if (requestId === arcRequestRef.current) setArcData(null);
    }
  }, [gameId]);

  const handleClearArc = useCallback(() => {
    resetArc();
    setSelectedTargetId(null);
  }, [resetArc]);

  const handleTargetSelected = useCallback((targetId: string | null) => {
    setSelectedTargetId(targetId);
  }, []);

  const handlePreviewPath = (shipId: string | null, movement: string) => {
    if (!shipId || !movement || !game) {
      setPathPreviewHexes([]);
      return;
    }

    const ship = game.ships[shipId];
    if (!ship) {
      setPathPreviewHexes([]);
      return;
    }

    // An order that sails off the map is drawn up to the step that leaves it, and only on the map
    const { kept } = checkMapEdge(movement, ship, game.map_width, game.map_height);
    const path = simulateMovementPath(ship, kept);
    if (path) {
      setPathPreviewHexes(
        getPathHexes(path).filter(([col, row]) => onMap({ col, row }, game.map_width, game.map_height))
      );
    } else {
      setPathPreviewHexes([]);
    }
  };

  if (loading) {
    return (
      <div style={{ padding: '2rem', textAlign: 'center' }}>
        <p>Loading game...</p>
      </div>
    );
  }

  if (error || !game) {
    return (
      <div style={{ padding: '2rem' }}>
        <h1>Error</h1>
        <p style={{ color: 'red' }}>{error || "Failed to load game"}</p>
      </div>
    );
  }

  // Convert ships record to array
  const ships: Ship[] = Object.values(game.ships);
  const selectedShip = selectedShipId ? game.ships[selectedShipId] : null;
  const { pixelSize: mapPixels, scrollsX: mapScrollsX, scrollsY: mapScrollsY } =
    mapView(game, mapArea.width, mapArea.height);
  const fouledPartners = Object.fromEntries(
    ships.map((ship) => [ship.id, fouledPartnerNames(ship, game.ships)])
  );
  // The unfouling panel takes the ship action panel's place for the whole phase
  const showUnfouling = game.phase === 'unfouling' && !game.game_ended;
  const rightPanelOpen = showUnfouling || (isPanelOpen && selectedShip !== null);
  const winnerNationality = game.winner ? sideNationality(game, game.winner) : undefined;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100vh', overflow: 'hidden' }}>
      {/* Screen reader live regions and skip links */}
      <ScreenReaderLiveRegion />
      <SkipLinks />

      {/* Top HUD with wind rose, turn/phase indicator, and phase action button */}
      <TopHUD
        game={game}
        onGameUpdate={handleGameUpdate}
        onActionError={handleActionError}
        shipReadyState={shipReadyState}
        selectedShip={selectedShip}
      />

      {connectionLost && (
        <div
          role="status"
          style={{
            padding: '4px 12px',
            backgroundColor: '#f2ebdc',
            borderBottom: '1px solid #8b7355',
            color: '#8a4f26',
            fontSize: '12px',
            textAlign: 'center',
          }}
        >
          Connection lost, retrying
        </div>
      )}

      {/* Victory Banner */}
      {game.game_ended && (
        <div style={{
          padding: '1.5rem',
          backgroundColor: game.winner === 'P1' ? '#2d5016' : game.winner === 'P2' ? '#501616' : '#3d3d16',
          borderBottom: '3px solid',
          borderColor: game.winner === 'P1' ? '#4a8029' : game.winner === 'P2' ? '#802929' : '#808029',
          textAlign: 'center',
          zIndex: 1001
        }}>
          {winnerNationality && <Flag nationality={winnerNationality} height={24} />}
          <h2 style={{
            display: winnerNationality ? 'inline-block' : 'block',
            verticalAlign: 'middle',
            margin: winnerNationality ? '0 0 0 12px' : 0,
            marginBottom: '0.5rem',
            color: '#fff',
            fontSize: '24px',
            fontWeight: 'bold'
          }}>
            {game.winner ? `${winnerText(game, game.winner).toUpperCase()}!` : 'DRAW!'}
          </h2>
          <p style={{ margin: 0, color: '#ddd', fontSize: '14px' }}>
            Game Over
          </p>
          {gameEndReasons(game).map((reason) => (
            <p key={reason} style={{ margin: '0.25rem 0 0', color: '#ddd', fontSize: '14px' }}>
              {reason}
            </p>
          ))}
          <button
            type="button"
            onClick={() => navigate('/')}
            style={{
              marginTop: '0.75rem',
              padding: '8px 20px',
              fontSize: '14px',
              fontWeight: 600,
              color: '#2c1810',
              backgroundColor: '#f2ebdc',
              border: '2px solid #2c1810',
              borderRadius: '6px',
              cursor: 'pointer',
            }}
          >
            New game
          </button>
        </div>
      )}

      {/* Full-screen hex map ocean container */}
      <main
        id="main-content"
        role="main"
        aria-label="Game battlefield"
        style={{
          flex: 1,
          position: 'relative',
          overflow: 'hidden',
          background: 'radial-gradient(ellipse at center, #1a4d5c 0%, #0d2d3a 100%)'
        }}
      >
        {/* Wave texture overlay */}
        <div style={{
          position: 'absolute',
          inset: 0,
          backgroundImage: `url("data:image/svg+xml,%3Csvg width='100' height='100' xmlns='http://www.w3.org/2000/svg'%3E%3Cpath d='M0 50 Q 25 40, 50 50 T 100 50' stroke='%23ffffff' stroke-width='0.5' fill='none' opacity='0.1'/%3E%3Cpath d='M0 60 Q 25 50, 50 60 T 100 60' stroke='%23ffffff' stroke-width='0.5' fill='none' opacity='0.1'/%3E%3C/svg%3E")`,
          opacity: 0.1,
          pointerEvents: 'none',
          zIndex: 1
        }} />

        {/* Hex grid - fills remaining space */}
        <div ref={mapContainerRef} className="hex-map-container" style={{
          position: 'absolute',
          inset: 0,
          display: 'flex',
          // A map is centred on each axis that does not scroll; on an axis that scrolls it starts
          // at the top or the left, so all of it can be scrolled to
          alignItems: mapScrollsY ? 'flex-start' : 'center',
          justifyContent: mapScrollsX ? 'flex-start' : 'center',
          overflow: 'auto',
          padding: 0,
          zIndex: 2,
          boxSizing: 'border-box'
        }}>
          <HexGrid
            width={game.map_width}
            height={game.map_height}
            hexSize={MAP_HEX_SIZE}
            pixelSize={mapPixels}
            ships={ships.filter((ship) => !ship.escaped)}
            selectedShipId={selectedShipId}
            onHexClick={handleHexClick}
            onShipClick={handleShipClick}
            arcHexes={arcData?.arc_hexes}
            arcShip={arcData ? selectedShip : null}
            shipsInArc={arcData?.ships_in_arc}
            validTargets={arcData?.valid_targets}
            rakeTargets={arcData?.raking_targets}
            selectedTargetId={selectedTargetId}
            pathPreviewHexes={pathPreviewHexes}
            readyShips={new Set(Array.from(shipReadyState.keys()).filter(id => shipReadyState.get(id)))}
            showReadiness={game.phase === 'planning'}
            fouledPartners={fouledPartners}
            sideLabels={{ P1: sideLabel(game, "P1"), P2: sideLabel(game, "P2") }}
          />
        </div>
      </main>

      {/* Event log docked below the map, clear of the ship action panel when it is open */}
      <div
        ref={eventLogRef}
        style={{
          position: "relative",
          marginRight: rightPanelOpen ? SHIP_ACTION_PANEL_WIDTH : 0,
          transition: "margin-right 0.3s cubic-bezier(0.4, 0, 0.2, 1)",
          zIndex: 3,
        }}
      >
        <EventLog events={game.event_log} currentTurn={game.turn_number} />
      </div>

      {showUnfouling && (
        <UnfoulingPanel
          // Each turn gets a fresh panel, which drops the error text of the last one
          key={game.turn_number}
          game={game}
          onGameUpdate={handleGameUpdate}
          onActionError={handleActionError}
        />
      )}

      {/* Ship Action Panel - slides in from right */}
      <ShipActionPanel
        id="ship-actions"
        isOpen={isPanelOpen}
        selectedShip={showUnfouling ? null : selectedShip}
        game={game}
        onClose={handlePanelClose}
        ignoreClicksWithin={eventLogRef}
        isReady={selectedShip ? shipReadyState.get(selectedShip.id) || false : false}
      >
        {/* Phase-specific controls */}
        {game.phase === 'planning' && selectedShip && !game.game_ended && (
          <PlanningControls
            // Each ship and turn gets fresh controls, which drops the draft and error text of the last
            key={`${selectedShip.id}:${game.turn_number}`}
            ship={selectedShip}
            game={game}
            onGameUpdate={handleGameUpdate}
            onActionError={handleActionError}
            onPreviewPath={handlePreviewPath}
          />
        )}

        {game.phase === 'combat' && selectedShip && !game.game_ended && (
          <CombatControls
            // A side that finishes firing, or a new turn, gets fresh controls, which drops the
            // selections, the arc and the error text
            key={`${selectedShip.id}:${game.turn_number}:${game.combat_done[selectedShip.side]}`}
            ship={selectedShip}
            game={game}
            onGameUpdate={handleGameUpdate}
            onActionError={handleActionError}
            onBroadsideSelected={handleBroadsideSelected}
            onClearArc={handleClearArc}
            onTargetSelected={handleTargetSelected}
            arcData={arcData}
          />
        )}
      </ShipActionPanel>
    </div>
  );
}

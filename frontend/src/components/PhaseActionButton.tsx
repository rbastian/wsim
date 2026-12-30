// Phase action button with phase transition logic

import { useState, type MouseEvent } from "react";
import { api } from "../api/client";
import type { Game, Side } from "../types/game";
import { sideLabel, sideNationality } from "../utils/nations";
import { Flag } from "./Flag";

interface PhaseActionButtonProps {
  game: Game;
  onGameUpdate: (game: Game) => void;
  // Told of each failed action, so the page can refetch a game that changed under it
  onActionError?: (err: unknown) => void;
}

export function PhaseActionButton({ game, onGameUpdate, onActionError }: PhaseActionButtonProps) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // No phase to advance once the game has ended
  if (game.game_ended) {
    return null;
  }

  const handleResolveMovement = async () => {
    try {
      setLoading(true);
      setError(null);
      const response = await api.resolveMovement(game.id, game.turn_number);
      onGameUpdate(response.state);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resolve movement");
      onActionError?.(err);
      console.error("Failed to resolve movement:", err);
    } finally {
      setLoading(false);
    }
  };

  // Combat ends when both sides are done firing
  const handleFinishCombat = async (side: Side) => {
    try {
      setLoading(true);
      setError(null);
      const response = await api.finishCombat(game.id, game.turn_number, side);
      onGameUpdate(response.state);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to finish firing");
      onActionError?.(err);
      console.error("Failed to finish firing:", err);
    } finally {
      setLoading(false);
    }
  };

  const handleAdvanceTurn = async () => {
    try {
      setLoading(true);
      setError(null);
      const response = await api.advanceTurn(game.id, game.turn_number);
      onGameUpdate(response.state);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to advance turn");
      onActionError?.(err);
      console.error("Failed to advance turn:", err);
    } finally {
      setLoading(false);
    }
  };

  const canResolveMovement = () => {
    return (
      game.phase === "planning" &&
      game.p1_orders !== null &&
      game.p2_orders !== null &&
      game.p1_orders.ready &&
      game.p2_orders.ready
    );
  };

  const canAdvanceTurn = () => {
    return game.phase === "reload";
  };

  const getButtonText = () => {
    if (loading) {
      switch (game.phase) {
        case "planning":
          return "Resolving...";
        case "reload":
          return "Advancing...";
        default:
          return "Processing...";
      }
    }

    switch (game.phase) {
      case "unfouling":
        return "Unfouling";
      case "planning":
        return "Resolve Movement ➜";
      case "reload":
        return `Advance to Turn ${game.turn_number + 1} ➜`;
      case "movement":
        return "Movement Complete";
      default:
        return "Continue";
    }
  };

  const handleClick = () => {
    switch (game.phase) {
      case "planning":
        handleResolveMovement();
        break;
      case "reload":
        handleAdvanceTurn();
        break;
      default:
        break;
    }
  };

  const isEnabled = () => {
    switch (game.phase) {
      case "planning":
        return canResolveMovement() && !loading;
      case "reload":
        return canAdvanceTurn() && !loading;
      default:
        return false;
    }
  };

  const bothPlayersReady = () => {
    return (
      game.phase === "planning" &&
      game.p1_orders?.ready &&
      game.p2_orders?.ready
    );
  };

  // Look and hover effect shared by the phase button and the Done firing buttons
  const buttonProps = (enabled: boolean) => ({
    disabled: !enabled,
    "aria-disabled": !enabled,
    style: {
      padding: '14px 32px',
      fontFamily: "'Cinzel', serif",
      fontSize: '16px',
      fontWeight: 700,
      textTransform: 'uppercase',
      letterSpacing: '1px',
      background: enabled ? '#2c1810' : '#d4c5a9',
      color: enabled ? '#f2ebdc' : '#8b7d6b',
      border: `2px solid ${enabled ? '#2c1810' : '#8b7355'}`,
      borderRadius: '6px',
      cursor: enabled ? 'pointer' : 'not-allowed',
      transition: 'all 0.3s',
      position: 'relative',
      overflow: 'hidden',
      opacity: enabled ? 1 : 0.6,
    } as const,
    onMouseEnter: (e: MouseEvent<HTMLButtonElement>) => {
      if (enabled) {
        e.currentTarget.style.background = '#5a4a3a';
        e.currentTarget.style.borderColor = '#5a4a3a';
        e.currentTarget.style.transform = 'translateY(-2px)';
        e.currentTarget.style.boxShadow = '0 6px 16px rgba(0, 0, 0, 0.3)';
      }
    },
    onMouseLeave: (e: MouseEvent<HTMLButtonElement>) => {
      if (enabled) {
        e.currentTarget.style.background = '#2c1810';
        e.currentTarget.style.borderColor = '#2c1810';
        e.currentTarget.style.transform = 'translateY(0)';
        e.currentTarget.style.boxShadow = 'none';
      }
    },
  });

  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: '8px' }}>
      {game.phase === "combat" ? (
        <div style={{ display: 'flex', gap: '8px' }}>
          {(["P1", "P2"] as const).map((side) => {
            const done = game.combat_done[side];
            const label = sideLabel(game, side);
            const nationality = sideNationality(game, side);
            const text = done ? `${label} done` : `${label}: Done firing`;
            return (
              <button
                key={side}
                type="button"
                className="phase-action-button"
                onClick={() => handleFinishCombat(side)}
                aria-label={text}
                {...buttonProps(!done && !loading)}
              >
                {nationality ? (
                  // Below 1024 px the flag stands in for the nation's name, to keep the top bar's height
                  <>
                    <span className="side-text-wide">{text}</span>
                    <span className="side-text-compact">
                      <Flag nationality={nationality} height={14} />
                      {done ? "Done" : "Done firing"}
                    </span>
                  </>
                ) : (
                  text
                )}
              </button>
            );
          })}
        </div>
      ) : (
        <button
          className={`phase-action-button ${bothPlayersReady() ? 'ready-to-advance' : ''}`}
          onClick={handleClick}
          // Unfouling is finished in the unfouling panel, not with this button
          aria-label={game.phase === "unfouling" ? "Finish unfouling in the panel" : getButtonText()}
          {...buttonProps(isEnabled())}
        >
          {getButtonText()}
        </button>
      )}

      {/* Error display */}
      {error && (
        <div
          role="alert"
          aria-live="assertive"
          style={{
            padding: '8px 12px',
            backgroundColor: 'rgba(167, 74, 74, 0.1)',
            border: '1px solid #a74a4a',
            borderRadius: '4px',
            color: '#a74a4a',
            fontSize: '12px',
            maxWidth: '300px',
            textAlign: 'right',
          }}
        >
          {error}
        </div>
      )}

      {/* Add pulse/glow animation for ready-to-advance state */}
      <style>{`
        @keyframes pulse-glow {
          0%, 100% {
            box-shadow: 0 0 20px rgba(74, 123, 167, 0.6), 0 0 40px rgba(74, 123, 167, 0.4);
          }
          50% {
            box-shadow: 0 0 30px rgba(74, 123, 167, 0.8), 0 0 60px rgba(74, 123, 167, 0.6);
          }
        }

        .ready-to-advance {
          animation: pulse-glow 2s ease-in-out infinite;
        }
      `}</style>
    </div>
  );
}

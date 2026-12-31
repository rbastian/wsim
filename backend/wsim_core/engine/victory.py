"""Victory condition checking and game end detection."""

from wsim_core.engine.nations import side_subject
from wsim_core.models.common import GamePhase
from wsim_core.models.events import EventLogEntry
from wsim_core.models.game import Game


class VictoryResult:
    """Result of victory condition check."""

    def __init__(
        self,
        game_ended: bool,
        winner: str | None = None,
        reason: str | None = None,
        details: dict[str, int] | dict[str, str] | None = None,
    ):
        """Initialize victory result.

        Args:
            game_ended: Whether the game has ended
            winner: Winner side (P1, P2, or None for draw)
            reason: Human-readable reason for game end
            details: Optional additional details (e.g., scores)
        """
        self.game_ended = game_ended
        self.winner = winner
        self.reason = reason
        self.details = details or {}


def check_first_struck(game: Game) -> VictoryResult:
    """Check if any ship has struck.

    Victory condition: First ship to strike loses. Fire within a combat phase is
    simultaneous, so if ships of both sides struck, the game is a draw.

    Args:
        game: Current game state

    Returns:
        VictoryResult indicating if game ended and who won
    """
    struck_ships = [ship for ship in game.ships.values() if ship.struck]

    if not struck_ships:
        return VictoryResult(game_ended=False)

    if len({ship.side for ship in struck_ships}) > 1:
        return VictoryResult(game_ended=True, winner=None, reason="Both sides struck: a draw")

    # Find which side struck first
    struck_ship = struck_ships[0]
    winner = "P2" if struck_ship.side == "P1" else "P1"
    victor = side_subject(winner, game.nationalities, "are", "is")

    return VictoryResult(
        game_ended=True,
        winner=winner,
        reason=f"{struck_ship.name} strikes her colours. {victor} victorious.",
        details={"struck_ship_id": struck_ship.id, "struck_ship_name": struck_ship.name},
    )


def check_score_after_turns(game: Game) -> VictoryResult:
    """Check if turn limit reached and calculate scores.

    Victory condition: Compare remaining hull at turn limit.
    Winner is side with most total hull remaining; escaped ships do not count.

    Args:
        game: Current game state

    Returns:
        VictoryResult indicating if game ended and who won
    """
    # Only check if turn limit is set and reached
    if game.turn_limit is None or game.turn_number < game.turn_limit:
        return VictoryResult(game_ended=False)

    # Calculate total remaining hull for each side
    p1_ships = game.get_ships_by_side("P1")
    p2_ships = game.get_ships_by_side("P2")

    # Ships that escaped are out of the battle and score nothing
    p1_hull = sum(ship.hull for ship in p1_ships if not ship.escaped)
    p2_hull = sum(ship.hull for ship in p2_ships if not ship.escaped)

    # Determine winner
    if p1_hull != p2_hull:
        winner = "P1" if p1_hull > p2_hull else "P2"
        victor = side_subject(winner, game.nationalities, "win", "wins")
        high, low = max(p1_hull, p2_hull), min(p1_hull, p2_hull)
        reason = f"{victor} on hull points: {high} vs {low}"
    else:
        winner = None
        reason = f"Draw: both sides have {p1_hull} hull points"

    return VictoryResult(
        game_ended=True,
        winner=winner,
        reason=reason,
        details={"p1_hull": p1_hull, "p2_hull": p2_hull, "turn_limit": game.turn_limit},
    )


def _lost_two_ships(side: str, game: Game) -> str:
    """'The French have lost two ships', or 'P2 has lost two ships' with no nation."""
    return f"{side_subject(side, game.nationalities, 'have', 'has')} lost two ships"


def check_first_side_struck_two_ships(game: Game) -> VictoryResult:
    """Check if one side has two ships struck.

    Victory condition: First side to lose two ships loses. If both sides reach two
    in the same combat phase, the game is a draw. Only struck ships are lost;
    escaped ships are not.

    Args:
        game: Current game state

    Returns:
        VictoryResult indicating if game ended and who won
    """
    # Count struck ships per side
    p1_ships = game.get_ships_by_side("P1")
    p2_ships = game.get_ships_by_side("P2")

    p1_struck_count = sum(1 for ship in p1_ships if ship.struck)
    p2_struck_count = sum(1 for ship in p2_ships if ship.struck)

    # Check if either side has lost two ships
    if p1_struck_count >= 2 and p2_struck_count >= 2:
        return VictoryResult(
            game_ended=True,
            winner=None,
            reason="Both sides lost two ships: draw",
            details={"p1_struck": p1_struck_count, "p2_struck": p2_struck_count},
        )
    if p1_struck_count >= 2:
        struck_ships = [ship.name for ship in p1_ships if ship.struck]
        return VictoryResult(
            game_ended=True,
            winner="P2",
            reason=f"{_lost_two_ships('P1', game)}: {', '.join(struck_ships[:2])}",
            details={"p1_struck": p1_struck_count, "p2_struck": p2_struck_count},
        )
    elif p2_struck_count >= 2:
        struck_ships = [ship.name for ship in p2_ships if ship.struck]
        return VictoryResult(
            game_ended=True,
            winner="P1",
            reason=f"{_lost_two_ships('P2', game)}: {', '.join(struck_ships[:2])}",
            details={"p1_struck": p1_struck_count, "p2_struck": p2_struck_count},
        )

    return VictoryResult(game_ended=False)


def _no_ships_remain(game: Game) -> VictoryResult:
    """A draw when neither side has a ship left in the battle, however they left."""
    if not any(ship.in_battle for ship in game.ships.values()):
        return VictoryResult(
            game_ended=True, winner=None, reason="No ships remain in the battle: a draw"
        )
    return VictoryResult(game_ended=False)


def _side_left_battle(game: Game) -> VictoryResult:
    """The other side wins when a side has no ship left in the battle and one escaped."""
    for side, other in (("P1", "P2"), ("P2", "P1")):
        side_ships = game.get_ships_by_side(side)
        escaped = [ship.name for ship in side_ships if ship.escaped]
        if escaped and not any(ship.in_battle for ship in side_ships):
            verb = "has" if len(escaped) == 1 else "have"
            holder = side_subject(other, game.nationalities, "hold", "holds")
            return VictoryResult(
                game_ended=True,
                winner=other,
                reason=f"{' and '.join(escaped)} {verb} left the battle. {holder} the field.",
            )
    return VictoryResult(game_ended=False)


def check_left_battle(game: Game) -> VictoryResult:
    """Check the outcomes of ships leaving the battle, as after movement.

    Only an escape ends the game here: if a ship escaped and neither side has a
    ship left in the battle, it is a draw. If one side has no ship left in the
    battle and one of its ships escaped, the other side holds the field and wins.
    """
    if any(ship.escaped for ship in game.ships.values()):
        result = _no_ships_remain(game)
        if result.game_ended:
            return result
    return _side_left_battle(game)


def check_victory_condition(game: Game) -> VictoryResult:
    """Check if victory condition is met.

    Dispatches to appropriate victory condition checker based on game configuration.
    Escapes are checked around it: if neither side has a ship left in the battle
    the game is a draw before the condition is checked, and a side whose ships
    have all left the battle loses only when the condition does not end the game.

    Args:
        game: Current game state

    Returns:
        VictoryResult indicating if game ended and who won

    Raises:
        ValueError: If victory condition type is unknown
    """
    victory_type = game.victory_condition

    if victory_type == "first_struck":
        check = check_first_struck
    elif victory_type == "score_after_turns":
        check = check_score_after_turns
    elif victory_type == "first_side_struck_two_ships":
        check = check_first_side_struck_two_ships
    else:
        raise ValueError(f"Unknown victory condition type: {victory_type}")

    for result in (_no_ships_remain(game), check(game)):
        if result.game_ended:
            return result
    return _side_left_battle(game)


def create_victory_event(
    result: VictoryResult, turn_number: int, phase: GamePhase
) -> EventLogEntry:
    """Create an event log entry for game end.

    Args:
        result: Victory result with game end details
        turn_number: Current turn number
        phase: Current game phase

    Returns:
        Event log entry describing game end
    """
    return EventLogEntry(
        turn_number=turn_number,
        phase=phase,
        event_type="game_end",
        summary=result.reason or "Game ended",
        metadata={
            "winner": result.winner,
            "details": result.details,
        },
    )

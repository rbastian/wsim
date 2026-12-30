"""Game state model."""

from typing import Self

from pydantic import BaseModel, Field, model_validator

from .common import AimPoint, Broadside, GamePhase, Nationality, Side, WindDirection
from .events import EventLogEntry
from .orders import TurnOrders
from .ship import Ship


class UnfoulingAttempt(BaseModel):
    """One unfouling attempt made this turn."""

    ship_id: str = Field(description="Ship that attempted to unfoul")
    partner_ship_id: str = Field(description="Ship it tried to unfoul from")
    cut_rigging: bool = Field(description="Whether the ship cut a rigging box for +1")


class PendingBroadside(BaseModel):
    """A broadside fired this combat phase whose rolled damage lands when combat ends."""

    firing_ship_id: str = Field(description="Ship that fired")
    broadside: Broadside = Field(description="Broadside that fired (L or R)")
    target_ship_id: str = Field(description="Ship fired at")
    aim: AimPoint = Field(description="Aim point (hull or rigging)")
    hits: int = Field(ge=0, description="Rolled hits on the hull or rigging")
    crew_casualties: int = Field(ge=0, description="Rolled crew casualties")
    gun_damage: int = Field(ge=0, description="Rolled gun damage")
    range: int = Field(ge=0, description="Range in hexes")
    range_bracket: str = Field(description="Range bracket (short/medium/long)")


class Game(BaseModel):
    """Complete game state.

    Represents the entire state of a game including ships, wind, phase, and history.
    """

    # Identity
    id: str = Field(description="Unique game identifier")
    scenario_id: str = Field(description="Scenario this game is based on")
    revision: int = Field(
        ge=0, default=0, description="Number of state changes; each change increments it once"
    )

    # Game state
    turn_number: int = Field(ge=1, default=1, description="Current turn number")
    phase: GamePhase = Field(default=GamePhase.PLANNING, description="Current game phase")

    # Map and environment
    map_width: int = Field(ge=1, description="Map width in hexes")
    map_height: int = Field(ge=1, description="Map height in hexes")
    wind_direction: WindDirection = Field(description="Current wind direction")

    # Sides
    nationalities: dict[Side, Nationality] = Field(
        default_factory=dict, description="Nation whose colours each side flies, if any"
    )

    # Ships
    ships: dict[str, Ship] = Field(description="All ships indexed by ship_id")

    # Current turn orders
    p1_orders: TurnOrders | None = Field(default=None, description="P1 orders for current turn")
    p2_orders: TurnOrders | None = Field(default=None, description="P2 orders for current turn")

    # Unfouling Phase state for the current turn
    unfouling_done: dict[str, bool] = Field(
        default_factory=lambda: {"P1": False, "P2": False},
        description="Whether each side (P1, P2) is done unfouling this turn",
    )
    unfouling_attempts: list[UnfoulingAttempt] = Field(
        default_factory=list, description="Unfouling attempts made this turn"
    )

    # Combat Phase state for the current turn
    pending_broadsides: list[PendingBroadside] = Field(
        default_factory=list,
        description="Broadsides fired this combat phase; their damage lands when combat ends",
    )
    combat_done: dict[str, bool] = Field(
        default_factory=lambda: {"P1": False, "P2": False},
        description="Whether each side (P1, P2) is done firing this turn",
    )

    # Event log
    event_log: list[EventLogEntry] = Field(
        default_factory=list, description="Complete event history"
    )

    # Victory conditions
    turn_limit: int | None = Field(default=None, description="Maximum turns (None = unlimited)")
    victory_condition: str = Field(default="first_struck", description="Victory condition type")
    game_ended: bool = Field(default=False, description="Whether the game has ended")
    winner: str | None = Field(default=None, description="Winner side (P1, P2, or None for draw)")

    @model_validator(mode="after")
    def _check_fouled_with(self) -> Self:
        """Every fouled_with entry names another ship that records it back, same turn."""
        for ship_id, ship in self.ships.items():
            for other_id in ship.fouled_with:
                if other_id == ship_id:
                    raise ValueError(f"Ship {ship_id} is fouled with itself")
                if other_id not in self.ships:
                    raise ValueError(f"Ship {ship_id} is fouled with missing ship {other_id}")
                if ship_id not in self.ships[other_id].fouled_with:
                    raise ValueError(
                        f"Ship {ship_id} is fouled with {other_id}, but {other_id} "
                        f"is not fouled with {ship_id}"
                    )
                if self.ships[other_id].fouled_with[ship_id] != ship.fouled_with[other_id]:
                    raise ValueError(
                        f"Ships {ship_id} and {other_id} are fouled with different turns"
                    )
        return self

    def get_ship(self, ship_id: str) -> Ship:
        """Get a ship by ID.

        Args:
            ship_id: The ship identifier

        Returns:
            The ship

        Raises:
            KeyError: If ship doesn't exist
        """
        return self.ships[ship_id]

    def get_ships_by_side(self, side: str) -> list[Ship]:
        """Get all ships for a given side.

        Args:
            side: The player side (P1 or P2)

        Returns:
            List of ships for that side
        """
        return [ship for ship in self.ships.values() if ship.side == side]

    def add_event(self, event: EventLogEntry) -> None:
        """Add an event to the log.

        Args:
            event: The event to add
        """
        self.event_log.append(event)

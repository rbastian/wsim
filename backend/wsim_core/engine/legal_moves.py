"""Legal movement orders for a ship, and where each one leaves it.

order_refusal is the per-order check of the orders route. legal_moves lists,
for one ship, every end state that a legal order can reach, with the shortest
order that reaches it and the enemy ships it would then have in its broadside
arcs. The ship is moved alone: other ships hold still, so collisions with
moving ships are not predicted, and neither is drift.
"""

from itertools import product

from pydantic import BaseModel, Field

from ..models.common import Broadside, Facing
from ..models.game import Game
from ..models.hex import HexCoord
from ..models.ship import Ship
from .arc import hex_distance
from .combat import can_fire_broadside, get_legal_targets
from .movement_executor import (
    MovementExecutionError,
    _steps_to_notation,
    cut_at_map_exit,
    execute_simultaneous_movement,
)
from .movement_parser import (
    MovementActionType,
    MovementParseError,
    is_no_movement,
    parse_movement,
)
from .targeting import get_ships_in_arc
from .wind import attitude_allowance, validate_movement_against_wind, wind_attitude

# The arc-info route's settings
MAX_ARC_RANGE = 10

_STEPS = (
    MovementActionType.MOVE_FORWARD,
    MovementActionType.TURN_LEFT,
    MovementActionType.TURN_RIGHT,
)


class ArcEntry(BaseModel):
    """An enemy ship in one broadside arc of a move's end state."""

    broadside: Broadside = Field(description="The broadside whose arc holds the ship")
    ship_id: str = Field(description="The enemy ship in the arc")
    range: int = Field(
        ge=0, le=MAX_ARC_RANGE, description="Range to the enemy ship; 0 when they share a hex"
    )
    legal_target: bool = Field(
        description="The broadside is loaded and the closest-target rule allows a shot"
    )


class MoveOption(BaseModel):
    """One end state that a legal order reaches."""

    notation: str = Field(description="The shortest order that reaches this end state")
    bow: HexCoord = Field(description="Bow hex at the end")
    stern: HexCoord = Field(description="Stern hex at the end")
    facing: Facing = Field(description="Facing at the end")
    escaped: bool = Field(description="The order sails the ship off the map")
    attitude: str = Field(description="Wind attitude at the end")
    other_orders: int = Field(ge=0, description="Other legal orders with the same end state")
    arcs: list[ArcEntry] = Field(description="Enemy ships in the broadside arcs at the end")
    drift_warning: bool = Field(description="The ship may drift downwind after this order")


def _is_no_movement(notation: str) -> bool:
    """Return True if the order parses to no movement (the '0' order)."""
    try:
        return is_no_movement(parse_movement(notation))
    except MovementParseError:
        return False


def order_refusal(game: Game, ship: Ship, notation: str) -> str | None:
    """The reason the orders route refuses this order for the ship, or None if it is legal.

    A struck, escaped or fouled ship may only be given the no-movement order.
    The order is walked against the map edges, then against the wind up to the
    step where it leaves the map: an order that sails off the map is legal, a
    turn that swings the stern off is not.
    """
    if _is_no_movement(notation):
        return None
    if ship.struck:
        return f"{ship.name} has struck and cannot move"
    if ship.escaped:
        return f"{ship.name} has left the battle and cannot move"
    if ship.fouled:
        return f"{ship.name} is fouled and cannot move or turn"
    try:
        parsed = parse_movement(notation)
    except MovementParseError as e:
        return f"Invalid movement for {ship.name}: {e}"
    try:
        kept = cut_at_map_exit(parsed, ship, game.map_width, game.map_height)
        validate_movement_against_wind(kept, ship, game.wind_direction)
    except (MovementExecutionError, MovementParseError) as e:
        return str(e)
    return None


def _candidates(allowance: int) -> list[str]:
    """Canonical orders up to the allowance; with no allowance, '0' and one free turn."""
    if allowance == 0:
        return ["0", "L", "R"]
    notations = ["0"]
    for length in range(1, allowance + 1):
        notations.extend(
            _steps_to_notation(list(steps)) for steps in product(_STEPS, repeat=length)
        )
    return notations


def _shortest_key(notation: str) -> tuple[int, int, str]:
    """Fewest characters, then fewest turns, then alphabetical."""
    return len(notation), sum(char in "LR" for char in notation), notation


def _arcs(game: Game, ship: Ship) -> list[ArcEntry]:
    """Enemy ships in the battle inside each broadside arc, enemies holding still.

    A ship is a legal target when the broadside can fire and get_legal_targets
    (the closest-target rule) allows a shot at it.
    """
    ships = {**game.ships, ship.id: ship}
    others = [other for other in ships.values() if other.id != ship.id and not other.escaped]
    bounds = {"map_width": game.map_width, "map_height": game.map_height}
    entries = []
    for broadside in Broadside:
        legal = (
            {
                target.id
                for target in get_legal_targets(ship, ships, broadside, MAX_ARC_RANGE, **bounds)
            }
            if can_fire_broadside(ship, broadside)
            else set()
        )
        in_arc = [
            info
            for info in get_ships_in_arc(ship, others, broadside, MAX_ARC_RANGE, **bounds)
            if info.ship.side != ship.side and info.ship.in_battle
        ]
        entries.extend(
            ArcEntry(
                broadside=broadside,
                ship_id=info.ship.id,
                range=info.distance,
                legal_target=info.ship.id in legal,
            )
            for info in in_arc
        )
    return entries


def _end_states(game: Game, ship: Ship) -> dict[tuple, tuple[Ship, bool, list[str]]]:
    """Each end state of the ship's legal orders: the ship there, whether its bow moved,
    and the orders that reach it."""
    allowance = attitude_allowance(
        wind_attitude(ship.facing, game.wind_direction), ship.battle_sail_speed
    )
    ends: dict[tuple, tuple[Ship, bool, list[str]]] = {}
    for notation in _candidates(allowance):
        if order_refusal(game, ship, notation) is not None:
            continue
        moved, result = execute_simultaneous_movement(
            {ship.id: ship},
            {ship.id: parse_movement(notation)},
            game.map_width,
            game.map_height,
            wind_direction=game.wind_direction,
        )
        after = moved[ship.id]
        key = (after.bow_hex, after.stern_hex, after.facing, after.escaped)
        ends.setdefault(key, (after, result.ships_moved[ship.id], []))[2].append(notation)
    return ends


def end_state_count(game: Game, ship_id: str) -> int:
    """The number of distinct end states of the ship's legal orders (see legal_moves)."""
    return len(_end_states(game, game.get_ship(ship_id)))


def legal_moves(game: Game, ship_id: str) -> list[MoveOption]:
    """Every end state a legal order reaches for the ship.

    The bow that sails farthest comes first, then the shorter order.

    Raises:
        KeyError: If the game has no such ship
    """
    ship = game.get_ship(ship_id)
    options = [
        MoveOption(
            notation=min(notations, key=_shortest_key),
            bow=after.bow_hex,
            stern=after.stern_hex,
            facing=after.facing,
            escaped=after.escaped,
            attitude=wind_attitude(after.facing, game.wind_direction),
            other_orders=len(notations) - 1,
            arcs=[] if after.escaped else _arcs(game, after),
            drift_warning=ship.turns_without_bow_advance >= 1 and not bow_advanced,
        )
        for after, bow_advanced, notations in _end_states(game, ship).values()
    ]
    return sorted(
        options,
        key=lambda option: (
            -hex_distance(ship.bow_hex, option.bow),
            _shortest_key(option.notation),
        ),
    )

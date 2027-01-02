"""Legal movement orders for a ship, and where each one leaves it.

order_refusal is the per-order check of the orders route. legal_moves lists,
for one ship, every end state that a legal order can reach, with the shortest
order that reaches it and the enemy ships it would then have in its broadside
arcs. Other ships hold still: an order whose path runs into one of them is
still listed, marked with that ship, and collisions with moving ships are not
predicted, nor is drift.
"""

from typing import NamedTuple

from pydantic import BaseModel, Field

from ..models.common import Broadside, Facing
from ..models.game import Game
from ..models.hex import HexCoord
from ..models.ship import Ship
from .arc import hex_distance
from .collision import detect_hex_occupancy, get_ship_hexes
from .combat import can_fire_broadside, get_legal_targets
from .movement_executor import (
    MovementExecutionError,
    _steps_to_notation,
    _take_step,
    cut_at_map_exit,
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
    range: int = Field(ge=1, le=MAX_ARC_RANGE, description="Range to the enemy ship")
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
    collides_with: str | None = Field(
        description="The first ship, holding still, whose hex the order's path enters, "
        "ends on or swings its stern into; None if the path is clear"
    )
    arcs: list[ArcEntry] = Field(
        description="Enemy ships in the broadside arcs at the end; none when the order collides"
    )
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


class _Reach(NamedTuple):
    """Orders that reach one state, represented by the best of them."""

    ship: Ship  # the ship after the order
    steps: tuple[MovementActionType, ...]  # the order's steps
    notation: str  # the order
    count: int  # how many canonical orders it stands for
    collider: str | None  # the first ship the order runs into (None if clear)


def _rank(reach: _Reach) -> tuple:
    """A clear order before one that collides, then the shortest order."""
    return reach.collider is not None, _shortest_key(reach.notation)


def _merge(found: dict[tuple, _Reach], key: tuple, reach: _Reach) -> None:
    """Add the orders of reach to found[key], keeping the better of the two orders."""
    if key in found:
        kept = min(found[key], reach, key=_rank)
        reach = kept._replace(count=found[key].count + reach.count)
    found[key] = reach


def _end_states(game: Game, ship: Ship) -> dict[tuple, _Reach]:
    """Each end state of the ship's legal orders: the ship there, the listed order,
    how many canonical orders reach it, and the ship the listed order runs into.

    The end state is where the ship would be if it sailed alone. The listed order
    is the shortest clear order that reaches it, or the shortest order if every
    one runs into a ship that holds still.

    The canonical orders are the step sequences of up to the allowance (one free
    turn when it is 0), plus '0'. They are walked one step at a time. A refused
    order refuses every order that starts with it, so it is not extended. Orders
    that reach the same position with the same facing, the same straight stretch
    (0 when the last step was a turn) and that both run into a ship, or both do
    not, are merged: the wind, map and collision rules treat their extensions
    alike, and the shorter of them stays shorter when extended. An order that sails off the map
    drops its later steps, so it stands for itself and every order that starts
    with it.
    """
    max_steps = max(
        1,
        attitude_allowance(wind_attitude(ship.facing, game.wind_direction), ship.battle_sail_speed),
    )
    others = {other_id: other for other_id, other in game.ships.items() if other_id != ship.id}
    occupancy = detect_hex_occupancy(others)
    ends: dict[tuple, _Reach] = {}

    def record(reach: _Reach) -> None:
        after = reach.ship
        _merge(ends, (after.bow_hex, after.stern_hex, after.facing, after.escaped), reach)

    start = _Reach(ship, (), "0", 1, None)
    record(start)
    # state (bow, facing, straight stretch, runs into a ship) -> the orders that reach it
    layer: dict[tuple, _Reach] = {(ship.bow_hex, ship.facing, 0, False): start}
    for used in range(1, max_steps + 1):
        extensions = sum(3**rest for rest in range(max_steps - used + 1))
        next_layer: dict[tuple, _Reach] = {}
        for (_, _, stretch, _), (here, steps, _, count, before) in layer.items():
            for step in _STEPS:
                longer = (*steps, step)
                notation = _steps_to_notation(list(longer))
                if order_refusal(game, ship, notation) is not None:
                    continue
                after = _take_step(
                    here, step, 0, game.map_width, game.map_height, check_speed=False
                )
                if after.escaped:
                    record(_Reach(after, longer, notation, count * extensions, before))
                    continue
                collider = before or min(
                    (hit for h in get_ship_hexes(after) for hit in occupancy.get(h, [])),
                    default=None,
                )
                forward = step == MovementActionType.MOVE_FORWARD
                state = (
                    after.bow_hex,
                    after.facing,
                    stretch + 1 if forward else 0,
                    collider is not None,
                )
                _merge(next_layer, state, _Reach(after, longer, notation, count, collider))
        for reach in next_layer.values():
            record(reach)
        layer = next_layer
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
            notation=notation,
            bow=after.bow_hex,
            stern=after.stern_hex,
            facing=after.facing,
            escaped=after.escaped,
            attitude=wind_attitude(after.facing, game.wind_direction),
            other_orders=count - 1,
            collides_with=collider,
            arcs=[] if after.escaped or collider else _arcs(game, after),
            drift_warning=ship.turns_without_bow_advance >= 1
            and not after.escaped
            and parse_movement(notation).total_forward_hexes == 0,
        )
        for after, _, notation, count, collider in _end_states(game, ship).values()
    ]
    return sorted(
        options,
        key=lambda option: (
            -hex_distance(ship.bow_hex, option.bow),
            _shortest_key(option.notation),
        ),
    )

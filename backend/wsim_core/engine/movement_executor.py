"""Movement execution engine for simultaneous ship movement.

This module executes parsed movement actions one step at a time for all ships
simultaneously (a turn or one hex forward is a step), resolving collisions at
the step where they happen, and tracks hex geometry and movement.
"""

from itertools import count, groupby

from pydantic import BaseModel, Field

from ..models.common import Facing, WindDirection
from ..models.hex import HexCoord
from ..models.ship import Ship
from .collision import CollisionRecord, detect_hex_occupancy, resolve_step_collisions
from .movement_parser import MovementActionType, MovementParseError, ParsedMovement
from .rng import RNG, create_rng


class MovementExecutionError(Exception):
    """Raised when movement execution fails."""

    pass


class MovementExecutionResult(BaseModel):
    """Result of executing movement for all ships."""

    ships_moved: dict[str, bool] = Field(
        description="Map of ship_id to whether bow advanced this turn"
    )
    total_actions_executed: int = Field(default=0, ge=0, description="Total steps taken")
    collisions: list[CollisionRecord] = Field(
        default_factory=list, description="Collisions in the order they were resolved"
    )
    executed_movements: dict[str, str] = Field(
        default_factory=dict,
        description="Map of ship_id to the steps it kept, in movement notation",
    )


# Hex geometry constants and utilities
# Using offset coordinates (odd-q vertical layout)


def turn_left(facing: Facing) -> Facing:
    """Rotate facing 60 degrees counter-clockwise (left).

    A flat-top hex has six directions, so six turns make a full circle:
    N -> NW -> SW -> S -> SE -> NE -> N.
    """
    rotation_map = {
        Facing.N: Facing.NW,
        Facing.NW: Facing.SW,
        Facing.SW: Facing.S,
        Facing.S: Facing.SE,
        Facing.SE: Facing.NE,
        Facing.NE: Facing.N,
    }
    return rotation_map[facing]


def turn_right(facing: Facing) -> Facing:
    """Rotate facing 60 degrees clockwise (right).

    A flat-top hex has six directions, so six turns make a full circle:
    N -> NE -> SE -> S -> SW -> NW -> N.
    """
    rotation_map = {
        Facing.N: Facing.NE,
        Facing.NE: Facing.SE,
        Facing.SE: Facing.S,
        Facing.S: Facing.SW,
        Facing.SW: Facing.NW,
        Facing.NW: Facing.N,
    }
    return rotation_map[facing]


def opposite_facing(facing: Facing) -> Facing:
    """Return the direction 180 degrees from facing (N/S, NE/SW, SE/NW)."""
    opposite_map = {
        Facing.N: Facing.S,
        Facing.NE: Facing.SW,
        Facing.SE: Facing.NW,
        Facing.S: Facing.N,
        Facing.SW: Facing.NE,
        Facing.NW: Facing.SE,
    }
    return opposite_map[facing]


# Neighbour offsets for the odd-q vertical layout (odd columns shifted down half a row)
# Format: (col_offset, row_offset_even_col, row_offset_odd_col)
_DIRECTION_OFFSETS: dict[Facing, tuple[int, int, int]] = {
    Facing.N: (0, -1, -1),
    Facing.NE: (1, -1, 0),
    Facing.SE: (1, 0, 1),
    Facing.S: (0, 1, 1),
    Facing.SW: (-1, 0, 1),
    Facing.NW: (-1, -1, 0),
}


def _step(col: int, row: int, direction: Facing) -> tuple[int, int]:
    """Return the (col, row) one hex away in direction, which may be off the map."""
    col_offset, row_offset_even, row_offset_odd = _DIRECTION_OFFSETS[direction]
    return col + col_offset, row + (row_offset_odd if col % 2 == 1 else row_offset_even)


def get_adjacent_hex(hex_coord: HexCoord, direction: Facing) -> HexCoord:
    """Get the adjacent hex in the given direction.

    Uses odd-q vertical layout hex grid geometry.
    In odd-q:
    - Odd columns (col % 2 == 1) are shifted down by 0.5 row
    - Even columns (col % 2 == 0) are aligned

    Args:
        hex_coord: Starting hex coordinate
        direction: Direction to move

    Returns:
        The adjacent hex coordinate in that direction
    """
    col, row = _step(hex_coord.col, hex_coord.row, direction)
    return HexCoord(col=col, row=row)


def get_adjacent_hex_on_map(
    hex_coord: HexCoord, direction: Facing, map_width: int, map_height: int
) -> HexCoord | None:
    """Return the adjacent hex in direction, or None if it lies off the map.

    The bounds are checked before the HexCoord is built, because a HexCoord
    cannot hold a negative coordinate.
    """
    col, row = _step(hex_coord.col, hex_coord.row, direction)
    if not (0 <= col < map_width and 0 <= row < map_height):
        return None
    return get_adjacent_hex(hex_coord, direction)


def calculate_stern_from_bow(bow: HexCoord, facing: Facing) -> HexCoord:
    """Calculate stern hex based on bow hex and facing.

    The stern is always one hex behind the bow in the opposite direction.

    Args:
        bow: Bow hex coordinate
        facing: Ship facing direction

    Returns:
        Stern hex coordinate
    """
    return get_adjacent_hex(bow, opposite_facing(facing))


def execute_ship_turn(
    ship: Ship, turn_direction: MovementActionType, map_width: int, map_height: int
) -> Ship:
    """Execute a turn action for a ship.

    Args:
        ship: The ship to turn
        turn_direction: TURN_LEFT or TURN_RIGHT
        map_width: Map width for bounds checking
        map_height: Map height for bounds checking

    Returns:
        Updated ship with new facing (bow unchanged)

    Raises:
        MovementExecutionError: If turn_direction is invalid or the new stern
            would be off the map
    """
    if turn_direction == MovementActionType.TURN_LEFT:
        new_facing = turn_left(ship.facing)
    elif turn_direction == MovementActionType.TURN_RIGHT:
        new_facing = turn_right(ship.facing)
    else:
        raise MovementExecutionError(
            f"Invalid turn direction: {turn_direction}. Must be TURN_LEFT or TURN_RIGHT"
        )

    # The stern swings to the hex behind the bow; check it is on the map before building it
    new_stern = get_adjacent_hex_on_map(
        ship.bow_hex, opposite_facing(new_facing), map_width, map_height
    )
    if new_stern is None:
        raise MovementExecutionError(
            f"Ship {ship.name} turn would go out of bounds: "
            f"turning to {new_facing.value} at ({ship.bow_hex.col}, {ship.bow_hex.row}) "
            f"puts the stern off the map, map size ({map_width}, {map_height})"
        )

    return ship.model_copy(update={"facing": new_facing, "stern_hex": new_stern})


def execute_ship_forward_movement(
    ship: Ship, distance: int, map_width: int, map_height: int
) -> Ship:
    """Execute forward movement for a ship.

    Args:
        ship: The ship to move
        distance: Number of hexes to move forward
        map_width: Map width for bounds checking
        map_height: Map height for bounds checking

    Returns:
        Updated ship with new position

    Raises:
        MovementExecutionError: If movement would go out of bounds
    """
    if distance <= 0:
        return ship

    # Move the bow one hex at a time, checking bounds before each step
    new_bow = ship.bow_hex
    for _ in range(distance):
        next_bow = get_adjacent_hex_on_map(new_bow, ship.facing, map_width, map_height)
        if next_bow is None:
            raise MovementExecutionError(
                f"Ship {ship.name} movement would go out of bounds: "
                f"step {ship.facing.value} from ({new_bow.col}, {new_bow.row}), "
                f"map size ({map_width}, {map_height})"
            )
        new_bow = next_bow

    # Calculate new stern position
    new_stern = calculate_stern_from_bow(new_bow, ship.facing)

    return ship.model_copy(update={"bow_hex": new_bow, "stern_hex": new_stern})


def _expand_steps(parsed_movement: ParsedMovement) -> list[MovementActionType]:
    """Split parsed actions into unit steps: a turn, or one hex forward."""
    steps: list[MovementActionType] = []
    for action in parsed_movement.actions:
        if action.action_type == MovementActionType.MOVE_FORWARD:
            steps.extend([MovementActionType.MOVE_FORWARD] * action.distance)
        elif action.action_type != MovementActionType.NO_MOVEMENT:
            steps.append(action.action_type)
    return steps


def _steps_to_notation(steps: list[MovementActionType]) -> str:
    """Write unit steps back in movement notation ('0' when there are none)."""
    notation = ""
    for step, group in groupby(steps):
        count = len(list(group))
        if step == MovementActionType.MOVE_FORWARD:
            # A notation digit is at most 9 hexes.
            notation += "9" * (count // 9) + (str(count % 9) if count % 9 else "")
        else:
            notation += ("L" if step == MovementActionType.TURN_LEFT else "R") * count
    return notation or "0"


def _take_step(
    ship: Ship,
    step: MovementActionType,
    hexes_moved: int,
    map_width: int,
    map_height: int,
    check_speed: bool,
) -> Ship:
    """Take one unit step, checking the map edges and, if asked, the battle sail speed."""
    if step != MovementActionType.MOVE_FORWARD:
        return execute_ship_turn(ship, step, map_width, map_height)
    if check_speed and hexes_moved + 1 > ship.battle_sail_speed:
        raise MovementExecutionError(
            f"Ship {ship.name} movement exceeds battle sail speed: "
            f"attempted {hexes_moved + 1} hexes, allowed {ship.battle_sail_speed}"
        )
    return execute_ship_forward_movement(ship, 1, map_width, map_height)


def execute_simultaneous_movement(
    ships: dict[str, Ship],
    movements: dict[str, ParsedMovement],
    map_width: int,
    map_height: int,
    rng: RNG | None = None,
    *,
    wind_direction: WindDirection | None = None,
) -> tuple[dict[str, Ship], MovementExecutionResult]:
    """Execute simultaneous movement for all ships, one step at a time.

    Each turn (L or R) is one step, and a forward move of n hexes is n steps.
    Step k is taken by every ship that has a k-th step, at the same time. Ships
    without orders, or with fewer steps, stay put but still occupy their hexes.
    After each step, collisions are resolved (see resolve_step_collisions), and
    every ship in a collision takes no further steps this turn. Map edges and the
    movement allowance are checked only for steps a ship takes.

    When wind_direction is given, every plan is checked against the wind
    attitude rules before any step, and that check replaces the per-step
    battle sail speed check.

    Args:
        ships: Dictionary of all ships by ship_id
        movements: Dictionary of parsed movements by ship_id
        map_width: Map width for bounds checking
        map_height: Map height for bounds checking
        rng: Random number generator for collision die rolls (None creates one)
        wind_direction: The game's wind, to check each plan against the wind
            attitude rules (None keeps the battle sail speed check)

    Returns:
        Tuple of (updated ships dict, execution result)

    Raises:
        MovementExecutionError: If any ship's movement is invalid, or two ships
            share a hex before movement starts
    """
    for ship_id in movements:
        if ship_id not in ships:
            raise MovementExecutionError(f"Ship {ship_id} not found in game")

    for ship_ids in detect_hex_occupancy(ships).values():
        if len(ship_ids) > 1:
            names = " and ".join(ships[ship_id].name for ship_id in sorted(ship_ids))
            raise MovementExecutionError(f"Ships {names} share a hex before movement")

    if wind_direction is not None:
        # Imported here because wind.py imports this module's turn helpers.
        from .wind import validate_movement_against_wind

        for ship_id, parsed in movements.items():
            try:
                validate_movement_against_wind(parsed, ships[ship_id], wind_direction)
            except MovementParseError as e:
                raise MovementExecutionError(str(e)) from e

    if rng is None:
        rng = create_rng()

    plans = {ship_id: _expand_steps(parsed) for ship_id, parsed in movements.items()}
    kept_steps: dict[str, list[MovementActionType]] = {ship_id: [] for ship_id in movements}
    hexes_moved = dict.fromkeys(movements, 0)
    stopped: set[str] = set()
    collisions: list[CollisionRecord] = []
    current = {ship_id: ship.model_copy(deep=True) for ship_id, ship in ships.items()}

    for step in count(1):
        movers = {
            ship_id: plan[step - 1]
            for ship_id, plan in plans.items()
            if len(plan) >= step and ship_id not in stopped
        }
        if not movers:
            break

        after = dict(current)
        for ship_id, action in movers.items():
            after[ship_id] = _take_step(
                current[ship_id],
                action,
                hexes_moved[ship_id],
                map_width,
                map_height,
                check_speed=wind_direction is None,
            )
        turning = {s for s, action in movers.items() if action != MovementActionType.MOVE_FORWARD}
        current, records = resolve_step_collisions(step, current, after, turning, rng)

        collisions.extend(records)
        reverted = {ship_id for record in records for ship_id in record.reverted_ship_ids}
        stopped.update(ship_id for record in records for ship_id in record.ship_ids)
        for ship_id, action in movers.items():
            if ship_id not in reverted:
                kept_steps[ship_id].append(action)
                if action == MovementActionType.MOVE_FORWARD:
                    hexes_moved[ship_id] += 1

    result = MovementExecutionResult(
        ships_moved={ship_id: hexes_moved[ship_id] > 0 for ship_id in movements},
        total_actions_executed=sum(len(kept) for kept in kept_steps.values()),
        collisions=collisions,
        executed_movements={
            ship_id: _steps_to_notation(kept) for ship_id, kept in kept_steps.items()
        },
    )

    return current, result

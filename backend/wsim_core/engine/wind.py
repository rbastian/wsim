"""Wind attitude rules for movement (rulebook 7.1.4-7.1.17, basic game).

A ship's wind attitude is where the wind comes from relative to its bow:
dead ahead is D, 60 degrees off the bow is C, 120 degrees off the bow is A
and dead astern is B. The attitude at the start of the turn sets how many
movement factors the ship has; each forward hex and each turn costs one.
"""

from typing import Literal

from ..models.common import Facing, WindDirection
from ..models.ship import Ship
from .movement_executor import turn_left, turn_right
from .movement_parser import MovementActionType, MovementParseError, ParsedMovement

Attitude = Literal["A", "B", "C", "D"]

_DIRECTION_ORDER = list(Facing)
_ATTITUDE_BY_STEPS: dict[int, Attitude] = {0: "D", 1: "C", 2: "A", 3: "B"}


def wind_attitude(facing: Facing, wind_direction: WindDirection) -> Attitude:
    """Return the wind attitude of a ship with this facing in this wind."""
    steps = abs(_DIRECTION_ORDER.index(facing) - _DIRECTION_ORDER.index(Facing(wind_direction)))
    return _ATTITUDE_BY_STEPS[min(steps, 6 - steps)]


def attitude_allowance(attitude: Attitude, battle_sail_speed: int) -> int:
    """Return the movement allowance of an attitude: A = S, B = S-1, C = 1, D = 0."""
    allowance = {
        "A": battle_sail_speed,
        "B": battle_sail_speed - 1,
        "C": 1,
        "D": 0,
    }[attitude]
    return max(0, allowance)


def _factors(parsed: ParsedMovement) -> int:
    """Count the movement factors an order uses: one per forward hex and per turn."""
    return sum(
        action.distance if action.action_type == MovementActionType.MOVE_FORWARD else 1
        for action in parsed.actions
        if action.action_type != MovementActionType.NO_MOVEMENT
    )


def validate_movement_against_wind(
    parsed: ParsedMovement, ship: Ship, wind_direction: WindDirection
) -> None:
    """Check an order against the wind attitude rules.

    The order is walked left to right, and the first rule it breaks is raised
    as a MovementParseError whose message starts with the ship's name.
    """

    def refuse(reason: str) -> MovementParseError:
        return MovementParseError(f"{ship.name}: {reason}")

    start_attitude = wind_attitude(ship.facing, wind_direction)
    allowance = attitude_allowance(start_attitude, ship.battle_sail_speed)

    if allowance == 0:
        # 7.1.15: a ship with no allowance may still turn 60 degrees in place, free.
        if parsed.original_notation not in ("0", "L", "R"):
            raise refuse(
                f"Attitude {start_attitude} allows no movement: only one free turn (L or R) or 0"
            )
        return

    facing = ship.facing
    used = 0
    stretch = 0
    last_was_turn = False
    stopped = False

    for action in parsed.actions:
        if action.action_type == MovementActionType.NO_MOVEMENT:
            continue
        if stopped:
            raise refuse("A ship that turns into the wind (attitude D) must stop")

        is_turn = action.action_type != MovementActionType.MOVE_FORWARD
        if is_turn and last_was_turn:
            raise refuse("One turn per hex: move at least one hex between turns")

        # A forward move is walked one hex at a time, so that the first rule broken is reported.
        for _ in range(1 if is_turn else action.distance):
            used += 1
            if used > allowance:
                raise refuse(
                    f"Attitude {start_attitude} allows {allowance} movement factors; "
                    f"this order uses {_factors(parsed)}"
                )
            if not is_turn:
                attitude = wind_attitude(facing, wind_direction)
                stretch_limit = attitude_allowance(attitude, ship.battle_sail_speed)
                stretch += 1
                if stretch > stretch_limit:
                    raise refuse(
                        f"Attitude {attitude} allows {stretch_limit} hexes in a straight stretch"
                    )

        if is_turn:
            turn = turn_left if action.action_type == MovementActionType.TURN_LEFT else turn_right
            facing = turn(facing)
            stretch = 0
            stopped = wind_attitude(facing, wind_direction) == "D"
        last_was_turn = is_turn

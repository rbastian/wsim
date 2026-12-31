"""Drift system for ships without forward movement.

Implements the drift rule: ships that fail to advance their bow hex for 2 consecutive
turns must drift 1 hex downwind.
"""

from pydantic import BaseModel, Field

from ..models.common import Facing, GamePhase, WindDirection
from ..models.events import EventLogEntry
from ..models.hex import HexCoord
from ..models.ship import Ship
from .collision import detect_hex_occupancy
from .fouling import fouled_groups
from .movement_executor import (
    get_adjacent_hex_on_map,
    opposite_facing,
)


class DriftResult(BaseModel):
    """Result of checking and applying drift to ships."""

    drifted_ships: dict[str, tuple[HexCoord, HexCoord]] = Field(
        description="Map of ship_id to (new_bow, new_stern) for ships that drifted"
    )
    events: list[EventLogEntry] = Field(default_factory=list, description="Drift events")


def get_downwind_direction(wind_direction: WindDirection) -> WindDirection:
    """Get the downwind direction (opposite of wind direction).

    Args:
        wind_direction: Current wind direction (where wind comes FROM)

    Returns:
        Direction wind is blowing TO (downwind)
    """
    return WindDirection(opposite_facing(Facing(wind_direction.value)).value)


def update_drift_tracking(
    ships: dict[str, Ship], movement_result: dict[str, bool]
) -> dict[str, Ship]:
    """Update drift tracking counters based on movement results.

    Increments turns_without_bow_advance for ships that didn't advance their bow,
    resets it to 0 for ships that did advance.

    Args:
        ships: Dictionary of all ships by ship_id
        movement_result: Map of ship_id to whether bow advanced this turn

    Returns:
        Updated ships dictionary with new drift tracking values
    """
    updated_ships = {}

    for ship_id, ship in ships.items():
        bow_advanced = movement_result.get(ship_id, False)

        if bow_advanced:
            # Reset counter if bow advanced
            updated_ships[ship_id] = ship.model_copy(update={"turns_without_bow_advance": 0})
        else:
            # Increment counter if bow did not advance
            updated_ships[ship_id] = ship.model_copy(
                update={"turns_without_bow_advance": ship.turns_without_bow_advance + 1}
            )

    return updated_ships


def apply_drift(
    ships: dict[str, Ship],
    wind_direction: WindDirection,
    map_width: int,
    map_height: int,
    turn_number: int,
) -> tuple[dict[str, Ship], DriftResult]:
    """Apply drift to ships that haven't advanced for 2 turns.

    Ships with turns_without_bow_advance >= 2 drift 1 hex downwind, keeping
    their facing. Ships fouled together (see fouled_groups) drift as one group:
    when any ship of the group is due, every ship of the group moves by the same
    offset. A ship or group whose drift would take any of its hexes off the map
    escapes: it is marked escaped where it is and leaves the battle, with a
    ship_escaped event. Escaped ships do not drift. A ship or group does not
    drift when any of its new hexes is a hex another ship holds after movement
    or another drifting ship enters; the group's own hexes never block it, and
    an escaping ship's hexes are free. A blocked ship or group keeps
    its counters, so it tries again next turn. A ship or group that drifts
    resets its counters to 0.

    A ship that fouled this turn (a fouled_with turn equal to turn_number) does
    not drift, nor does its group, and its counter restarts at 0 after this
    drift step (8.3.6), so a pair that fouls on turn T first drifts on T + 2.

    Args:
        ships: Dictionary of all ships by ship_id
        wind_direction: Current wind direction
        map_width: Map width for bounds checking
        map_height: Map height for bounds checking
        turn_number: Current turn number, for newly fouled ships and event logging

    Returns:
        Tuple of (updated ships dict, drift result with events)
    """
    downwind = get_downwind_direction(wind_direction)
    # Convert WindDirection to Facing for hex geometry calculations
    downwind_facing = Facing(downwind.value)
    updated_ships = dict(ships)
    drifted_ships = {}
    events = []

    def blocked_event(ship_id: str, reason: str, detail: str, blocking_ship_ids: list[str]) -> None:
        ship = ships[ship_id]
        events.append(
            EventLogEntry(
                turn_number=turn_number,
                phase=GamePhase.MOVEMENT,
                event_type="drift_blocked",
                summary=f"Ship {ship.name} ({ship_id}) cannot drift - {detail}",
                metadata={
                    "ship_id": ship_id,
                    "ship_name": ship.name,
                    "wind_direction": wind_direction.value,
                    "reason": reason,
                    "blocking_ship_ids": blocking_ship_ids,
                },
            )
        )

    newly_fouled = {
        ship_id for ship_id, ship in ships.items() if turn_number in ship.fouled_with.values()
    }

    # Each fouled group drifts as one unit; every other ship is a unit of its own.
    # Units and their ships keep the order of the ships dict.
    group_of = {ship_id: group for group in fouled_groups(ships) for ship_id in group}
    units: list[list[str]] = []
    seen: set[str] = set()
    for ship_id in ships:
        if ship_id not in seen:
            unit = group_of.get(ship_id, {ship_id})
            seen |= unit
            units.append([s for s in ships if s in unit])

    # Work out where every drifting unit would go before moving any of them.
    # A unit whose drift would take any of its hexes off the map escapes instead.
    targets: dict[str, tuple[HexCoord, HexCoord]] = {}
    drifting_units: list[list[str]] = []
    escaping: list[str] = []
    for members in units:
        if (
            newly_fouled & set(members)
            or all(ships[s].escaped for s in members)
            or all(ships[s].turns_without_bow_advance < 2 for s in members)
        ):
            continue
        unit_targets: dict[str, tuple[HexCoord, HexCoord]] = {}
        for ship_id in members:
            ship = ships[ship_id]
            # Move the bow 1 hex downwind, then put the stern behind it on the
            # ship's axis. A step in one direction is the same cube offset from
            # every hex, so all ships of a group keep their relative positions.
            # Offsetting the stern separately in (col, row) breaks the axis when
            # bow and stern are on columns of different parity. Each hex is
            # checked against the map edges before its HexCoord is built.
            new_bow = get_adjacent_hex_on_map(ship.bow_hex, downwind_facing, map_width, map_height)
            new_stern = (
                get_adjacent_hex_on_map(
                    new_bow, opposite_facing(ship.facing), map_width, map_height
                )
                if new_bow is not None
                else None
            )
            if new_bow is None or new_stern is None:
                break
            unit_targets[ship_id] = (new_bow, new_stern)
        else:
            targets.update(unit_targets)
            drifting_units.append(members)
            continue
        escaping.extend(members)

    # A unit escapes whole, so clearing its fouling links leaves no link dangling
    for ship_id in escaping:
        ship = ships[ship_id]
        updated_ships[ship_id] = ship.model_copy(
            update={"escaped": True, "fouled_with": {}, "turns_without_bow_advance": 0}
        )
        events.append(
            EventLogEntry(
                turn_number=turn_number,
                phase=GamePhase.MOVEMENT,
                event_type="ship_escaped",
                summary=f"{ship.name} drifts off the map and leaves the battle",
                metadata={
                    "ship_id": ship_id,
                    "ship_name": ship.name,
                    "cause": "drift",
                    "wind_direction": wind_direction.value,
                    "drift_direction": downwind.value,
                },
            )
        )

    # A drift is blocked by a hex another ship holds after movement, or by a
    # hex another drifting ship enters. Drift moves every ship by the same
    # vector, so the second case is defensive: it needs ships already sharing
    # a hex, which the start-of-movement guard rejects.
    # An escaping ship's hexes are free.
    claimed = detect_hex_occupancy(updated_ships)
    for ship_id, target in targets.items():
        for hex_coord in target:
            claimed.setdefault(hex_coord, []).append(ship_id)

    for members in drifting_units:
        blocking_ship_ids = sorted(
            {other_id for s in members for h in targets[s] for other_id in claimed[h]}
            - set(members)
        )
        if blocking_ship_ids:
            # The counters are not reset, so the unit tries again next turn.
            blocking_names = ", ".join(ships[other_id].name for other_id in blocking_ship_ids)
            for ship_id in members:
                blocked_event(
                    ship_id, "occupied", f"would run into {blocking_names}", blocking_ship_ids
                )
            continue

        for ship_id in members:
            ship = ships[ship_id]
            new_bow, new_stern = targets[ship_id]
            updated_ships[ship_id] = ship.model_copy(
                update={
                    "bow_hex": new_bow,
                    "stern_hex": new_stern,
                    "turns_without_bow_advance": 0,  # Reset counter after drift
                }
            )
            drifted_ships[ship_id] = (new_bow, new_stern)

            events.append(
                EventLogEntry(
                    turn_number=turn_number,
                    phase=GamePhase.MOVEMENT,
                    event_type="drift",
                    summary=(
                        f"Ship {ship.name} ({ship_id}) drifted 1 hex {downwind.value} "
                        f"(no bow advance for {ship.turns_without_bow_advance} turns)"
                    ),
                    metadata={
                        "ship_id": ship_id,
                        "ship_name": ship.name,
                        "old_bow": {"col": ship.bow_hex.col, "row": ship.bow_hex.row},
                        "new_bow": {"col": new_bow.col, "row": new_bow.row},
                        "old_stern": {"col": ship.stern_hex.col, "row": ship.stern_hex.row},
                        "new_stern": {"col": new_stern.col, "row": new_stern.row},
                        "wind_direction": wind_direction.value,
                        "drift_direction": downwind.value,
                        "turns_without_advance": ship.turns_without_bow_advance,
                    },
                )
            )

    for ship_id in newly_fouled:
        updated_ships[ship_id] = updated_ships[ship_id].model_copy(
            update={"turns_without_bow_advance": 0}
        )

    result = DriftResult(drifted_ships=drifted_ships, events=events)
    return updated_ships, result


def check_and_apply_drift(
    ships: dict[str, Ship],
    movement_result: dict[str, bool],
    wind_direction: WindDirection,
    map_width: int,
    map_height: int,
    turn_number: int,
) -> tuple[dict[str, Ship], DriftResult]:
    """Update drift tracking and apply drift in one step.

    This is a convenience function that combines drift tracking updates
    with drift application.

    Args:
        ships: Dictionary of all ships by ship_id
        movement_result: Map of ship_id to whether bow advanced this turn
        wind_direction: Current wind direction
        map_width: Map width for bounds checking
        map_height: Map height for bounds checking
        turn_number: Current turn number for event logging

    Returns:
        Tuple of (updated ships dict, drift result with events)
    """
    # First update drift tracking based on movement
    tracked_ships = update_drift_tracking(ships, movement_result)

    # Then apply drift to ships that need it
    return apply_drift(tracked_ships, wind_direction, map_width, map_height, turn_number)

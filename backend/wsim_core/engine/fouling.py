"""Fouling of ships that collide (rules 8.3.5-8.3.6 and the Fouling Table).

After each collision the pair rolls 2d6 on the Fouling Table. Double six always
fouls; otherwise the roll plus its modifiers fouls on 10 or more. Fouled ships
record each other in Ship.fouled_with, cannot move or turn, and drift together.

In the Unfouling Phase (6.0-6.2 and the Unfouling Table) a ship of a fouled pair
may roll 2d6 to break free: 10 or more unfouls, with +1 for cutting a rigging box.
"""

from pydantic import BaseModel, Field

from ..models.common import GamePhase
from ..models.events import EventLogEntry
from ..models.ship import Ship
from .collision import CollisionRecord
from .movement_parser import ParsedMovement, is_no_movement
from .rng import RNG

# Fouling Table: a total of this or more fouls.
FOULING_TOTAL = 10

# Unfouling Table: a total of this or more unfouls.
UNFOULING_TOTAL = 10


class FoulingResult(BaseModel):
    """Result of one Fouling Table roll for a colliding pair."""

    ship_ids: list[str] = Field(description="The two ships of the collision")
    dice: tuple[int, int] = Field(description="The two d6 rolled")
    modifiers: dict[str, int] = Field(
        default_factory=dict, description="Nonzero modifiers by name: 'stationary', 'speed'"
    )
    total: int = Field(description="Dice sum plus modifiers")
    natural_12: bool = Field(description="Both dice rolled 6, which always fouls")
    fouled: bool = Field(description="Whether the pair fouls")
    events: list[EventLogEntry] = Field(
        default_factory=list, description="Event log entries for the roll"
    )


def roll_fouling(
    record: CollisionRecord,
    ships: dict[str, Ship],
    plotted: dict[str, ParsedMovement],
    rng: RNG,
    turn: int,
) -> FoulingResult:
    """Roll on the Fouling Table for the pair of one collision.

    Modifiers: 'stationary' +1 for each ship of the pair that was stationary,
    and 'speed' +1 for each ship whose plotted forward hexes exceed 2.

    Args:
        record: The collision; its ship_ids are the pair
        ships: All ships, for their names
        plotted: Parsed plotted movement per ship id this turn; a ship with no
            entry had no order
        rng: Random number generator
        turn: Current turn number for event logging

    Returns:
        The roll, its modifiers and outcome, and a 'fouling_check' event.
    """
    orders = [plotted.get(ship_id) for ship_id in record.ship_ids]
    # A ship with no order (struck) is stationary.
    modifiers = {
        "stationary": sum(order is None or is_no_movement(order) for order in orders),
        "speed": sum(order is not None and order.total_forward_hexes > 2 for order in orders),
    }
    modifiers = {name: value for name, value in modifiers.items() if value}

    dice = rng.roll_2d6()
    total = sum(dice) + sum(modifiers.values())
    natural_12 = dice == (6, 6)
    fouled = natural_12 or total >= FOULING_TOTAL

    names = " and ".join(ships[ship_id].name for ship_id in record.ship_ids)
    modifier_text = "".join(f" {value:+d} {name}" for name, value in modifiers.items())
    outcome = "the ships foul!" if fouled else "the ships do not foul."
    if natural_12:
        outcome = "double six, the ships foul!"
    event = EventLogEntry(
        turn_number=turn,
        phase=GamePhase.MOVEMENT,
        event_type="fouling_check",
        summary=(
            f"Fouling check for {names}: rolled {dice[0]} and {dice[1]}{modifier_text}, "
            f"total {total}: {outcome}"
        ),
        metadata={
            "ship_ids": list(record.ship_ids),
            "dice": list(dice),
            "modifiers": modifiers,
            "total": total,
            "natural_12": natural_12,
            "fouled": fouled,
        },
    )

    return FoulingResult(
        ship_ids=list(record.ship_ids),
        dice=dice,
        modifiers=modifiers,
        total=total,
        natural_12=natural_12,
        fouled=fouled,
        events=[event],
    )


def apply_fouling(ships: dict[str, Ship], result: FoulingResult, turn: int) -> dict[str, Ship]:
    """Record a fouled pair on both ships.

    Each ship records the other with the turn of fouling. A pair that fouls again
    keeps its first turn. Does nothing when the roll did not foul.

    Returns:
        The ships with fouled_with updated; the input is not changed.
    """
    if not result.fouled:
        return ships

    updated = dict(ships)
    first, second = result.ship_ids
    for ship_id, other_id in ((first, second), (second, first)):
        ship = updated[ship_id]
        fouled_with = {other_id: turn} | ship.fouled_with
        updated[ship_id] = ship.model_copy(update={"fouled_with": fouled_with})
    return updated


class UnfoulingResult(BaseModel):
    """Result of one Unfouling Table roll by a ship of a fouled pair."""

    ship_id: str = Field(description="The ship that rolled")
    partner_ship_id: str = Field(description="The ship it is fouled with")
    dice: tuple[int, int] = Field(description="The two d6 rolled")
    modifiers: dict[str, int] = Field(
        default_factory=dict, description="Nonzero modifiers by name: 'cut_rigging'"
    )
    total: int = Field(description="Dice sum plus modifiers")
    unfouled: bool = Field(description="Whether the pair unfouls")
    events: list[EventLogEntry] = Field(
        default_factory=list, description="Event log entries for the roll"
    )


def roll_unfouling(
    ship_id: str,
    partner_ship_id: str,
    cut_rigging: bool,
    ships: dict[str, Ship],
    rng: RNG,
    turn: int,
) -> UnfoulingResult:
    """Roll on the Unfouling Table for a ship fouled with a partner.

    A total of 10 or more unfouls; double six has no special effect.

    Args:
        ship_id: The ship that rolls
        partner_ship_id: The ship it is fouled with
        cut_rigging: Whether the ship cut a rigging box for +1
        ships: All ships, for their names
        rng: Random number generator
        turn: Current turn number for event logging

    Returns:
        The roll and its outcome, with an 'unfouling_attempt' event and, on
        success, an 'unfouled' event.
    """
    modifiers = {"cut_rigging": 1} if cut_rigging else {}
    dice = rng.roll_2d6()
    total = sum(dice) + sum(modifiers.values())
    unfouled = total >= UNFOULING_TOTAL

    name = ships[ship_id].name
    partner_name = ships[partner_ship_id].name
    modifier_text = "".join(f" {value:+d} {key}" for key, value in modifiers.items())
    outcome = "the ships unfoul!" if unfouled else "the ships stay fouled."
    events = [
        EventLogEntry(
            turn_number=turn,
            phase=GamePhase.UNFOULING,
            event_type="unfouling_attempt",
            summary=(
                f"{name} tries to unfoul from {partner_name}: rolled {dice[0]} and "
                f"{dice[1]}{modifier_text}, total {total}: {outcome}"
            ),
            metadata={
                "ship_id": ship_id,
                "partner_ship_id": partner_ship_id,
                "dice": list(dice),
                "modifiers": modifiers,
                "total": total,
                "unfouled": unfouled,
            },
        )
    ]
    if unfouled:
        events.append(
            EventLogEntry(
                turn_number=turn,
                phase=GamePhase.UNFOULING,
                event_type="unfouled",
                summary=f"{name} and {partner_name} are no longer fouled",
                metadata={"ship_ids": [ship_id, partner_ship_id]},
            )
        )

    return UnfoulingResult(
        ship_id=ship_id,
        partner_ship_id=partner_ship_id,
        dice=dice,
        modifiers=modifiers,
        total=total,
        unfouled=unfouled,
        events=events,
    )


def apply_unfouling(ships: dict[str, Ship], result: UnfoulingResult) -> dict[str, Ship]:
    """Remove an unfouled pair from both ships' fouled_with.

    Does nothing when the roll did not unfoul.

    Returns:
        The ships with fouled_with updated; the input is not changed.
    """
    if not result.unfouled:
        return ships

    updated = dict(ships)
    pair = ((result.ship_id, result.partner_ship_id), (result.partner_ship_id, result.ship_id))
    for ship_id, other_id in pair:
        ship = updated[ship_id]
        fouled_with = {k: v for k, v in ship.fouled_with.items() if k != other_id}
        updated[ship_id] = ship.model_copy(update={"fouled_with": fouled_with})
    return updated


def fouled_groups(ships: dict[str, Ship]) -> list[set[str]]:
    """Connected groups of ships linked through fouled_with.

    Ships fouled with nobody are in no group. Groups are ordered by the first of
    their ships in the order of the ships dict.
    """
    groups: list[set[str]] = []
    seen: set[str] = set()
    for ship_id, ship in ships.items():
        if ship_id in seen or not ship.fouled:
            continue
        group: set[str] = set()
        pending = [ship_id]
        while pending:
            current = pending.pop()
            if current in group:
                continue
            group.add(current)
            pending.extend(ships[current].fouled_with)
        seen |= group
        groups.append(group)
    return groups

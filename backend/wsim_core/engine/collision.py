"""Collision detection and resolution for step-by-step ship movement.

Movement is retraced one step at a time (rules 8.3.1-8.3.3). After every ship
takes a step, ships that share a hex have collided. This module decides which
ship keeps the contested hex and which ships move back to where they were just
before the step.
"""

from itertools import combinations
from typing import Literal

from pydantic import BaseModel, Field

from ..models.hex import HexCoord
from ..models.ship import Ship
from .rng import RNG

CollisionRule = Literal["held", "bow_over_turning_stern", "die_roll"]

# Tied high rollers reroll at most this many times; then the first tied ship by id stays.
MAX_TIE_REROLLS = 10


class CollisionRecord(BaseModel):
    """One collision between a pair of ships at one movement step."""

    step: int = Field(ge=1, description="Movement step (from 1) at which the ships collided")
    hexes: list[HexCoord] = Field(description="Hexes the two ships shared, in (col, row) order")
    ship_ids: list[str] = Field(description="The two colliding ships, sorted")
    staying_ship_ids: list[str] = Field(description="Ships of the pair that kept their step")
    reverted_ship_ids: list[str] = Field(
        description="Ships of the pair moved back to their position before the step"
    )
    rule: CollisionRule = Field(description="Rule that decided the collision")
    rolls: dict[str, list[int]] = Field(
        default_factory=dict,
        description="Ship id to every d6 rolled, rerolls included; empty unless die_roll",
    )


def get_ship_hexes(ship: Ship) -> set[HexCoord]:
    """Get all hexes occupied by a ship (bow and stern).

    Args:
        ship: The ship

    Returns:
        Set of hex coordinates occupied by the ship
    """
    return {ship.bow_hex, ship.stern_hex}


def detect_hex_occupancy(ships: dict[str, Ship]) -> dict[HexCoord, list[str]]:
    """Build a map of which ships occupy which hexes.

    Args:
        ships: Dictionary of all ships by ship_id

    Returns:
        Dictionary mapping hex coordinates to list of ship IDs occupying that hex
    """
    hex_to_ships: dict[HexCoord, list[str]] = {}

    for ship_id, ship in ships.items():
        for hex_coord in get_ship_hexes(ship):
            if hex_coord not in hex_to_ships:
                hex_to_ships[hex_coord] = []
            hex_to_ships[hex_coord].append(ship_id)

    return hex_to_ships


def detect_collisions(
    ships_before: dict[str, Ship],
    ships_after: dict[str, Ship],
) -> list[tuple[HexCoord, list[str]]]:
    """Detect collisions by comparing ship positions before and after a movement step.

    A collision occurs when multiple ships occupy the same hex after movement.

    Args:
        ships_before: Ship positions before the movement step
        ships_after: Ship positions after the movement step

    Returns:
        List of (collision_hex, ship_ids) tuples for each collision detected
    """
    # Check occupancy after movement
    hex_occupancy = detect_hex_occupancy(ships_after)

    # Find hexes with multiple ships
    collisions: list[tuple[HexCoord, list[str]]] = []

    for hex_coord, ship_ids in hex_occupancy.items():
        if len(ship_ids) > 1:
            collisions.append((hex_coord, ship_ids))

    return collisions


def _hex_key(hex_coord: HexCoord) -> tuple[int, int]:
    return (hex_coord.col, hex_coord.row)


def roll_off(ship_ids: list[str], rng: RNG) -> tuple[str, dict[str, list[int]]]:
    """Each ship rolls 1d6 and the highest stays; tied high rollers reroll.

    Ships roll in id order. After MAX_TIE_REROLLS rerolls that still tie, the first
    tied ship in id order stays.

    Returns:
        The staying ship id and every roll of every ship.
    """
    contenders = sorted(ship_ids)
    rolls: dict[str, list[int]] = {ship_id: [] for ship_id in contenders}
    for _ in range(MAX_TIE_REROLLS + 1):
        for ship_id in contenders:
            rolls[ship_id].append(rng.roll_d6())
        high = max(rolls[ship_id][-1] for ship_id in contenders)
        contenders = [ship_id for ship_id in contenders if rolls[ship_id][-1] == high]
        if len(contenders) == 1:
            break
    return contenders[0], rolls


Outcome = tuple[CollisionRule, list[str], dict[str, list[int]]]


def _resolve_entry(
    hex_coord: HexCoord, group: list[str], ships: dict[str, Ship], turning: set[str], rng: RNG
) -> Outcome:
    """Decide a hex that no ship of the group held before the step (rules 2 and 3)."""
    bows = [s for s in group if ships[s].bow_hex == hex_coord]
    turning_sterns = [s for s in group if s in turning and ships[s].stern_hex == hex_coord]
    if len(bows) == 1 and len(turning_sterns) == len(group) - 1:
        return "bow_over_turning_stern", bows, {}
    winner, rolls = roll_off(group, rng)
    return "die_roll", [winner], rolls


def _resolve_pair(
    pair: list[str],
    contested: list[HexCoord],
    before: dict[str, Ship],
    ships: dict[str, Ship],
    turning: set[str],
    rng: RNG,
) -> Outcome:
    """Decide a collision of two ships (rule 1, else rules 2 and 3)."""
    holders = [s for s in pair if get_ship_hexes(before[s]) & set(contested)]
    if len(holders) == 2:
        return "held", [], {}  # head-on: each held one of the contested hexes
    if holders:
        return "held", holders, {}
    # Each step brings a ship into one new hex, so two ships that held none of
    # their shared hexes both entered the same single hex.
    return _resolve_entry(contested[0], pair, ships, turning, rng)


def _resolve_crowded_hex(
    hex_coord: HexCoord,
    group: list[str],
    before: dict[str, Ship],
    ships: dict[str, Ship],
    turning: set[str],
    rng: RNG,
) -> Outcome:
    """Decide a hex that three or more ships share."""
    holders = [s for s in group if hex_coord in get_ship_hexes(before[s])]
    if len(holders) == 1:
        return "held", holders, {}
    return _resolve_entry(hex_coord, group, ships, turning, rng)


def _overlapping_pairs(ships: dict[str, Ship]) -> list[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for ship_ids in detect_hex_occupancy(ships).values():
        pairs.update(combinations(sorted(ship_ids), 2))
    return sorted(pairs)


def resolve_step_collisions(
    step: int,
    before: dict[str, Ship],
    after: dict[str, Ship],
    turning: set[str],
    rng: RNG,
) -> tuple[dict[str, Ship], list[CollisionRecord]]:
    """Resolve every collision after all ships take one movement step.

    Pairs of overlapping ships are resolved in ship-id order, one record per pair:

    1. Held: a ship that held a contested hex before the step keeps it and the
       other reverts; if each held one of the contested hexes, both revert.
    2. Bow over turning stern: a bow entering the hex beats a stern that entered
       it in a turn.
    3. Die roll: the highest d6 stays (see roll_off).

    A hex shared by three or more ships is decided among all of them at once. A
    reverting ship goes back to its position from before the step; if that
    position overlaps a ship that entered it this step, that is a new collision.
    Resolution repeats until no two ships overlap.

    Args:
        step: The movement step number (from 1)
        before: All ships as they were before the step
        after: All ships after the step, before any collision is resolved
        turning: Ids of the ships whose step was a turn
        rng: Random number generator for die rolls

    Returns:
        The ships with collisions resolved, and the collision records in order.
    """
    ships = dict(after)
    records: list[CollisionRecord] = []

    while pairs := _overlapping_pairs(ships):
        for a, b in pairs:
            contested = sorted(get_ship_hexes(ships[a]) & get_ship_hexes(ships[b]), key=_hex_key)
            if not contested:
                continue  # an earlier revert in this pass separated them

            crowded = None
            for hex_coord in contested:
                occupants = sorted(s for s in ships if hex_coord in get_ship_hexes(ships[s]))
                if len(occupants) > 2:
                    crowded = (hex_coord, occupants)
                    break

            if crowded is None:
                group = [a, b]
                rule, staying, rolls = _resolve_pair(group, contested, before, ships, turning, rng)
                pair_hexes = {(a, b): contested}
            else:
                hex_coord, group = crowded
                rule, staying, rolls = _resolve_crowded_hex(
                    hex_coord, group, before, ships, turning, rng
                )
                pair_hexes = {
                    (x, y): sorted(get_ship_hexes(ships[x]) & get_ship_hexes(ships[y]), key=_hex_key)
                    for x, y in combinations(group, 2)
                }

            for (x, y), shared in pair_hexes.items():
                records.append(
                    CollisionRecord(
                        step=step,
                        hexes=shared,
                        ship_ids=[x, y],
                        staying_ship_ids=[s for s in (x, y) if s in staying],
                        reverted_ship_ids=[s for s in (x, y) if s not in staying],
                        rule=rule,
                        rolls={s: rolls[s] for s in (x, y) if s in rolls},
                    )
                )
            for ship_id in group:
                if ship_id not in staying:
                    ships[ship_id] = before[ship_id]

    return ships, records

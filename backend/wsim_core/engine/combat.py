"""Combat resolution engine with data-driven hit tables.

This module implements the WS&IM Basic Game gunnery rules:
- Loading the Hit Determination Table, its modifiers and Hit Tables 0-8
- Resolving a broadside: guns firing and range give a Hit Table, shifted by crew
  quality and the Initial Broadside; one die on that table gives the hits
- Applying the hits of a combat phase's broadsides when combat ends
"""

import json
from collections.abc import Mapping
from pathlib import Path

from ..models.common import AimPoint, Broadside, CrewQuality, GamePhase
from ..models.events import EventLogEntry
from ..models.game import BroadsideTable, HitResult, HitTableShift, PendingBroadside
from ..models.ship import Ship
from .arc import is_hex_in_broadside_arc, ship_range, side_facing
from .rng import RNG

CARRONADE_MAX_RANGE = 2
HULL_MAX_RANGE = 5
MAX_HIT_TABLE = 8


class HitTables:
    """The Basic Game gunnery tables, loaded from a JSON file."""

    def __init__(self, tables_file: Path | None = None):
        """Initialize hit tables.

        Args:
            tables_file: Path to hit tables JSON file. If None, uses default.
        """
        if tables_file is None:
            # Default to tables/hit_tables.json relative to this file
            tables_dir = Path(__file__).parent.parent / "tables"
            tables_file = tables_dir / "hit_tables.json"

        with open(tables_file) as f:
            self.data = json.load(f)

    @staticmethod
    def _row(rows: list[dict], guns_firing: int) -> dict:
        """The row of a table keyed by guns firing (min_guns to max_guns, null = no limit)."""
        for row in rows:
            if row["min_guns"] <= guns_firing and (
                row["max_guns"] is None or guns_firing <= row["max_guns"]
            ):
                return row
        raise ValueError(f"No table row for {guns_firing} guns firing")

    def base_table(self, guns_firing: int, distance: int, rake: bool) -> int:
        """Hit Table number from the Hit Determination Table (the raking number if rake)."""
        row = self._row(self.data["hit_determination"], guns_firing)
        for column, bounds in enumerate(self.data["range_columns"]):
            if bounds["min_range"] <= distance <= bounds["max_range"]:
                return row["raking" if rake else "plain"][column]
        raise ValueError(f"No Hit Determination Table column for range {distance}")

    def crew_quality_shift(self, guns_firing: int, crew_quality: CrewQuality) -> int:
        """Hit Table shift for the firing ship's crew quality."""
        return self._row(self.data["modifiers"], guns_firing)[crew_quality.value]

    def initial_broadside_shift(self, guns_firing: int) -> int:
        """Hit Table shift for a broadside's first firing."""
        return self._row(self.data["modifiers"], guns_firing)["initial_broadside"]

    def hits(self, table: int, aim: AimPoint, die_roll: int) -> dict[str, int]:
        """Hits {hull, rigging, crew, guns} for a die roll on a Hit Table, hull or rigging."""
        return dict(self.data["hit_tables"][str(table)][aim.value][str(die_roll)])


def broadside_guns(ship: Ship, broadside: Broadside) -> int:
    """All undamaged guns of a broadside: long guns and carronades."""
    if broadside == Broadside.L:
        return ship.guns_L + ship.carronades_L
    return ship.guns_R + ship.carronades_R


def guns_firing(ship: Ship, broadside: Broadside, distance: int) -> int:
    """Undamaged long guns of the broadside, plus its carronades at range 1 or 2."""
    if distance <= CARRONADE_MAX_RANGE:
        return broadside_guns(ship, broadside)
    return ship.guns_L if broadside == Broadside.L else ship.guns_R


def can_reach(firing_ship: Ship, target_ship: Ship, broadside: Broadside) -> bool:
    """Whether any gun of the broadside can fire at the target's range."""
    return guns_firing(firing_ship, broadside, ship_range(firing_ship, target_ship)) > 0


def reach_refusal(firing_ship: Ship, target_ship: Ship, broadside: Broadside) -> str | None:
    """Why no gun of the broadside can fire at a legal target, or None if one can."""
    if can_reach(firing_ship, target_ship, broadside):
        return None
    return (
        f"No guns can fire at range {ship_range(firing_ship, target_ship)}: "
        f"carronades fire only at range {CARRONADE_MAX_RANGE} or less"
    )


def fire_refusal(
    firing_ship: Ship, target_ship: Ship, broadside: Broadside, aim: AimPoint
) -> str | None:
    """Why a broadside may not fire at a legal target with this aim, or None if it may."""
    if aim == AimPoint.HULL and ship_range(firing_ship, target_ship) > HULL_MAX_RANGE:
        return f"Beyond range {HULL_MAX_RANGE} a broadside may only fire at rigging"
    return reach_refusal(firing_ship, target_ship, broadside)


def target_arcs_holding(target_ship: Ship, firing_ship: Ship) -> list[Broadside]:
    """The target's broadsides whose arc holds a hex of the firing ship."""
    return [
        side
        for side in (Broadside.L, Broadside.R)
        if any(
            is_hex_in_broadside_arc(target_ship, hex_coord, side)
            for hex_coord in (firing_ship.bow_hex, firing_ship.stern_hex)
        )
    ]


def is_rake(firing_ship: Ship, target_ship: Ship) -> bool:
    """A rake: no hex of the firing ship lies in either of the target's broadside arcs.

    The target is already in the firing broadside's arc (it is a legal target).
    """
    return not target_arcs_holding(target_ship, firing_ship)


def gun_hit_broadside(target_ship: Ship, firing_ship: Ship) -> Broadside:
    """The target broadside that loses the gun hits of a broadside from firing_ship.

    The broadside whose arc holds the firing ship; else the side the firing ship lies
    on; dead ahead or astern, the broadside with more guns left (L on a tie).
    """
    in_arc = target_arcs_holding(target_ship, firing_ship)
    if len(in_arc) == 1:
        return in_arc[0]
    side = side_facing(target_ship, firing_ship)
    if side is not None:
        return side
    if broadside_guns(target_ship, Broadside.R) > broadside_guns(target_ship, Broadside.L):
        return Broadside.R
    return Broadside.L


def broadside_table(
    firing_ship: Ship, target_ship: Ship, broadside: Broadside, hit_tables: HitTables
) -> BroadsideTable:
    """The Hit Table a broadside would roll on, from the Hit Determination Table.

    Guns firing and range give the base Hit Table (the raking number for a rake that
    is not the Initial Broadside). Crew quality and the Initial Broadside shift it.
    Below 0 is a miss (final_table None); above 8 uses Table 8.

    Args:
        firing_ship: Ship doing the firing
        target_ship: Target ship (a legal target of this broadside)
        broadside: Which broadside (L or R)
        hit_tables: Hit tables instance

    Returns:
        BroadsideTable with the range, guns, rake, Initial Broadside and table numbers
    """
    distance = ship_range(firing_ship, target_ship)
    guns = guns_firing(firing_ship, broadside, distance)
    rake = is_rake(firing_ship, target_ship)
    initial = not (firing_ship.fired_L if broadside == Broadside.L else firing_ship.fired_R)
    base = hit_tables.base_table(guns, distance, rake=rake and not initial)

    shifts = [
        HitTableShift(
            label=firing_ship.crew_quality.value.capitalize(),
            value=hit_tables.crew_quality_shift(guns, firing_ship.crew_quality),
        )
    ]
    if initial:
        shifts.append(
            HitTableShift(label="Initial broadside", value=hit_tables.initial_broadside_shift(guns))
        )
    shifts = [shift for shift in shifts if shift.value]
    number = base + sum(shift.value for shift in shifts)

    return BroadsideTable(
        guns_firing=guns,
        range=distance,
        rake=rake,
        initial=initial,
        base_table=base,
        shifts=shifts,
        final_table=min(number, MAX_HIT_TABLE) if number >= 0 else None,
    )


def resolve_broadside_fire(
    firing_ship: Ship,
    target_ship: Ship,
    broadside: Broadside,
    aim: AimPoint,
    rng: RNG,
    hit_tables: HitTables,
) -> HitResult:
    """Resolve a broadside firing on the Hit Determination Table and Hit Tables 0-8.

    The Hit Table comes from broadside_table. A miss rolls no die; otherwise one die
    on that table's hull or rigging column gives the hits.

    Args:
        firing_ship: Ship doing the firing
        target_ship: Target ship (a legal target of this broadside)
        broadside: Which broadside (L or R)
        aim: Hull or rigging
        rng: Random number generator
        hit_tables: Hit tables instance

    Returns:
        HitResult with the table used and the hits rolled
    """
    table = broadside_table(firing_ship, target_ship, broadside, hit_tables)

    die_roll: int | None = None
    hits = {"hull": 0, "rigging": 0, "crew": 0, "guns": 0}
    if table.final_table is not None:
        die_roll = rng.roll_d6()
        hits = hit_tables.hits(table.final_table, aim, die_roll)

    return HitResult(
        **table.model_dump(),
        die_roll=die_roll,
        hull_hits=hits["hull"],
        rigging_hits=hits["rigging"],
        crew_hits=hits["crew"],
        gun_hits=hits["guns"],
        gun_broadside=gun_hit_broadside(target_ship, firing_ship),
    )


def broadside_fire_summary(
    firing_name: str, broadside: Broadside, target_name: str, result: HitResult
) -> str:
    """Describe a broadside: the guns, range, Hit Table and what the roll gave.

    For example 'HMS Swift fired L broadside at Vengeur: 10 guns at range 3, Table 2
    (base 1, Crack +1), rolled 4: Hull -1, Guns -1'.
    """
    number = result.base_table + sum(shift.value for shift in result.shifts)
    table_parts = [f"base {result.base_table}"]
    table_parts += [f"{shift.label} {shift.value:+d}" for shift in result.shifts]
    if number > MAX_HIT_TABLE:
        table_parts.append(f"capped at {MAX_HIT_TABLE}")
    summary = (
        f"{firing_name} fired {broadside.value} broadside at {target_name}: "
        f"{result.guns_firing} guns at range {result.range}"
        f"{', raking' if result.rake else ''}, "
        f"Table {min(number, MAX_HIT_TABLE)} ({', '.join(table_parts)})"
    )
    if result.die_roll is None:
        return f"{summary}: automatic miss"
    losses = format_losses(
        result.hull_hits, result.rigging_hits, result.crew_hits, result.gun_hits, "no effect"
    )
    return f"{summary}, rolled {result.die_roll}: {losses}"


def can_fire_broadside(ship: Ship, broadside: Broadside) -> bool:
    """Check if a ship can fire a broadside.

    Args:
        ship: Ship to check
        broadside: Which broadside

    Returns:
        True if broadside can fire
    """
    # Ship must not have struck or left the battle
    if not ship.in_battle:
        return False

    # Broadside must be loaded
    from ..models.common import LoadState

    load_state = ship.load_L if broadside == Broadside.L else ship.load_R
    if load_state == LoadState.EMPTY:
        return False

    # Must have at least one long gun or carronade on that side
    return broadside_guns(ship, broadside) > 0


def get_legal_targets(
    firing_ship: Ship,
    all_ships: dict[str, Ship],
    broadside: Broadside,
    max_range: int = 10,
    *,
    map_width: int | None = None,
    map_height: int | None = None,
) -> list[Ship]:
    """Get legal targets for a broadside firing using the closest-target rule.

    The closest-target rule states that a ship must fire at the closest enemy ship
    in its broadside arc. This prevents firing at distant targets when closer enemies
    are present.

    Args:
        firing_ship: Ship doing the firing
        all_ships: Dictionary of all ships in the game (by ID)
        broadside: Which broadside (L or R) to check
        max_range: Maximum range in hexes (default 10), measured like the arc
        map_width: If given, the arc is clipped to this many columns
        map_height: If given, the arc is clipped to this many rows

    Returns:
        List of legal target ships (empty if no valid targets, or single ship if
        closest-target rule applies, or multiple ships if tied for closest)
    """
    from .arc import get_broadside_arc_hexes
    from .targeting import closest_target_distance

    # Get all hexes in the broadside arc
    arc_hexes = get_broadside_arc_hexes(
        firing_ship, broadside, max_range, map_width=map_width, map_height=map_height
    )

    # Find all enemy ships in arc (that are not struck)
    enemy_ships_in_arc: list[tuple[Ship, int]] = []

    for ship in all_ships.values():
        # Skip self
        if ship.id == firing_ship.id:
            continue

        # Skip friendly ships (same side)
        if ship.side == firing_ship.side:
            continue

        # Skip ships that struck or escaped (can't be targeted)
        if not ship.in_battle:
            continue

        # Check if ship's bow or stern is in arc; the arc already limits the range
        if ship.bow_hex in arc_hexes or ship.stern_hex in arc_hexes:
            enemy_ships_in_arc.append((ship, closest_target_distance(firing_ship, ship)))

    # If no enemies in arc, return empty list
    if not enemy_ships_in_arc:
        return []

    # Apply closest-target rule: must fire at closest enemy
    min_distance = min(distance for _, distance in enemy_ships_in_arc)
    closest_ships = [ship for ship, distance in enemy_ships_in_arc if distance == min_distance]

    return closest_ships


def _remove_guns(ship: Ship, broadside: Broadside, count: int) -> None:
    """Remove guns from a broadside, long guns before carronades, in place.

    When the broadside has none left, each further gun comes off the other broadside.
    Nothing goes below 0.
    """
    other = Broadside.R if broadside == Broadside.L else Broadside.L
    for side in (broadside, other):
        for field in (f"guns_{side.value}", f"carronades_{side.value}"):
            removed = min(count, getattr(ship, field))
            setattr(ship, field, getattr(ship, field) - removed)
            count -= removed


def apply_summed_damage(
    ship: Ship,
    hull_hits: int,
    rigging_hits: int,
    crew_hits: int,
    gun_hits: Mapping[Broadside, int],
) -> None:
    """Apply hull, rigging, crew and gun hits to a ship in place.

    Each track stops at 0. The gun hits on each broadside remove its long guns, then
    its carronades, then spill to the other broadside. The ship strikes when its hull
    reaches 0.

    Args:
        ship: Target ship to damage (modified in place)
        hull_hits: Hits on the hull
        rigging_hits: Hits on the rigging
        crew_hits: Hits on the crew
        gun_hits: Gun hits by the broadside they land on
    """
    ship.hull = max(0, ship.hull - hull_hits)
    ship.rigging = max(0, ship.rigging - rigging_hits)
    ship.crew = max(0, ship.crew - crew_hits)
    for broadside, count in gun_hits.items():
        _remove_guns(ship, broadside, count)

    # Check if ship should strike (hull reaches 0)
    if ship.hull <= 0:
        ship.struck = True


def format_losses(
    hull: int, rigging: int, crew: int, guns: int, none_text: str = "no damage"
) -> str:
    """Describe losses as 'Hull -2, Crew -2', leaving out zeros; none_text if all are zero."""
    losses = {"Hull": hull, "Rigging": rigging, "Crew": crew, "Guns": guns}
    return ", ".join(f"{name} -{lost}" for name, lost in losses.items() if lost) or none_text


def apply_pending_broadsides(
    ships: dict[str, Ship], pending: list[PendingBroadside], turn: int
) -> tuple[dict[str, Ship], list[EventLogEntry]]:
    """Apply the damage of every broadside fired this combat phase.

    For each target, the hull, rigging and crew hits are summed, the gun hits are
    summed by the target broadside they land on, and all are applied once with
    apply_summed_damage. Each target that lost anything gets one
    damage_applied event, in the order the targets were first fired at.

    Args:
        ships: All ships by ID (not modified)
        pending: Broadsides fired this phase, in firing order
        turn: Current turn number

    Returns:
        The updated ships and the damage_applied events
    """
    updated = dict(ships)
    shots_by_target: dict[str, list[PendingBroadside]] = {}
    for shot in pending:
        shots_by_target.setdefault(shot.target_ship_id, []).append(shot)

    events: list[EventLogEntry] = []
    for target_id, shots in shots_by_target.items():
        before = ships[target_id]
        target = before.model_copy()
        gun_hits = {
            side: sum(s.gun_hits for s in shots if s.gun_broadside == side)
            for side in (Broadside.L, Broadside.R)
        }
        apply_summed_damage(
            target,
            hull_hits=sum(s.hull_hits for s in shots),
            rigging_hits=sum(s.rigging_hits for s in shots),
            crew_hits=sum(s.crew_hits for s in shots),
            gun_hits=gun_hits,
        )
        updated[target_id] = target

        hull_lost = before.hull - target.hull
        rigging_lost = before.rigging - target.rigging
        crew_lost = before.crew - target.crew
        guns_lost = sum(
            broadside_guns(before, side) - broadside_guns(target, side)
            for side in (Broadside.L, Broadside.R)
        )
        if not (hull_lost or rigging_lost or crew_lost or guns_lost):
            continue

        firing_ship_ids = list(dict.fromkeys(s.firing_ship_id for s in shots))
        firer_names = ", ".join(ships[ship_id].name for ship_id in firing_ship_ids)
        loss_text = format_losses(hull_lost, rigging_lost, crew_lost, guns_lost)
        summary = f"{target.name} takes {loss_text} (from {firer_names})"
        if target.struck and not before.struck:
            summary += f"; {target.name} strikes her colours"
        events.append(
            EventLogEntry(
                turn_number=turn,
                phase=GamePhase.COMBAT,
                event_type="damage_applied",
                summary=summary,
                metadata={
                    "target_ship_id": target.id,
                    "target_ship_name": target.name,
                    "hull_lost": hull_lost,
                    "rigging_lost": rigging_lost,
                    "crew_lost": crew_lost,
                    "guns_lost": guns_lost,
                    "firing_ship_ids": firing_ship_ids,
                    "target_state_after": {
                        "hull": target.hull,
                        "rigging": target.rigging,
                        "crew": target.crew,
                        "guns_L": target.guns_L,
                        "guns_R": target.guns_R,
                        "struck": target.struck,
                    },
                },
            )
        )

    return updated, events

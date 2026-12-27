"""Tests for collision detection and resolution."""

import pytest

from wsim_core.engine import (
    detect_collisions,
    detect_hex_occupancy,
    get_ship_hexes,
)
from wsim_core.models.common import Facing, LoadState, Side
from wsim_core.models.hex import HexCoord
from wsim_core.models.ship import Ship

# ============================================================================
# Test Fixtures
# ============================================================================


@pytest.fixture
def ship_p1_at_10_10() -> Ship:
    """Create P1 ship at position (10,10) facing north."""
    return Ship(
        id="p1_ship_1",
        name="HMS Test",
        side=Side.P1,
        bow_hex=HexCoord(col=10, row=10),
        stern_hex=HexCoord(col=10, row=11),
        facing=Facing.N,
        battle_sail_speed=4,
        guns_L=10,
        guns_R=10,
        hull=12,
        rigging=10,
        crew=10,
        marines=2,
        load_L=LoadState.ROUNDSHOT,
        load_R=LoadState.ROUNDSHOT,
    )


@pytest.fixture
def ship_p2_at_12_10() -> Ship:
    """Create P2 ship at position (12,10) facing west."""
    return Ship(
        id="p2_ship_1",
        name="FS Vengeur",
        side=Side.P2,
        bow_hex=HexCoord(col=12, row=10),
        stern_hex=HexCoord(col=13, row=10),
        facing=Facing.NW,
        battle_sail_speed=4,
        guns_L=10,
        guns_R=10,
        hull=12,
        rigging=10,
        crew=10,
        marines=2,
        load_L=LoadState.ROUNDSHOT,
        load_R=LoadState.ROUNDSHOT,
    )


# ============================================================================
# Hex Occupancy Tests
# ============================================================================


def test_get_ship_hexes(ship_p1_at_10_10: Ship):
    """Test getting hexes occupied by a ship."""
    hexes = get_ship_hexes(ship_p1_at_10_10)
    assert len(hexes) == 2
    assert HexCoord(col=10, row=10) in hexes  # bow
    assert HexCoord(col=10, row=11) in hexes  # stern


def test_detect_hex_occupancy_no_collision(ship_p1_at_10_10: Ship, ship_p2_at_12_10: Ship):
    """Test detecting hex occupancy when ships don't collide."""
    ships = {"p1_ship_1": ship_p1_at_10_10, "p2_ship_1": ship_p2_at_12_10}

    occupancy = detect_hex_occupancy(ships)

    # Each hex should have exactly one ship
    assert HexCoord(col=10, row=10) in occupancy
    assert len(occupancy[HexCoord(col=10, row=10)]) == 1
    assert occupancy[HexCoord(col=10, row=10)][0] == "p1_ship_1"

    assert HexCoord(col=12, row=10) in occupancy
    assert len(occupancy[HexCoord(col=12, row=10)]) == 1
    assert occupancy[HexCoord(col=12, row=10)][0] == "p2_ship_1"


def test_detect_hex_occupancy_with_collision(ship_p1_at_10_10: Ship):
    """Test detecting hex occupancy when two ships occupy same hex."""
    # Create second ship at same position
    ship_p2_same_pos = ship_p1_at_10_10.model_copy(deep=True)
    ship_p2_same_pos = ship_p2_same_pos.model_copy(update={"id": "p2_ship_1", "side": Side.P2})

    ships = {"p1_ship_1": ship_p1_at_10_10, "p2_ship_1": ship_p2_same_pos}

    occupancy = detect_hex_occupancy(ships)

    # Bow hex should have both ships
    assert HexCoord(col=10, row=10) in occupancy
    assert len(occupancy[HexCoord(col=10, row=10)]) == 2
    assert set(occupancy[HexCoord(col=10, row=10)]) == {"p1_ship_1", "p2_ship_1"}


# ============================================================================
# Collision Detection Tests
# ============================================================================


def test_detect_collisions_no_collision(ship_p1_at_10_10: Ship, ship_p2_at_12_10: Ship):
    """Test collision detection when ships don't collide."""
    ships_before = {"p1_ship_1": ship_p1_at_10_10, "p2_ship_1": ship_p2_at_12_10}
    ships_after = ships_before  # No movement

    collisions = detect_collisions(ships_before, ships_after)

    assert len(collisions) == 0


def test_detect_collisions_bow_collision(ship_p1_at_10_10: Ship, ship_p2_at_12_10: Ship):
    """Test detecting collision when two ships end up in same hex (bow collision)."""
    ships_before = {"p1_ship_1": ship_p1_at_10_10, "p2_ship_1": ship_p2_at_12_10}

    # Move P2 ship to collide with P1 ship's bow
    ship_p2_moved = ship_p2_at_12_10.model_copy(
        update={
            "bow_hex": HexCoord(col=10, row=10),  # Same as P1's bow
            "stern_hex": HexCoord(col=11, row=10),
        }
    )
    ships_after = {"p1_ship_1": ship_p1_at_10_10, "p2_ship_1": ship_p2_moved}

    collisions = detect_collisions(ships_before, ships_after)

    assert len(collisions) == 1
    collision_hex, ship_ids = collisions[0]
    assert collision_hex == HexCoord(col=10, row=10)
    assert set(ship_ids) == {"p1_ship_1", "p2_ship_1"}


def test_detect_collisions_stern_collision(ship_p1_at_10_10: Ship, ship_p2_at_12_10: Ship):
    """Test detecting collision when ship moves into another's stern."""
    ships_before = {"p1_ship_1": ship_p1_at_10_10, "p2_ship_1": ship_p2_at_12_10}

    # Move P2 ship to collide with P1 ship's stern
    ship_p2_moved = ship_p2_at_12_10.model_copy(
        update={
            "bow_hex": HexCoord(col=10, row=11),  # Same as P1's stern
            "stern_hex": HexCoord(col=11, row=11),
        }
    )
    ships_after = {"p1_ship_1": ship_p1_at_10_10, "p2_ship_1": ship_p2_moved}

    collisions = detect_collisions(ships_before, ships_after)

    assert len(collisions) == 1
    collision_hex, ship_ids = collisions[0]
    assert collision_hex == HexCoord(col=10, row=11)
    assert set(ship_ids) == {"p1_ship_1", "p2_ship_1"}


def test_detect_collisions_multiple_ships_same_hex():
    """Test detecting collision with three ships in same hex."""
    ship1 = Ship(
        id="ship_1",
        name="Ship 1",
        side=Side.P1,
        bow_hex=HexCoord(col=10, row=10),
        stern_hex=HexCoord(col=10, row=11),
        facing=Facing.N,
        battle_sail_speed=4,
        guns_L=10,
        guns_R=10,
        hull=12,
        rigging=10,
        crew=10,
        marines=2,
        load_L=LoadState.ROUNDSHOT,
        load_R=LoadState.ROUNDSHOT,
    )

    ship2 = ship1.model_copy(deep=True, update={"id": "ship_2", "name": "Ship 2"})
    ship3 = ship1.model_copy(deep=True, update={"id": "ship_3", "name": "Ship 3"})

    ships_before = {"ship_1": ship1, "ship_2": ship2, "ship_3": ship3}
    ships_after = ships_before

    collisions = detect_collisions(ships_before, ships_after)

    assert len(collisions) >= 1  # At least one collision at bow hex
    # Find collision at bow hex
    bow_collision = next(c for c in collisions if c[0] == HexCoord(col=10, row=10))
    assert len(bow_collision[1]) == 3  # All three ships

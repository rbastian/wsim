"""Tests for the six flat-top hex directions (odd-q offset grid)."""

from pathlib import Path

import pytest

from wsim_core.engine.arc import hex_distance
from wsim_core.engine.collision import get_ship_hexes
from wsim_core.engine.drift import apply_drift
from wsim_core.engine.movement_executor import (
    calculate_stern_from_bow,
    execute_ship_forward_movement,
    execute_simultaneous_movement,
    get_adjacent_hex,
    opposite_facing,
    turn_left,
    turn_right,
)
from wsim_core.engine.movement_parser import parse_movement
from wsim_core.engine.targeting import get_ships_in_arc
from wsim_core.models.common import Broadside, Facing, LoadState, Side, WindDirection
from wsim_core.models.hex import HexCoord
from wsim_core.models.ship import Ship
from wsim_core.serialization.scenario_loader import (
    initialize_game_from_scenario,
    load_scenario_from_file,
)

SIX = ["N", "NE", "SE", "S", "SW", "NW"]
SCENARIOS_DIR = Path(__file__).parent.parent.parent / "scenarios"


def make_ship(bow: HexCoord, facing: Facing, turns_without_bow_advance: int = 0) -> Ship:
    return Ship(
        id="s1",
        name="Test Ship",
        side=Side.P1,
        bow_hex=bow,
        stern_hex=calculate_stern_from_bow(bow, facing),
        facing=facing,
        battle_sail_speed=4,
        guns_L=10,
        guns_R=10,
        hull=12,
        rigging=10,
        crew=10,
        marines=2,
        load_L=LoadState.ROUNDSHOT,
        load_R=LoadState.ROUNDSHOT,
        turns_without_bow_advance=turns_without_bow_advance,
    )


def test_facing_and_wind_have_exactly_six_directions():
    assert [f.value for f in Facing] == SIX
    assert [w.value for w in WindDirection] == SIX


@pytest.mark.parametrize("facing", list(Facing))
@pytest.mark.parametrize("col", [10, 11])
def test_adjacent_hex_is_distance_one_and_reversible(facing: Facing, col: int):
    start = HexCoord(col=col, row=10)
    neighbour = get_adjacent_hex(start, facing)
    assert hex_distance(start, neighbour) == 1
    assert get_adjacent_hex(neighbour, opposite_facing(facing)) == start


def test_opposite_pairs():
    assert opposite_facing(Facing.N) == Facing.S
    assert opposite_facing(Facing.NE) == Facing.SW
    assert opposite_facing(Facing.SE) == Facing.NW
    assert opposite_facing(Facing.S) == Facing.N
    assert opposite_facing(Facing.SW) == Facing.NE
    assert opposite_facing(Facing.NW) == Facing.SE


@pytest.mark.parametrize("col", [10, 11])
def test_six_directions_are_all_distinct_neighbours(col: int):
    start = HexCoord(col=col, row=10)
    assert len({get_adjacent_hex(start, f) for f in Facing}) == 6


@pytest.mark.parametrize("facing", list(Facing))
def test_six_left_turns_return_to_start(facing: Facing):
    current = facing
    for _ in range(6):
        current = turn_left(current)
    assert current == facing


@pytest.mark.parametrize("facing", list(Facing))
def test_turn_left_then_right_is_identity(facing: Facing):
    assert turn_right(turn_left(facing)) == facing
    assert turn_left(turn_right(facing)) == facing


def test_turn_left_cycle_order():
    order = [Facing.N, Facing.NW, Facing.SW, Facing.S, Facing.SE, Facing.NE]
    for i, facing in enumerate(order):
        assert turn_left(facing) == order[(i + 1) % 6]


@pytest.mark.parametrize("facing", list(Facing))
@pytest.mark.parametrize("col", [10, 11])
@pytest.mark.parametrize("distance", [1, 2, 3, 4])
def test_forward_movement_keeps_stern_on_axis(facing: Facing, col: int, distance: int):
    ship = make_ship(HexCoord(col=col, row=10), facing)
    moved = execute_ship_forward_movement(ship, distance, 40, 40)
    assert moved.stern_hex == calculate_stern_from_bow(moved.bow_hex, facing)
    assert hex_distance(ship.bow_hex, moved.bow_hex) == distance


def test_drift_keeps_stern_on_axis_vengeur_case():
    """Bow and stern on columns of different parity: stern must follow the bow's axis.

    Vengeur faced SW with bow (16,10) after the order L, then drifted.
    """
    ship = make_ship(HexCoord(col=16, row=10), Facing.SW, turns_without_bow_advance=2)
    assert ship.bow_hex.col % 2 != ship.stern_hex.col % 2

    for wind in WindDirection:
        updated, result = apply_drift({"s1": ship}, wind, 40, 40, 1)
        drifted = updated["s1"]
        assert drifted.bow_hex != ship.bow_hex
        assert drifted.stern_hex == calculate_stern_from_bow(drifted.bow_hex, Facing.SW)
        assert result.drifted_ships["s1"] == (drifted.bow_hex, drifted.stern_hex)


def test_drift_moves_bow_one_hex_downwind():
    ship = make_ship(HexCoord(col=11, row=10), Facing.N, turns_without_bow_advance=2)
    updated, _ = apply_drift({"s1": ship}, WindDirection.SW, 40, 40, 1)
    assert updated["s1"].bow_hex == get_adjacent_hex(ship.bow_hex, Facing.NE)


@pytest.mark.parametrize("wind", [WindDirection.NE, WindDirection.SE])
def test_drift_off_west_edge_escapes(wind: WindDirection):
    """A drift to a negative column takes the ship off the map, not an exception."""
    ship = make_ship(HexCoord(col=0, row=10), Facing.N, turns_without_bow_advance=2)
    updated, result = apply_drift({"s1": ship}, wind, 40, 40, 1)
    assert updated["s1"].escaped
    assert (updated["s1"].bow_hex, updated["s1"].stern_hex) == (ship.bow_hex, ship.stern_hex)
    assert result.drifted_ships == {}
    assert result.events[0].event_type == "ship_escaped"


@pytest.mark.parametrize("facing", [Facing.NE, Facing.SE])
def test_drift_escapes_when_stern_would_leave_map(facing: Facing):
    """The bow stays on the map but the stern behind it would land on column -1."""
    ship = make_ship(HexCoord(col=1, row=10), facing, turns_without_bow_advance=2)
    updated, result = apply_drift({"s1": ship}, WindDirection.NE, 40, 40, 1)
    assert updated["s1"].escaped
    assert result.events[0].event_type == "ship_escaped"


def test_frigate_duel_ships_meet_for_battle_within_three_turns():
    """With both ships ordered 4, they come within 6 hexes and broadside range by turn 3.

    The engine moves a "4" order in one jump, so the distance is measured after each turn.
    """
    scenario = load_scenario_from_file(SCENARIOS_DIR / "mvp_frigate_duel_v1.json")
    game = initialize_game_from_scenario(scenario, "duel")
    ships = game.ships
    orders = {ship_id: parse_movement("4") for ship_id in ships}

    after_each_turn = []
    for _ in range(3):
        # Raises MovementExecutionError if a ship would leave the map
        ships, _ = execute_simultaneous_movement(ships, orders, game.map_width, game.map_height)
        p1, p2 = ships.values()
        assert not get_ship_hexes(p1) & get_ship_hexes(p2), "ships collided"
        after_each_turn.append((hex_distance(p1.bow_hex, p2.bow_hex), p1, p2))

    closest = min(distance for distance, _, _ in after_each_turn)
    assert closest <= 6

    def in_a_broadside(firer: Ship, target: Ship) -> bool:
        return any(
            in_arc.ship.id == target.id
            for side in Broadside
            for in_arc in get_ships_in_arc(firer, [firer, target], side)
        )

    # Turns 2 and 3 can tie for closest; at least one of them must be a firing position
    assert any(
        in_a_broadside(p1, p2) and in_a_broadside(p2, p1)
        for distance, p1, p2 in after_each_turn
        if distance == closest
    )

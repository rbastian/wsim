"""Tests for the wind attitude rules (rulebook 7.1.4-7.1.17, basic game)."""

import pytest

from wsim_core.engine.movement_parser import MovementParseError, parse_movement
from wsim_core.engine.wind import (
    attitude_allowance,
    validate_movement_against_wind,
    wind_attitude,
)
from wsim_core.models.common import Facing, LoadState, Side, WindDirection
from wsim_core.models.hex import HexCoord
from wsim_core.models.ship import Ship


def make_ship(facing: Facing, speed: int = 4) -> Ship:
    """Create a ship with the given facing and battle sail speed."""
    return Ship(
        id="ship_1",
        name="Test Ship",
        side=Side.P1,
        bow_hex=HexCoord(col=10, row=10),
        stern_hex=HexCoord(col=10, row=11),
        facing=facing,
        battle_sail_speed=speed,
        guns_L=10,
        guns_R=10,
        hull=12,
        rigging=10,
        crew=10,
        marines=2,
        load_L=LoadState.ROUNDSHOT,
        load_R=LoadState.ROUNDSHOT,
    )


def check(notation: str, facing: Facing, speed: int = 4, wind=WindDirection.N) -> None:
    """Apply the wind check to an order for a ship in the given facing."""
    validate_movement_against_wind(parse_movement(notation), make_ship(facing, speed), wind)


# wind_attitude and attitude_allowance (criterion 1)


def test_wind_attitude_for_all_six_facings():
    """Wind from N: dead ahead D, 60 degrees off the bow C, 120 degrees A, astern B."""
    expected = {
        Facing.N: "D",
        Facing.NE: "C",
        Facing.SE: "A",
        Facing.S: "B",
        Facing.SW: "A",
        Facing.NW: "C",
    }
    for facing, attitude in expected.items():
        assert wind_attitude(facing, WindDirection.N) == attitude, facing


def test_wind_attitude_wraps_around():
    """Steps are counted the short way round the six directions."""
    assert wind_attitude(Facing.NW, WindDirection.NE) == "A"
    assert wind_attitude(Facing.NE, WindDirection.NW) == "A"
    assert wind_attitude(Facing.SE, WindDirection.NW) == "B"


@pytest.mark.parametrize(
    ("speed", "expected"),
    [(4, {"A": 4, "B": 3, "C": 1, "D": 0}), (3, {"A": 3, "B": 2, "C": 1, "D": 0})],
)
def test_attitude_allowance(speed, expected):
    for attitude, allowance in expected.items():
        assert attitude_allowance(attitude, speed) == allowance


def test_attitude_allowance_never_below_zero():
    assert attitude_allowance("B", 1) == 0


# Reason texts (criterion 2)


def test_too_many_factors_for_start_attitude():
    with pytest.raises(MovementParseError) as exc:
        check("5", Facing.SE)
    assert str(exc.value) == "Test Ship: Attitude A allows 4 movement factors; this order uses 5"


def test_turns_count_as_factors():
    with pytest.raises(MovementParseError) as exc:
        check("L1R2", Facing.SE)
    assert str(exc.value) == "Test Ship: Attitude A allows 4 movement factors; this order uses 5"


def test_two_turns_without_a_move_between():
    with pytest.raises(MovementParseError) as exc:
        check("LL1", Facing.SE)
    assert str(exc.value) == "Test Ship: One turn per hex: move at least one hex between turns"


def test_two_turns_after_a_move():
    with pytest.raises(MovementParseError) as exc:
        check("1LR", Facing.SE)
    assert str(exc.value) == "Test Ship: One turn per hex: move at least one hex between turns"


def test_stretch_over_its_attitude_limit():
    """Turning from A into C leaves 3 factors, but C allows 1 hex in a stretch."""
    with pytest.raises(MovementParseError) as exc:
        check("L2", Facing.SE)
    assert str(exc.value) == "Test Ship: Attitude C allows 1 hexes in a straight stretch"


def test_consecutive_digits_form_one_stretch():
    with pytest.raises(MovementParseError) as exc:
        check("L11", Facing.SE)
    assert str(exc.value) == "Test Ship: Attitude C allows 1 hexes in a straight stretch"


@pytest.mark.parametrize("notation", ["L4", "L1111"])
def test_stretch_breaks_before_the_total(notation):
    """In C the second hex breaks the stretch before the fourth hex breaks the total."""
    with pytest.raises(MovementParseError) as exc:
        check(notation, Facing.SE)
    assert str(exc.value) == "Test Ship: Attitude C allows 1 hexes in a straight stretch"


def test_step_after_turning_into_d():
    with pytest.raises(MovementParseError) as exc:
        check("R1R1", Facing.SW)
    assert str(exc.value) == "Test Ship: A ship that turns into the wind (attitude D) must stop"


def test_turn_after_turning_into_d():
    with pytest.raises(MovementParseError) as exc:
        check("1L1LR", Facing.SE, speed=6)
    assert str(exc.value) == "Test Ship: A ship that turns into the wind (attitude D) must stop"


@pytest.mark.parametrize("notation", ["1", "LR", "L1", "LL"])
def test_zero_allowance_allows_only_one_free_turn(notation):
    with pytest.raises(MovementParseError) as exc:
        check(notation, Facing.N)
    assert str(exc.value) == (
        "Test Ship: Attitude D allows no movement: only one free turn (L or R) or 0"
    )


def test_speed_one_in_b_has_zero_allowance():
    with pytest.raises(MovementParseError) as exc:
        check("1", Facing.S, speed=1)
    assert str(exc.value) == (
        "Test Ship: Attitude B allows no movement: only one free turn (L or R) or 0"
    )


# Legal orders (criterion 3)


@pytest.mark.parametrize("notation", ["L1R1", "4", "22", "0", "1111"])
def test_speed_four_in_a_legal_orders(notation):
    check(notation, Facing.SE)


def test_turn_into_c_move_one_and_turn_back():
    """7.1.12: a ship in A may turn into C, sail 1 hex and turn back."""
    check("1L1R", Facing.SE)


def test_start_in_b_limited_even_after_turning_into_a():
    """7.1.13: speed 3 in B has 2 factors, even after turning into A."""
    check("L1", Facing.S, speed=3)
    with pytest.raises(MovementParseError) as exc:
        check("L2", Facing.S, speed=3)
    assert str(exc.value) == "Test Ship: Attitude B allows 2 movement factors; this order uses 3"


@pytest.mark.parametrize("notation", ["L", "R", "0"])
def test_ship_in_d_may_turn_once(notation):
    """7.1.15: a ship with allowance 0 may turn 60 degrees in place, free."""
    check(notation, Facing.N)


def test_turn_into_d_as_last_step():
    """7.1.16: the turn into D costs 1 and is legal within the total."""
    check("1L1L", Facing.SE)


def test_turn_into_d_from_c_uses_its_one_factor():
    check("L", Facing.NE)


def test_turn_before_first_move_is_legal():
    check("R3", Facing.SE)

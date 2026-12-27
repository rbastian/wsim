"""Tests for the Fouling Table roll, fouling records and fouled groups."""

import pytest

from wsim_core.engine import (
    CollisionRecord,
    FoulingResult,
    apply_fouling,
    apply_unfouling,
    fouled_groups,
    parse_movement,
    roll_fouling,
    roll_unfouling,
)
from wsim_core.engine.movement_parser import ParsedMovement
from wsim_core.models.common import Facing, GamePhase, LoadState, Side
from wsim_core.models.hex import HexCoord
from wsim_core.models.ship import Ship

from .fixed_rng import FixedRNG


def make_ship(ship_id: str, name: str, col: int, fouled_with: dict[str, int] | None = None) -> Ship:
    return Ship(
        id=ship_id,
        name=name,
        side=Side.P1,
        bow_hex=HexCoord(col=col, row=10),
        stern_hex=HexCoord(col=col, row=11),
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
        fouled_with=fouled_with or {},
    )


@pytest.fixture
def ships() -> dict[str, Ship]:
    return {
        "a": make_ship("a", "HMS Alpha", 4),
        "b": make_ship("b", "FS Bravo", 6),
        "c": make_ship("c", "USS Charlie", 8),
    }


def record(a: str = "a", b: str = "b") -> CollisionRecord:
    return CollisionRecord(
        step=1,
        hexes=[HexCoord(col=5, row=10)],
        ship_ids=[a, b],
        staying_ship_ids=[a],
        reverted_ship_ids=[b],
        rule="die_roll",
        rolls={a: [5], b: [2]},
    )


def plotted(**orders: str) -> dict[str, ParsedMovement]:
    return {ship_id: parse_movement(order) for ship_id, order in orders.items()}


# ============================================================================
# Fouling roll (acceptance 1)
# ============================================================================


def test_double_six_always_fouls(ships: dict[str, Ship]) -> None:
    result = roll_fouling(record(), ships, plotted(a="1", b="1"), FixedRNG([6, 6]), turn=3)

    assert result.dice == (6, 6)
    assert result.natural_12 is True
    assert result.fouled is True
    assert result.events[0].metadata["natural_12"] is True


def test_nine_with_no_modifiers_does_not_foul(ships: dict[str, Ship]) -> None:
    result = roll_fouling(record(), ships, plotted(a="1", b="2"), FixedRNG([4, 5]), turn=1)

    assert result.modifiers == {}
    assert result.total == 9
    assert result.natural_12 is False
    assert result.fouled is False


def test_eight_with_both_ships_stationary_fouls(ships: dict[str, Ship]) -> None:
    result = roll_fouling(record(), ships, plotted(a="0", b="0"), FixedRNG([4, 4]), turn=1)

    assert result.modifiers == {"stationary": 2}
    assert result.total == 10
    assert result.fouled is True


def test_roll_uses_two_dice_from_the_rng(ships: dict[str, Ship]) -> None:
    rng = FixedRNG([1, 2])
    roll_fouling(record(), ships, plotted(a="1", b="1"), rng, turn=1)
    assert rng.calls == 2


# ============================================================================
# Modifiers (acceptance 2)
# ============================================================================


def test_fast_ships_add_speed_modifier(ships: dict[str, Ship]) -> None:
    result = roll_fouling(record(), ships, plotted(a="3", b="L1R2"), FixedRNG([1, 1]), turn=1)
    assert result.modifiers == {"speed": 2}
    assert result.total == 4


def test_two_hexes_each_add_no_modifier(ships: dict[str, Ship]) -> None:
    result = roll_fouling(record(), ships, plotted(a="2", b="2"), FixedRNG([1, 1]), turn=1)
    assert result.modifiers == {}


def test_one_ship_ordered_zero_adds_stationary_one(ships: dict[str, Ship]) -> None:
    result = roll_fouling(record(), ships, plotted(a="0", b="2"), FixedRNG([1, 1]), turn=1)
    assert result.modifiers == {"stationary": 1}


def test_ship_with_no_order_counts_as_stationary(ships: dict[str, Ship]) -> None:
    # A struck ship has no order, so it is missing from plotted.
    result = roll_fouling(record(), ships, plotted(a="3"), FixedRNG([1, 1]), turn=1)
    assert result.modifiers == {"stationary": 1, "speed": 1}


def test_turn_only_order_is_not_stationary(ships: dict[str, Ship]) -> None:
    result = roll_fouling(record(), ships, plotted(a="L", b="2"), FixedRNG([1, 1]), turn=1)
    assert result.modifiers == {}


# ============================================================================
# Event
# ============================================================================


def test_fouling_check_event(ships: dict[str, Ship]) -> None:
    result = roll_fouling(record(), ships, plotted(a="0", b="3"), FixedRNG([5, 4]), turn=7)

    assert len(result.events) == 1
    event = result.events[0]
    assert event.event_type == "fouling_check"
    assert event.turn_number == 7
    assert event.phase.value == "movement"
    assert event.metadata == {
        "ship_ids": ["a", "b"],
        "dice": [5, 4],
        "modifiers": {"stationary": 1, "speed": 1},
        "total": 11,
        "natural_12": False,
        "fouled": True,
    }
    assert "HMS Alpha" in event.summary
    assert "FS Bravo" in event.summary
    assert "5" in event.summary and "4" in event.summary
    assert "11" in event.summary
    assert "foul" in event.summary.lower()


def test_result_fields(ships: dict[str, Ship]) -> None:
    result = roll_fouling(record("b", "c"), ships, plotted(b="1", c="1"), FixedRNG([2, 3]), turn=1)
    assert isinstance(result, FoulingResult)
    assert result.ship_ids == ["b", "c"]


# ============================================================================
# Applying a fouling (acceptance 4)
# ============================================================================


def fouled_result(a: str = "a", b: str = "b", fouled: bool = True) -> FoulingResult:
    return FoulingResult(
        ship_ids=[a, b],
        dice=(6, 6),
        modifiers={},
        total=12,
        natural_12=True,
        fouled=fouled,
    )


def test_apply_fouling_records_both_ships_with_turn(ships: dict[str, Ship]) -> None:
    updated = apply_fouling(ships, fouled_result(), turn=4)

    assert updated["a"].fouled_with == {"b": 4}
    assert updated["b"].fouled_with == {"a": 4}
    assert updated["a"].fouled is True
    assert updated["b"].fouled is True
    assert updated["c"].fouled_with == {}
    # The input is not changed.
    assert ships["a"].fouled_with == {}


def test_apply_fouling_does_nothing_when_not_fouled(ships: dict[str, Ship]) -> None:
    updated = apply_fouling(ships, fouled_result(fouled=False), turn=4)
    assert all(not ship.fouled for ship in updated.values())


def test_second_fouling_of_same_pair_keeps_first_turn(ships: dict[str, Ship]) -> None:
    once = apply_fouling(ships, fouled_result(), turn=2)
    twice = apply_fouling(once, fouled_result(), turn=5)

    assert twice["a"].fouled_with == {"b": 2}
    assert twice["b"].fouled_with == {"a": 2}


def test_new_partner_adds_a_key(ships: dict[str, Ship]) -> None:
    once = apply_fouling(ships, fouled_result("a", "b"), turn=2)
    twice = apply_fouling(once, fouled_result("b", "c"), turn=5)

    assert twice["b"].fouled_with == {"a": 2, "c": 5}
    assert twice["c"].fouled_with == {"b": 5}
    assert twice["a"].fouled_with == {"b": 2}


# ============================================================================
# Fouled groups
# ============================================================================


def test_fouled_groups_links_ships_through_partners() -> None:
    ships = {
        "a": make_ship("a", "A", 2, {"b": 1}),
        "b": make_ship("b", "B", 4, {"a": 1, "c": 2}),
        "c": make_ship("c", "C", 6, {"b": 2}),
        "d": make_ship("d", "D", 8, {"e": 1}),
        "e": make_ship("e", "E", 10, {"d": 1}),
        "f": make_ship("f", "F", 12),
    }
    assert fouled_groups(ships) == [{"a", "b", "c"}, {"d", "e"}]


def test_fouled_groups_empty_when_nobody_is_fouled(ships: dict[str, Ship]) -> None:
    assert fouled_groups(ships) == []


@pytest.fixture
def fouled_ships() -> dict[str, Ship]:
    return {
        "a": make_ship("a", "HMS Alpha", 4, {"b": 1}),
        "b": make_ship("b", "FS Bravo", 6, {"a": 1, "c": 1}),
        "c": make_ship("c", "USS Charlie", 8, {"b": 1}),
    }


def test_unfouling_ten_unfouls(fouled_ships: dict[str, Ship]) -> None:
    result = roll_unfouling("a", "b", False, fouled_ships, FixedRNG([4, 6]), 2)
    assert result.dice == (4, 6)
    assert result.modifiers == {}
    assert result.total == 10
    assert result.unfouled is True


def test_unfouling_nine_stays_fouled(fouled_ships: dict[str, Ship]) -> None:
    result = roll_unfouling("a", "b", False, fouled_ships, FixedRNG([4, 5]), 2)
    assert result.total == 9
    assert result.unfouled is False
    assert [e.event_type for e in result.events] == ["unfouling_attempt"]


def test_unfouling_nine_with_cut_rigging_unfouls(fouled_ships: dict[str, Ship]) -> None:
    result = roll_unfouling("a", "b", True, fouled_ships, FixedRNG([4, 5]), 2)
    assert result.modifiers == {"cut_rigging": 1}
    assert result.total == 10
    assert result.unfouled is True


def test_unfouling_double_six_has_no_special_rule(fouled_ships: dict[str, Ship]) -> None:
    result = roll_unfouling("a", "b", False, fouled_ships, FixedRNG([6]), 2)
    assert result.total == 12
    assert result.unfouled is True


def test_unfouling_events_carry_metadata(fouled_ships: dict[str, Ship]) -> None:
    result = roll_unfouling("a", "b", True, fouled_ships, FixedRNG([4, 5]), 2)

    attempt, unfouled = result.events
    assert attempt.event_type == "unfouling_attempt"
    assert attempt.phase == GamePhase.UNFOULING
    assert attempt.turn_number == 2
    assert attempt.metadata == {
        "ship_id": "a",
        "partner_ship_id": "b",
        "dice": [4, 5],
        "modifiers": {"cut_rigging": 1},
        "total": 10,
        "unfouled": True,
    }
    for text in ("HMS Alpha", "FS Bravo", "4", "5", "10"):
        assert text in attempt.summary
    assert unfouled.event_type == "unfouled"
    assert unfouled.phase == GamePhase.UNFOULING
    assert unfouled.metadata == {"ship_ids": ["a", "b"]}


def test_apply_unfouling_removes_the_pair_from_both_ships(fouled_ships: dict[str, Ship]) -> None:
    result = roll_unfouling("b", "a", False, fouled_ships, FixedRNG([5]), 2)

    updated = apply_unfouling(fouled_ships, result)

    assert updated["a"].fouled_with == {}
    assert updated["b"].fouled_with == {"c": 1}
    assert updated["c"].fouled_with == {"b": 1}
    assert fouled_ships["a"].fouled_with == {"b": 1}


def test_apply_unfouling_does_nothing_on_a_failed_roll(fouled_ships: dict[str, Ship]) -> None:
    result = roll_unfouling("a", "b", False, fouled_ships, FixedRNG([1]), 2)
    assert apply_unfouling(fouled_ships, result) is fouled_ships

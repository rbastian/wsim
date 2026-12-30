"""Tests for step-by-step movement with collisions resolved at the step they happen."""

import random
from pathlib import Path

import pytest

from wsim_core.engine import (
    CollisionResolutionError,
    MovementExecutionError,
    SeededRNG,
    calculate_stern_from_bow,
    detect_collisions,
    detect_hex_occupancy,
    execute_ship_forward_movement,
    execute_simultaneous_movement,
    parse_movement,
    resolve_step_collisions,
)
from wsim_core.models.common import Facing, LoadState, Side, WindDirection
from wsim_core.models.hex import HexCoord
from wsim_core.models.ship import Ship
from wsim_core.serialization.scenario_loader import (
    initialize_game_from_scenario,
    load_scenario_from_file,
)

from .fixed_rng import FixedRNG

MAP_W, MAP_H = 30, 20
SCENARIOS_DIR = Path(__file__).resolve().parents[2] / "scenarios"


def make_ship(ship_id: str, bow: tuple[int, int], facing: Facing, speed: int = 4) -> Ship:
    bow_hex = HexCoord(col=bow[0], row=bow[1])
    return Ship(
        id=ship_id,
        name=f"Name {ship_id}",
        side=Side.P1,
        bow_hex=bow_hex,
        stern_hex=calculate_stern_from_bow(bow_hex, facing),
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


def run(ships: list[Ship], orders: dict[str, str], rng=None):
    ship_map = {s.id: s for s in ships}
    movements = {sid: parse_movement(order) for sid, order in orders.items()}
    return execute_simultaneous_movement(ship_map, movements, MAP_W, MAP_H, rng)


def hexes(ship: Ship) -> tuple[HexCoord, HexCoord]:
    return (ship.bow_hex, ship.stern_hex)


def assert_no_shared_hex(ships: dict[str, Ship]) -> None:
    shared = {h: ids for h, ids in detect_hex_occupancy(ships).items() if len(ids) > 1}
    assert not shared


# AC1: courses cross partway, end positions do not overlap


def crossing_ships() -> list[Ship]:
    # "a" sails north up column 10; "b" sails north-east across it. Both bows reach (10, 8)
    # at step 2.
    return [
        make_ship("a", (10, 10), Facing.N),
        make_ship("b", (8, 9), Facing.NE),
    ]


def test_crossing_paths_old_end_of_move_check_sees_no_collision():
    """The code before step-by-step movement jumped whole and checked only end positions."""
    a, b = crossing_ships()
    before = {"a": a, "b": b}
    whole_jump = {
        "a": execute_ship_forward_movement(a, 3, MAP_W, MAP_H),
        "b": execute_ship_forward_movement(b, 4, MAP_W, MAP_H),
    }
    assert detect_collisions(before, whole_jump) == []


def test_crossing_paths_collide_at_crossing_step():
    a, b = crossing_ships()
    # a rolls 5, b rolls 2: a stays.
    updated, result = run([a, b], {"a": "3", "b": "4"}, FixedRNG([5, 2]))

    assert len(result.collisions) == 1
    record = result.collisions[0]
    assert record.step == 2
    assert record.hexes == [HexCoord(col=10, row=8)]
    assert record.ship_ids == ["a", "b"]
    assert record.rule == "die_roll"
    assert record.staying_ship_ids == ["a"]
    assert record.reverted_ship_ids == ["b"]

    # Neither ship moves after the collision.
    assert hexes(updated["a"]) == (HexCoord(col=10, row=8), HexCoord(col=10, row=9))
    assert hexes(updated["b"]) == (HexCoord(col=9, row=8), HexCoord(col=8, row=9))
    assert result.executed_movements == {"a": "2", "b": "1"}
    assert result.total_actions_executed == 3
    assert_no_shared_hex(updated)


# AC2: head-on


def test_head_on_reverts_both_ships():
    a = make_ship("a", (10, 10), Facing.S)
    b = make_ship("b", (10, 13), Facing.N)
    rng = FixedRNG([1])
    updated, result = run([a, b], {"a": "3", "b": "3"}, rng)

    assert len(result.collisions) == 1
    record = result.collisions[0]
    assert record.step == 2
    assert record.rule == "held"
    assert record.ship_ids == ["a", "b"]
    assert record.staying_ship_ids == []
    assert record.reverted_ship_ids == ["a", "b"]
    assert record.hexes == [HexCoord(col=10, row=11), HexCoord(col=10, row=12)]
    assert record.rolls == {}
    assert rng.calls == 0

    # Back to their positions after step 1.
    assert hexes(updated["a"]) == (HexCoord(col=10, row=11), HexCoord(col=10, row=10))
    assert hexes(updated["b"]) == (HexCoord(col=10, row=12), HexCoord(col=10, row=13))
    assert result.executed_movements == {"a": "1", "b": "1"}


# AC3: held hex


def test_ship_holding_hex_stays_and_mover_reverts():
    still = make_ship("still", (10, 10), Facing.N)
    mover = make_ship("mover", (10, 13), Facing.N)
    updated, result = run([still, mover], {"still": "0", "mover": "2"}, FixedRNG([1]))

    assert len(result.collisions) == 1
    record = result.collisions[0]
    assert record.step == 2
    assert record.hexes == [HexCoord(col=10, row=11)]
    assert record.rule == "held"
    assert record.staying_ship_ids == ["still"]
    assert record.reverted_ship_ids == ["mover"]
    assert hexes(updated["still"]) == hexes(still)
    assert hexes(updated["mover"]) == (HexCoord(col=10, row=12), HexCoord(col=10, row=13))
    assert result.executed_movements == {"still": "0", "mover": "1"}


# AC4: bow over turning stern


def test_bow_enters_over_turning_stern():
    # "turner" turns right: its stern swings from (10, 11) to (9, 10).
    # "bow" sails south: its bow enters (9, 10) at the same step.
    turner = make_ship("turner", (10, 10), Facing.N)
    bow = make_ship("bow", (9, 9), Facing.S)
    rng = FixedRNG([1])
    updated, result = run([turner, bow], {"turner": "R", "bow": "1"}, rng)

    assert len(result.collisions) == 1
    record = result.collisions[0]
    assert record.step == 1
    assert record.hexes == [HexCoord(col=9, row=10)]
    assert record.rule == "bow_over_turning_stern"
    assert record.staying_ship_ids == ["bow"]
    assert record.reverted_ship_ids == ["turner"]
    assert rng.calls == 0
    assert hexes(updated["turner"]) == hexes(turner)
    assert updated["turner"].facing == Facing.N
    assert updated["bow"].bow_hex == HexCoord(col=9, row=10)
    assert result.executed_movements == {"turner": "0", "bow": "1"}


# AC5: die roll


def two_ships_into_empty_hex() -> list[Ship]:
    # Both bows enter (10, 8) at step 1.
    return [
        make_ship("a", (10, 9), Facing.N),
        make_ship("b", (9, 8), Facing.NE),
    ]


def test_die_roll_higher_roll_stays():
    updated, result = run(two_ships_into_empty_hex(), {"a": "1", "b": "1"}, FixedRNG([2, 6]))

    record = result.collisions[0]
    assert record.rule == "die_roll"
    assert record.rolls == {"a": [2], "b": [6]}
    assert record.staying_ship_ids == ["b"]
    assert record.reverted_ship_ids == ["a"]
    assert updated["b"].bow_hex == HexCoord(col=10, row=8)


def test_die_roll_tie_rerolls():
    updated, result = run(two_ships_into_empty_hex(), {"a": "1", "b": "1"}, FixedRNG([4, 4, 5, 3]))

    record = result.collisions[0]
    assert record.rolls == {"a": [4, 5], "b": [4, 3]}
    assert record.staying_ship_ids == ["a"]
    assert record.reverted_ship_ids == ["b"]


def test_die_roll_ten_ties_give_hex_to_first_ship_in_id_order():
    # Ten tied rolls in a row: "a" (first by id) stays, and no eleventh roll is made.
    rng = FixedRNG([3, 3] * 10 + [1, 6])
    updated, result = run(two_ships_into_empty_hex(), {"b": "1", "a": "1"}, rng)

    record = result.collisions[0]
    assert record.rolls == {"a": [3] * 10, "b": [3] * 10}
    assert rng.calls == 20
    assert record.staying_ship_ids == ["a"]
    assert record.reverted_ship_ids == ["b"]


def test_die_roll_nine_ties_then_a_tenth_roll_decides():
    rng = FixedRNG([3, 3] * 9 + [1, 6])
    updated, result = run(two_ships_into_empty_hex(), {"b": "1", "a": "1"}, rng)

    record = result.collisions[0]
    assert record.rolls == {"a": [3] * 9 + [1], "b": [3] * 9 + [6]}
    assert record.staying_ship_ids == ["b"]
    assert updated["b"].bow_hex == HexCoord(col=10, row=8)


# AC6: a turn is a step


def test_turn_step_collides_when_stern_swings_into_occupied_hex():
    # Turning left from N swings the stern from (10, 11) to (11, 10), which "other" holds.
    turner = make_ship("turner", (10, 10), Facing.N)
    other = make_ship("other", (11, 10), Facing.N)
    updated, result = run([turner, other], {"turner": "L1", "other": "0"}, FixedRNG([1]))

    assert len(result.collisions) == 1
    record = result.collisions[0]
    assert record.step == 1
    assert record.hexes == [HexCoord(col=11, row=10)]
    assert record.rule == "held"
    assert record.staying_ship_ids == ["other"]
    assert record.reverted_ship_ids == ["turner"]
    # The turner takes no further steps: its forward 1 never happens.
    assert hexes(updated["turner"]) == hexes(turner)
    assert updated["turner"].facing == Facing.N
    assert result.executed_movements["turner"] == "0"
    assert result.ships_moved["turner"] is False


# AC7: cascade


def test_revert_onto_hex_entered_this_step_is_a_new_collision():
    # "b" sails north into "a"'s stern hex and reverts; "c", following "b", entered b's old
    # stern hex.
    a = make_ship("a", (10, 8), Facing.N)
    b = make_ship("b", (10, 10), Facing.N)
    c = make_ship("c", (10, 12), Facing.N)
    updated, result = run([a, b, c], {"a": "0", "b": "2", "c": "2"}, FixedRNG([1]))

    assert len(result.collisions) == 2
    first, second = result.collisions
    assert (first.step, first.ship_ids, first.rule) == (1, ["a", "b"], "held")
    assert first.staying_ship_ids == ["a"]
    assert first.reverted_ship_ids == ["b"]
    assert (second.step, second.ship_ids, second.rule) == (1, ["b", "c"], "held")
    assert second.hexes == [HexCoord(col=10, row=11)]
    assert second.staying_ship_ids == ["b"]
    assert second.reverted_ship_ids == ["c"]

    # c takes no further steps.
    assert hexes(updated["c"]) == hexes(c)
    assert result.executed_movements == {"a": "0", "b": "0", "c": "0"}
    assert_no_shared_hex(updated)


# Steps, checks and notation


def test_ships_sharing_a_hex_before_step_1_raise():
    a = make_ship("a", (10, 10), Facing.N)
    b = make_ship("b", (10, 11), Facing.N)
    with pytest.raises(MovementExecutionError, match="Name a.*Name b"):
        run([a, b], {"a": "1", "b": "1"})


def test_step_cancelled_by_collision_is_not_checked_against_map_edge():
    # "a" would sail off the top edge at step 3, but a collision at step 1 ends its move.
    a = make_ship("a", (10, 1), Facing.N)
    b = make_ship("b", (9, 0), Facing.NE)
    updated, result = run([a, b], {"a": "3", "b": "1"}, FixedRNG([6, 1]))

    assert result.collisions[0].step == 1
    assert updated["a"].bow_hex == HexCoord(col=10, row=0)


def test_forward_step_off_the_map_escapes():
    a = make_ship("a", (10, 1), Facing.N)
    updated, result = run([a], {"a": "3"})
    assert updated["a"].escaped
    assert result.escaped_ship_ids == ["a"]


def test_executed_movement_keeps_steps_taken_in_notation():
    # "mover" (L1R1) is stopped after its second step: it kept "L1".
    mover = make_ship("mover", (10, 10), Facing.N)
    # After L1 the mover's bow is at (9, 9) facing NW; turning R swings its stern to (9, 10),
    # which "blocker" holds.
    blocker = make_ship("blocker", (9, 10), Facing.N)
    updated, result = run([mover, blocker], {"mover": "L1R1", "blocker": "0"}, FixedRNG([1]))

    assert result.collisions[0].step == 3
    assert result.executed_movements["mover"] == "L1"
    assert updated["mover"].bow_hex == HexCoord(col=9, row=9)
    assert updated["mover"].facing == Facing.NW


def test_three_ships_entering_one_hex_roll_among_all():
    # Three bows enter (10, 8) at step 1.
    a = make_ship("a", (10, 9), Facing.N)
    b = make_ship("b", (9, 8), Facing.NE)
    c = make_ship("c", (11, 8), Facing.NW)
    updated, result = run([a, b, c], {"a": "1", "b": "1", "c": "1"}, FixedRNG([2, 5, 3]))

    pairs = [r.ship_ids for r in result.collisions]
    assert pairs == [["a", "b"], ["a", "c"], ["b", "c"]]
    assert all(r.rule == "die_roll" for r in result.collisions)
    assert result.collisions[0].rolls == {"a": [2], "b": [5]}
    assert updated["b"].bow_hex == HexCoord(col=10, row=8)
    assert hexes(updated["a"]) == hexes(a)
    assert hexes(updated["c"]) == hexes(c)
    assert_no_shared_hex(updated)


# AC8: property over seeds


def test_pair_sharing_two_hexes_next_to_a_crowded_hex_gets_one_record():
    # a and b sail bow to bow and swap hexes, a head-on over (10, 10) and (10, 11);
    # c's bow also enters (10, 10), which a held.
    ships = [
        make_ship("a", (10, 10), Facing.S),
        make_ship("b", (10, 11), Facing.N),
        make_ship("c", (9, 10), Facing.NE),
    ]
    rng = FixedRNG([1])
    updated, result = run(ships, {"a": "1", "b": "1", "c": "1"}, rng)

    assert [r.ship_ids for r in result.collisions] == [["a", "b"], ["a", "c"], ["b", "c"]]
    ab, ac, bc = result.collisions
    assert ab.hexes == [HexCoord(col=10, row=10), HexCoord(col=10, row=11)]
    assert ab.rule == "held"
    assert ab.reverted_ship_ids == ["a", "b"]
    assert ac.hexes == bc.hexes == [HexCoord(col=10, row=10)]
    assert ac.rule == bc.rule == "held"
    assert ac.reverted_ship_ids == ["a", "c"]
    assert bc.reverted_ship_ids == ["b", "c"]
    assert rng.calls == 0
    for ship in ships:
        assert hexes(updated[ship.id]) == hexes(ship)
    assert result.executed_movements == {"a": "0", "b": "0", "c": "0"}


def random_order(rnd: random.Random, speed: int) -> str:
    forward = rnd.randint(0, speed)
    turns = [rnd.choice("LR") for _ in range(rnd.randint(0, 2))]
    tokens: list[str] = ["1"] * forward
    for turn in turns:
        tokens.insert(rnd.randint(0, len(tokens)), turn)
    order = ""
    for token in tokens:
        if token == "1" and order and order[-1].isdigit():
            order = order[:-1] + str(int(order[-1]) + 1)
        else:
            order += token
    return order or "0"


def test_crossing_paths_random_orders_never_leave_ships_sharing_a_hex():
    scenario = load_scenario_from_file(SCENARIOS_DIR / "mvp_crossing_paths_v1.json")
    game = initialize_game_from_scenario(scenario, "property")
    collisions_seen = 0

    for seed in range(300):
        rnd = random.Random(seed)
        movements = {
            sid: parse_movement(random_order(rnd, ship.battle_sail_speed))
            for sid, ship in game.ships.items()
        }
        updated, result = execute_simultaneous_movement(
            game.ships, movements, game.map_width, game.map_height, SeededRNG(seed)
        )
        assert_no_shared_hex(updated)
        collisions_seen += len(result.collisions)

    # The orders do bring ships together, so the property is not vacuous.
    assert collisions_seen > 0


def test_resolve_step_collisions_rejects_ships_overlapping_before_the_step() -> None:
    """Ships already sharing a hex cannot be resolved, so the call raises at once."""
    one = make_ship("one", bow=(5, 5), facing=Facing.N)
    two = make_ship("two", bow=(5, 5), facing=Facing.N)
    ships = {"one": one, "two": two}

    with pytest.raises(CollisionResolutionError, match="share a hex"):
        resolve_step_collisions(1, ships, ships, set(), FixedRNG([1, 2]))


# Wind check (wsim-1oy.1)


def test_wind_direction_validates_every_plan_before_any_step():
    """With a wind, an illegal plan stops the whole movement before any step."""
    ships = {
        "a": make_ship("a", (5, 10), Facing.SE),
        "b": make_ship("b", (15, 10), Facing.N),
    }
    movements = {"a": parse_movement("2"), "b": parse_movement("1")}
    with pytest.raises(MovementExecutionError) as exc:
        execute_simultaneous_movement(
            ships, movements, MAP_W, MAP_H, FixedRNG([1]), wind_direction=WindDirection.N
        )
    assert str(exc.value) == (
        "Name b: Attitude D allows no movement: only one free turn (L or R) or 0"
    )


def test_wind_direction_allows_legal_orders():
    ships = {"a": make_ship("a", (5, 10), Facing.SE)}
    updated, result = execute_simultaneous_movement(
        ships,
        {"a": parse_movement("1L1R")},
        MAP_W,
        MAP_H,
        FixedRNG([1]),
        wind_direction=WindDirection.N,
    )
    assert result.executed_movements["a"] == "1L1R"
    assert updated["a"].facing == Facing.SE


def test_without_wind_direction_the_speed_check_stays():
    ships = {"a": make_ship("a", (5, 10), Facing.SE, speed=2)}
    with pytest.raises(MovementExecutionError, match="exceeds battle sail speed"):
        execute_simultaneous_movement(
            ships, {"a": parse_movement("3")}, MAP_W, MAP_H, FixedRNG([1])
        )

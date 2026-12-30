"""Tests for ships that sail or drift off the map and leave the battle (wsim-b9w)."""

import pytest

from wsim_core.engine.combat import can_fire_broadside, get_legal_targets
from wsim_core.engine.movement_executor import (
    MovementExecutionError,
    calculate_stern_from_bow,
    cut_at_map_exit,
    execute_simultaneous_movement,
)
from wsim_core.engine.movement_parser import parse_movement
from wsim_core.engine.reload import can_reload_ship, reload_all_ships
from wsim_core.engine.targeting import get_all_valid_targets, get_closest_enemy_in_arc
from wsim_core.engine.victory import check_left_battle, check_victory_condition
from wsim_core.models.common import (
    Broadside,
    Facing,
    GamePhase,
    LoadState,
    Nationality,
    Side,
    WindDirection,
)
from wsim_core.models.game import Game
from wsim_core.models.hex import HexCoord
from wsim_core.models.ship import Ship

from .fixed_rng import FixedRNG

MAP_W, MAP_H = 30, 20


def make_ship(
    ship_id: str,
    bow: tuple[int, int],
    facing: Facing,
    side: Side = Side.P1,
    speed: int = 4,
) -> Ship:
    bow_hex = HexCoord(col=bow[0], row=bow[1])
    return Ship(
        id=ship_id,
        name=f"Name {ship_id}",
        side=side,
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


def run(ships: list[Ship], orders: dict[str, str], rng=None, wind=None):
    ship_map = {s.id: s for s in ships}
    movements = {sid: parse_movement(order) for sid, order in orders.items()}
    return execute_simultaneous_movement(
        ship_map, movements, MAP_W, MAP_H, rng, wind_direction=wind
    )


# AC1: the movement executor


def test_forward_exit_at_step_one_escapes_and_ignores_later_steps():
    a = make_ship("a", (10, 0), Facing.N)

    updated, result = run([a], {"a": "3"})

    assert updated["a"].escaped
    assert updated["a"].bow_hex == a.bow_hex
    assert updated["a"].stern_hex == a.stern_hex
    assert result.escaped_ship_ids == ["a"]
    assert result.executed_movements["a"] == "1"
    assert result.ships_moved["a"] is True


def test_forward_exit_mid_move_escapes_at_the_last_hex_on_the_map():
    a = make_ship("a", (10, 2), Facing.N)

    updated, result = run([a], {"a": "4"})

    assert updated["a"].escaped
    assert updated["a"].bow_hex == HexCoord(col=10, row=0)
    assert result.executed_movements["a"] == "3"


def test_steps_after_the_exit_are_not_executed():
    # The turn after the exit would swing the stern off a map edge; it is never taken.
    a = make_ship("a", (29, 1), Facing.N)

    updated, result = run([a], {"a": "2L"})

    assert updated["a"].escaped
    assert result.executed_movements["a"] == "2"


def test_steps_after_the_exit_are_not_wind_checked():
    # Wind from S: a ship facing N has attitude B, 3 movement factors. Exiting at
    # step 1, the rest of the 4-hex order is never checked.
    a = make_ship("a", (10, 0), Facing.N)

    updated, result = run([a], {"a": "4"}, wind=WindDirection.S)

    assert updated["a"].escaped
    assert result.escaped_ship_ids == ["a"]


def test_escaping_ship_frees_its_hexes_at_the_exit_step():
    # "b" follows "a" up column 10; at step 2 "a" leaves the map and "b" enters
    # the hex "a" held, without a collision.
    a = make_ship("a", (10, 1), Facing.N)
    b = make_ship("b", (10, 3), Facing.N)

    updated, result = run([a, b], {"a": "2", "b": "2"})

    assert result.collisions == []
    assert updated["a"].escaped
    assert updated["b"].bow_hex == HexCoord(col=10, row=1)
    assert not updated["b"].escaped


def test_turn_that_swings_the_stern_off_the_map_still_raises():
    a = make_ship("a", (29, 7), Facing.N)
    with pytest.raises(MovementExecutionError, match="stern off the map"):
        run([a], {"a": "L"})


def test_collision_before_the_exit_stops_the_ship_on_the_map():
    # "a" would sail off the top edge at step 2, but a collision at step 1 ends its move.
    a = make_ship("a", (10, 1), Facing.N)
    b = make_ship("b", (9, 0), Facing.NE)

    updated, result = run([a, b], {"a": "3", "b": "1"}, FixedRNG([6, 1]))

    assert result.collisions[0].step == 1
    assert not updated["a"].escaped
    assert updated["a"].bow_hex == HexCoord(col=10, row=0)
    assert result.escaped_ship_ids == []


def test_escaped_ship_takes_no_part_in_movement():
    gone = make_ship("gone", (10, 0), Facing.N).model_copy(update={"escaped": True})
    # "b" sails through the hexes "gone" was last seen in.
    b = make_ship("b", (10, 3), Facing.N)

    updated, result = run([gone, b], {"gone": "1", "b": "2"})

    assert updated["gone"] == gone
    assert result.collisions == []
    assert updated["b"].bow_hex == HexCoord(col=10, row=1)


def test_cut_at_map_exit_keeps_an_order_that_stays_on_the_map():
    a = make_ship("a", (10, 10), Facing.N)
    parsed = parse_movement("1L1")
    assert cut_at_map_exit(parsed, a, MAP_W, MAP_H) is parsed


def test_cut_at_map_exit_cuts_at_the_exit_step():
    a = make_ship("a", (10, 1), Facing.N)
    kept = cut_at_map_exit(parse_movement("3R"), a, MAP_W, MAP_H)
    assert kept.original_notation == "2"


# AC4: victory


def make_game(victory_condition: str = "first_struck", ships: list[Ship] | None = None) -> Game:
    if ships is None:
        ships = [
            make_ship("p1", (5, 5), Facing.N, Side.P1).model_copy(update={"name": "Swift"}),
            make_ship("p2", (15, 5), Facing.S, Side.P2).model_copy(update={"name": "Vengeur"}),
        ]
    return Game(
        id="g",
        scenario_id="s",
        turn_number=3,
        phase=GamePhase.COMBAT,
        map_width=25,
        map_height=20,
        wind_direction=WindDirection.SW,
        ships={s.id: s for s in ships},
        turn_limit=20,
        victory_condition=victory_condition,
        nationalities={Side.P1: Nationality.BRITISH, Side.P2: Nationality.FRENCH},
    )


@pytest.mark.parametrize(
    "victory_condition", ["first_struck", "score_after_turns", "first_side_struck_two_ships"]
)
def test_side_with_all_ships_escaped_lets_the_other_side_hold_the_field(victory_condition):
    game = make_game(victory_condition)
    game.ships["p2"].escaped = True

    for result in (check_left_battle(game), check_victory_condition(game)):
        assert result.game_ended
        assert result.winner == "P1"
        assert result.reason == "Vengeur has left the battle. The British hold the field."


def test_no_ship_escaped_leaves_the_game_running():
    assert not check_left_battle(make_game()).game_ended


def test_draw_when_neither_side_has_a_ship_in_the_battle():
    game = make_game()
    game.ships["p1"].escaped = True
    game.ships["p2"].escaped = True

    result = check_victory_condition(game)

    assert result.game_ended
    assert result.winner is None
    assert result.reason == "No ships remain in the battle: a draw"


def test_draw_when_one_side_struck_and_the_other_escaped():
    game = make_game()
    game.ships["p1"].struck = True
    game.ships["p2"].escaped = True

    result = check_victory_condition(game)

    assert result.game_ended
    assert result.winner is None
    assert result.reason == "No ships remain in the battle: a draw"


@pytest.mark.parametrize(
    "victory_condition", ["first_struck", "score_after_turns", "first_side_struck_two_ships"]
)
def test_draw_when_both_sides_struck_with_no_escape_before_the_turn_limit(victory_condition):
    # Turn 3 of 20: nobody is left in the battle, so the game ends as a draw.
    game = make_game(victory_condition)
    game.ships["p1"].struck = True
    game.ships["p1"].hull = 0
    game.ships["p2"].struck = True
    game.ships["p2"].hull = 0

    result = check_victory_condition(game)

    assert result.game_ended
    assert result.winner is None
    assert result.reason == "No ships remain in the battle: a draw"


def test_first_struck_still_decides_when_the_enemy_is_in_the_battle():
    # P1's other ship escaped earlier; P1's last ship strikes while P2 is in the battle.
    ships = [
        make_ship("p1a", (5, 5), Facing.N, Side.P1).model_copy(update={"name": "Swift"}),
        make_ship("p1b", (7, 5), Facing.N, Side.P1).model_copy(update={"name": "Bold"}),
        make_ship("p2", (15, 5), Facing.S, Side.P2).model_copy(update={"name": "Vengeur"}),
    ]
    game = make_game(ships=ships)
    game.ships["p1b"].escaped = True
    game.ships["p1a"].struck = True

    result = check_victory_condition(game)

    assert result.winner == "P2"
    assert result.reason == "Swift strikes her colours. The French are victorious."


def two_a_side() -> list[Ship]:
    return [
        make_ship("p1a", (5, 5), Facing.N, Side.P1).model_copy(update={"name": "Swift"}),
        make_ship("p1b", (7, 5), Facing.N, Side.P1).model_copy(update={"name": "Bold"}),
        make_ship("p2a", (15, 5), Facing.S, Side.P2).model_copy(update={"name": "Vengeur"}),
        make_ship("p2b", (17, 5), Facing.S, Side.P2).model_copy(update={"name": "Hardi"}),
    ]


def test_two_ships_rule_ignores_escaped_ships():
    game = make_game("first_side_struck_two_ships", two_a_side())
    game.ships["p1a"].struck = True
    game.ships["p1b"].escaped = True
    game.ships["p2a"].struck = True

    result = check_victory_condition(game)

    # P1 lost one ship, not two; it has no ship left in the battle, so P2 holds the field.
    assert result.winner == "P2"
    assert result.reason == "Bold has left the battle. The French hold the field."


def test_two_ships_rule_does_not_end_the_game_on_one_struck_and_one_escaped_of_four():
    game = make_game("first_side_struck_two_ships", two_a_side())
    game.ships["p1a"].struck = True
    game.ships["p2b"].escaped = True

    assert not check_victory_condition(game).game_ended


def test_hull_points_ignore_escaped_ships():
    game = make_game("score_after_turns", two_a_side())
    game.turn_number = 20
    game.ships["p1a"].escaped = True
    game.ships["p2a"].hull = 5

    result = check_victory_condition(game)

    assert result.details["p1_hull"] == 12
    assert result.details["p2_hull"] == 17
    assert result.winner == "P2"


def test_several_escaped_ships_are_named_together():
    game = make_game("first_struck", two_a_side())
    game.ships["p2a"].escaped = True
    game.ships["p2b"].escaped = True

    result = check_left_battle(game)

    assert result.reason == "Vengeur and Hardi have left the battle. The British hold the field."


# AC5: escaped ships are ignored by targeting, firing, arcs and reload


def facing_pair() -> tuple[Ship, Ship]:
    """A P1 ship and a P2 ship 3 hexes off its right broadside."""
    firer = make_ship("firer", (10, 10), Facing.N, Side.P1)
    target = make_ship("target", (13, 10), Facing.N, Side.P2)
    return firer, target


def test_escaped_ship_is_not_a_target():
    firer, target = facing_pair()
    assert get_legal_targets(firer, {"firer": firer, "target": target}, Broadside.R)

    gone = target.model_copy(update={"escaped": True})
    ships = {"firer": firer, "target": gone}

    assert get_legal_targets(firer, ships, Broadside.R) == []
    assert get_all_valid_targets(firer, list(ships.values()), Broadside.R) == []
    assert get_closest_enemy_in_arc(firer, list(ships.values()), Broadside.R) is None


def test_escaped_ship_cannot_fire_or_reload():
    firer, _ = facing_pair()
    gone = firer.model_copy(update={"escaped": True, "load_L": LoadState.EMPTY})

    assert not can_fire_broadside(gone, Broadside.R)
    assert not can_reload_ship(gone)
    assert reload_all_ships([gone], 3) == []


def test_saved_ship_without_escaped_loads_as_not_escaped():
    data = make_ship("old", (5, 5), Facing.N).model_dump(mode="json")
    del data["escaped"]

    ship = Ship.model_validate(data)

    assert ship.escaped is False
    assert ship.in_battle

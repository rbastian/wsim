"""Tests for the legal move list (wsim_core/engine/legal_moves.py)."""

from itertools import product
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from wsim_api.main import app
from wsim_api.store import get_game_store
from wsim_core.engine.arc import hex_distance
from wsim_core.engine.combat import can_fire_broadside, get_legal_targets
from wsim_core.engine.legal_moves import end_state_count, legal_moves, order_refusal
from wsim_core.engine.movement_executor import (
    _steps_to_notation,
    calculate_stern_from_bow,
    execute_simultaneous_movement,
)
from wsim_core.engine.movement_parser import MovementActionType, parse_movement
from wsim_core.engine.wind import attitude_allowance, wind_attitude
from wsim_core.models.common import Broadside, Facing, LoadState, WindDirection
from wsim_core.models.game import Game
from wsim_core.models.hex import HexCoord

client = TestClient(app)

SCENARIOS = [path.stem for path in (Path(__file__).parent.parent / "scenarios").glob("*.json")]
STEPS = (
    MovementActionType.MOVE_FORWARD,
    MovementActionType.TURN_LEFT,
    MovementActionType.TURN_RIGHT,
)


@pytest.fixture(autouse=True)
def reset_game_store() -> None:
    store = get_game_store()
    for game in list(store.list_games()):
        store.delete_game(game.id)


def new_game(scenario_id: str = "mvp_frigate_duel_v1") -> Game:
    """Create a game through the API and return the stored game (changes to it are stored)."""
    response = client.post("/games", json={"scenario_id": scenario_id})
    assert response.status_code == 201
    game = get_game_store().get_game(response.json()["game_id"])
    assert game is not None
    return game


def place(game: Game, ship_id: str, col: int, row: int, facing: Facing) -> None:
    ship = game.ships[ship_id]
    ship.bow_hex = HexCoord(col=col, row=row)
    ship.facing = facing
    ship.stern_hex = calculate_stern_from_bow(ship.bow_hex, facing)


def api_accepts(game: Game, ship_id: str, notation: str) -> bool:
    """Whether POST orders accepts the notation for the ship (every other ship orders '0')."""
    side = game.ships[ship_id].side.value
    orders = [
        {"ship_id": ship.id, "movement_string": notation if ship.id == ship_id else "0"}
        for ship in game.get_ships_by_side(side)
        if ship.in_battle
    ]
    response = client.post(
        f"/games/{game.id}/turns/{game.turn_number}/orders",
        json={"side": side, "orders": orders},
    )
    assert response.status_code in (200, 400), response.text
    return response.status_code == 200


def end_state(game: Game, ship_id: str, notation: str) -> tuple:
    """The ship's end state after the executor runs the order with the ship alone."""
    ship = game.ships[ship_id]
    moved, _ = execute_simultaneous_movement(
        {ship_id: ship},
        {ship_id: parse_movement(notation)},
        game.map_width,
        game.map_height,
        wind_direction=game.wind_direction,
    )
    after = moved[ship_id]
    return after.bow_hex, after.stern_hex, after.facing, after.escaped


def option_state(option) -> tuple:
    return option.bow, option.stern, option.facing, option.escaped


def candidate_orders(max_steps: int) -> list[str]:
    """Every canonical step sequence of up to max_steps steps, plus '0', 'L' and 'R'."""
    notations = {"0", "L", "R"}
    for length in range(1, max_steps + 1):
        notations.update(_steps_to_notation(list(seq)) for seq in product(STEPS, repeat=length))
    return sorted(notations)


def notation_key(notation: str) -> tuple[int, int, str]:
    """Fewest characters, then fewest turns, then alphabetical."""
    return len(notation), sum(c in "LR" for c in notation), notation


def accepted_orders(game: Game, ship_id: str) -> list[str]:
    """The canonical orders up to the allowance that order_refusal accepts."""
    ship = game.ships[ship_id]
    return [
        n
        for n in candidate_orders(allowance(game, ship_id))
        if order_refusal(game, ship, n) is None
    ]


def allowance(game: Game, ship_id: str) -> int:
    ship = game.ships[ship_id]
    return attitude_allowance(
        wind_attitude(ship.facing, game.wind_direction), ship.battle_sail_speed
    )


def check_complete_and_accepted(game: Game, ship_id: str) -> None:
    """AC1: every listed notation is accepted, and every accepted order's end state is listed."""
    options = legal_moves(game, ship_id)
    assert options
    for option in options:
        assert api_accepts(game, ship_id, option.notation), option.notation
    listed = {option_state(option) for option in options}
    for notation in candidate_orders(allowance(game, ship_id) + 2):
        if api_accepts(game, ship_id, notation):
            assert end_state(game, ship_id, notation) in listed, notation


# Acceptance 1


@pytest.mark.parametrize("scenario_id", SCENARIOS)
def test_scenario_starts(scenario_id):
    game = new_game(scenario_id)
    for ship_id in game.ships:
        check_complete_and_accepted(game, ship_id)


@pytest.mark.parametrize(
    ("facing", "attitude"),
    [(Facing.SE, "A"), (Facing.S, "B"), (Facing.NE, "C"), (Facing.N, "D")],
)
def test_built_positions_for_attitudes(facing, attitude):
    game = new_game()
    game.wind_direction = WindDirection.N
    place(game, "p1_frigate_1", 10, 10, facing)
    assert wind_attitude(facing, game.wind_direction) == attitude
    check_complete_and_accepted(game, "p1_frigate_1")


def test_fouled_ship_lists_only_no_movement():
    game = new_game()
    game.ships["p1_frigate_1"].fouled_with = {"p2_frigate_1": 1}
    game.ships["p2_frigate_1"].fouled_with = {"p1_frigate_1": 1}
    options = legal_moves(game, "p1_frigate_1")
    assert [option.notation for option in options] == ["0"]
    check_complete_and_accepted(game, "p1_frigate_1")


@pytest.mark.parametrize("status", ["struck", "escaped"])
def test_struck_or_escaped_ship_lists_only_no_movement(status):
    game = new_game()
    setattr(game.ships["p1_frigate_1"], status, True)
    options = legal_moves(game, "p1_frigate_1")
    assert [option.notation for option in options] == ["0"]


def test_ship_at_the_map_edge():
    game = new_game()
    game.wind_direction = WindDirection.N
    place(game, "p1_frigate_1", 0, 10, Facing.SW)
    check_complete_and_accepted(game, "p1_frigate_1")
    options = legal_moves(game, "p1_frigate_1")
    assert any(option.escaped for option in options)
    assert all(option.arcs == [] for option in options if option.escaped)


# Acceptance 2


@pytest.mark.parametrize("scenario_id", SCENARIOS)
def test_end_states_match_the_executor(scenario_id):
    game = new_game(scenario_id)
    for ship_id in game.ships:
        for option in legal_moves(game, ship_id):
            assert option_state(option) == end_state(game, ship_id, option.notation)
            assert option.drift_warning is False
            assert option.attitude == wind_attitude(option.facing, game.wind_direction)


def test_end_states_are_distinct_and_counted():
    game = new_game()
    ship_id = "p1_frigate_1"
    options = legal_moves(game, ship_id)
    states = [option_state(option) for option in options]
    assert len(states) == len(set(states))
    assert sum(option.other_orders + 1 for option in options) == len(accepted_orders(game, ship_id))


def test_counts_and_shortest_orders_match_every_order_near_the_edge():
    """Merged and escaped orders are counted as if every canonical order were tried."""
    game = new_game()
    game.wind_direction = WindDirection.N
    place(game, "p1_frigate_1", 3, 3, Facing.SW)
    game.ships["p1_frigate_1"].battle_sail_speed = 6
    assert allowance(game, "p1_frigate_1") == 6
    by_state: dict[tuple, list[str]] = {}
    for notation in accepted_orders(game, "p1_frigate_1"):
        by_state.setdefault(end_state(game, "p1_frigate_1", notation), []).append(notation)
    options = legal_moves(game, "p1_frigate_1")
    assert any(option.escaped for option in options)
    assert {option_state(o): (o.notation, o.other_orders + 1) for o in options} == {
        state: (min(ns, key=notation_key), len(ns)) for state, ns in by_state.items()
    }


@pytest.mark.parametrize("fouled", [False, True])
def test_high_allowance_is_not_enumerated_in_full(fouled):
    """Speed 15 in attitude A has 21 million step sequences; the list must not try them all."""
    game = new_game()
    game.wind_direction = WindDirection.N
    place(game, "p1_frigate_1", 12, 10, Facing.SE)
    ship = game.ships["p1_frigate_1"]
    ship.battle_sail_speed = 15
    assert allowance(game, "p1_frigate_1") == 15
    if fouled:
        ship.fouled_with = {"p2_frigate_1": 1}
        game.ships["p2_frigate_1"].fouled_with = {"p1_frigate_1": 1}
    with patch("wsim_core.engine.legal_moves.order_refusal", wraps=order_refusal) as refusal_calls:
        count = end_state_count(game, "p1_frigate_1")
    assert refusal_calls.call_count < 100_000
    assert count == 1 if fouled else count > 500


def test_farthest_bow_comes_first():
    game = new_game()
    start = game.ships["p1_frigate_1"].bow_hex
    options = legal_moves(game, "p1_frigate_1")
    keys = [(-hex_distance(start, o.bow), notation_key(o.notation)) for o in options]
    assert keys == sorted(keys)
    assert options[-1].notation in ("0", "L", "R")


def test_shortest_notation_is_listed():
    game = new_game()
    game.wind_direction = WindDirection.N
    place(game, "p1_frigate_1", 10, 10, Facing.S)
    for option in legal_moves(game, "p1_frigate_1"):
        same = [
            n
            for n in accepted_orders(game, "p1_frigate_1")
            if end_state(game, "p1_frigate_1", n) == option_state(option)
        ]
        assert option.notation == min(same, key=notation_key)


def test_drift_warning_when_the_bow_does_not_move():
    game = new_game()
    game.wind_direction = WindDirection.N
    place(game, "p1_frigate_1", 10, 10, Facing.S)
    game.ships["p1_frigate_1"].turns_without_bow_advance = 1
    for option in legal_moves(game, "p1_frigate_1"):
        bow_moved = option.bow != game.ships["p1_frigate_1"].bow_hex
        assert option.drift_warning is (not bow_moved), option.notation


def test_no_drift_warning_without_a_turn_in_place():
    game = new_game()
    game.ships["p1_frigate_1"].turns_without_bow_advance = 0
    assert not any(option.drift_warning for option in legal_moves(game, "p1_frigate_1"))


# Acceptance 3


def arc_route(game: Game, ship_id: str, broadside: str) -> dict:
    response = client.get(f"/games/{game.id}/ships/{ship_id}/broadside/{broadside}/arc")
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize("scenario_id", SCENARIOS)
def test_arcs_match_the_arc_route_and_legal_targets(scenario_id):
    game = new_game(scenario_id)
    for ship_id in list(game.ships):
        original = game.ships[ship_id].model_copy(deep=True)
        for option in legal_moves(game, ship_id):
            if option.escaped or option.collides_with:
                assert option.arcs == []
                continue
            ship = game.ships[ship_id]
            ship.bow_hex, ship.stern_hex, ship.facing = option.bow, option.stern, option.facing
            for broadside in Broadside:
                route = arc_route(game, ship_id, broadside.value)
                expected = {
                    other
                    for other in route["ships_in_arc"]
                    if game.ships[other].side != ship.side and game.ships[other].in_battle
                }
                entries = [entry for entry in option.arcs if entry.broadside == broadside]
                assert {entry.ship_id for entry in entries} == expected
                legal = (
                    {
                        target.id
                        for target in get_legal_targets(
                            ship,
                            game.ships,
                            broadside,
                            map_width=game.map_width,
                            map_height=game.map_height,
                        )
                    }
                    if can_fire_broadside(ship, broadside)
                    else set()
                )
                assert {entry.ship_id for entry in entries if entry.legal_target} == legal
            game.ships[ship_id] = original.model_copy(deep=True)


def test_arc_ranges_and_unloaded_broadside():
    game = new_game()
    game.wind_direction = WindDirection.N
    place(game, "p1_frigate_1", 10, 10, Facing.N)
    place(game, "p2_frigate_1", 12, 10, Facing.N)
    game.ships["p1_frigate_1"].load_R = LoadState.EMPTY
    hold = next(option for option in legal_moves(game, "p1_frigate_1") if option.notation == "0")
    assert [(e.broadside, e.ship_id, e.range, e.legal_target) for e in hold.arcs] == [
        (Broadside.R, "p2_frigate_1", 2, False)
    ]


# Collisions with ships that hold still


def first_collision(game: Game, ship_id: str, notation: str) -> str | None:
    """The first ship the order runs into when every other ship holds still, or None."""
    moved_ships = {
        other_id: other for other_id, other in game.ships.items() if not other.escaped
    }
    _, result = execute_simultaneous_movement(
        moved_ships,
        {ship_id: parse_movement(notation)},
        game.map_width,
        game.map_height,
        wind_direction=game.wind_direction,
    )
    if not result.collisions:
        return None
    first = min(record.step for record in result.collisions)
    return min(
        other
        for record in result.collisions
        if record.step == first
        for other in record.ship_ids
        if other != ship_id
    )


def crowded_game() -> Game:
    """p1_frigate_1 with an enemy alongside and its own struck brig ahead."""
    game = new_game("mvp_two_ship_line_battle_v1")
    game.wind_direction = WindDirection.S
    place(game, "p1_frigate_1", 10, 10, Facing.N)
    place(game, "p2_frigate_1", 12, 9, Facing.N)
    place(game, "p1_brig_1", 10, 7, Facing.NE)
    game.ships["p1_brig_1"].struck = True
    place(game, "p2_brig_1", 30, 15, Facing.N)
    return game


def test_collides_with_matches_the_executor_with_ships_holding_still():
    """The listed order collides exactly as the executor says, and an end state is marked
    only when every order that reaches it collides."""
    game = crowded_game()
    mover = "p1_frigate_1"
    by_state: dict[tuple, list[str]] = {}
    for notation in accepted_orders(game, mover):
        by_state.setdefault(end_state(game, mover, notation), []).append(notation)
    options = legal_moves(game, mover)
    assert {option.collides_with for option in options} == {None, "p1_brig_1", "p2_frigate_1"}
    for option in options:
        assert first_collision(game, mover, option.notation) == option.collides_with
        orders = by_state[option_state(option)]
        clear = [n for n in orders if first_collision(game, mover, n) is None]
        assert option.notation == min(clear or orders, key=notation_key), option.notation
        assert option.other_orders == len(orders) - 1
        if option.collides_with:
            assert option.arcs == []


def test_end_state_on_a_ship_that_holds_still_collides_and_has_no_arcs():
    game = new_game()
    place(game, "p1_frigate_1", 10, 10, Facing.N)
    place(game, "p2_frigate_1", 12, 10, Facing.N)
    option = next(o for o in legal_moves(game, "p1_frigate_1") if o.notation == "R1R1")
    assert option.bow == game.ships["p2_frigate_1"].bow_hex
    assert option.collides_with == "p2_frigate_1"
    assert option.arcs == []
    hold = next(o for o in legal_moves(game, "p1_frigate_1") if o.notation == "0")
    assert hold.collides_with is None
    assert all(entry.range >= 1 for o in legal_moves(game, "p1_frigate_1") for entry in o.arcs)


def test_escaped_end_state_has_no_drift_warning():
    game = new_game()
    game.wind_direction = WindDirection.S
    place(game, "p1_frigate_1", 1, 1, Facing.N)
    game.ships["p1_frigate_1"].turns_without_bow_advance = 1
    options = legal_moves(game, "p1_frigate_1")
    escaped = [option for option in options if option.escaped]
    assert escaped
    assert not any(option.drift_warning for option in escaped)


def test_a_clear_order_is_listed_before_a_shorter_one_that_collides():
    game = crowded_game()
    place(game, "p1_brig_1", 8, 9, Facing.NW)
    game.ships["p1_frigate_1"].battle_sail_speed = 6
    option = next(o for o in legal_moves(game, "p1_frigate_1") if o.notation == "R1L1")
    assert option.collides_with is None
    shorter = [
        n
        for n in accepted_orders(game, "p1_frigate_1")
        if notation_key(n) < notation_key("R1L1")
        and end_state(game, "p1_frigate_1", n) == option_state(option)
    ]
    assert shorter
    assert all(first_collision(game, "p1_frigate_1", n) == "p1_brig_1" for n in shorter)

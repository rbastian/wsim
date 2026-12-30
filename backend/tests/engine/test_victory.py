"""Tests for victory condition checking."""

import pytest

from wsim_core.engine.victory import (
    VictoryResult,
    check_first_side_struck_two_ships,
    check_first_struck,
    check_score_after_turns,
    check_victory_condition,
    create_victory_event,
)
from wsim_core.models.common import Facing, GamePhase, LoadState, Nationality, Side, WindDirection
from wsim_core.models.game import Game
from wsim_core.models.hex import HexCoord
from wsim_core.models.ship import Ship


@pytest.fixture
def base_game():
    """Create a base game for testing."""
    ship1 = Ship(
        id="ship1",
        name="HMS Victory",
        side="P1",
        bow_hex=HexCoord(col=5, row=5),
        stern_hex=HexCoord(col=5, row=6),
        facing=Facing.N,
        battle_sail_speed=4,
        guns_L=10,
        guns_R=10,
        carronades_L=0,
        carronades_R=0,
        hull=12,
        rigging=10,
        crew=10,
        marines=2,
        load_L=LoadState.ROUNDSHOT,
        load_R=LoadState.ROUNDSHOT,
    )

    ship2 = Ship(
        id="ship2",
        name="USS Constitution",
        side="P2",
        bow_hex=HexCoord(col=15, row=5),
        stern_hex=HexCoord(col=15, row=6),
        facing=Facing.S,
        battle_sail_speed=4,
        guns_L=10,
        guns_R=10,
        carronades_L=0,
        carronades_R=0,
        hull=12,
        rigging=10,
        crew=10,
        marines=2,
        load_L=LoadState.ROUNDSHOT,
        load_R=LoadState.ROUNDSHOT,
    )

    game = Game(
        id="test-game",
        scenario_id="test_scenario",
        turn_number=1,
        phase=GamePhase.PLANNING,
        map_width=25,
        map_height=20,
        wind_direction=WindDirection.SW,
        ships={"ship1": ship1, "ship2": ship2},
        turn_limit=20,
        victory_condition="first_struck",
    )

    return game


def test_victory_result_initialization():
    """Test VictoryResult initialization."""
    result = VictoryResult(game_ended=False)
    assert result.game_ended is False
    assert result.winner is None
    assert result.reason is None
    assert result.details == {}

    result_with_winner = VictoryResult(
        game_ended=True, winner="P1", reason="Test reason", details={"score": 100}
    )
    assert result_with_winner.game_ended is True
    assert result_with_winner.winner == "P1"
    assert result_with_winner.reason == "Test reason"
    assert result_with_winner.details == {"score": 100}


def test_check_first_struck_no_ships_struck(base_game):
    """Test check_first_struck when no ships struck."""
    result = check_first_struck(base_game)

    assert result.game_ended is False
    assert result.winner is None


def test_check_first_struck_p1_ship_struck(base_game):
    """Test check_first_struck when P1 ship strikes."""
    # Make P1 ship strike
    base_game.ships["ship1"].struck = True

    result = check_first_struck(base_game)

    assert result.game_ended is True
    assert result.winner == "P2"
    assert result.reason == "HMS Victory strikes her colours. P2 is victorious."


def test_check_first_struck_p2_ship_struck(base_game):
    """Test check_first_struck when P2 ship strikes."""
    # Make P2 ship strike
    base_game.ships["ship2"].struck = True

    result = check_first_struck(base_game)

    assert result.game_ended is True
    assert result.winner == "P1"
    assert result.reason == "USS Constitution strikes her colours. P1 is victorious."


def test_check_score_after_turns_not_reached(base_game):
    """Test check_score_after_turns when turn limit not reached."""
    base_game.turn_number = 10
    base_game.turn_limit = 20

    result = check_score_after_turns(base_game)

    assert result.game_ended is False


def test_check_score_after_turns_p1_wins(base_game):
    """Test check_score_after_turns at turn limit with P1 winning."""
    base_game.turn_number = 20
    base_game.turn_limit = 20
    # P1 has 12 hull, P2 has less
    base_game.ships["ship2"].hull = 8

    result = check_score_after_turns(base_game)

    assert result.game_ended is True
    assert result.winner == "P1"
    assert result.reason is not None
    assert "P1 wins on hull points" in result.reason
    assert "12 vs 8" in result.reason
    assert result.details["p1_hull"] == 12
    assert result.details["p2_hull"] == 8
    assert result.details["turn_limit"] == 20


def test_check_score_after_turns_p2_wins(base_game):
    """Test check_score_after_turns at turn limit with P2 winning."""
    base_game.turn_number = 20
    base_game.turn_limit = 20
    # P2 has more hull than P1
    base_game.ships["ship1"].hull = 6
    base_game.ships["ship2"].hull = 10

    result = check_score_after_turns(base_game)

    assert result.game_ended is True
    assert result.winner == "P2"
    assert result.reason is not None
    assert "P2 wins on hull points" in result.reason
    assert "10 vs 6" in result.reason
    assert result.details["p1_hull"] == 6
    assert result.details["p2_hull"] == 10


def test_check_score_after_turns_draw(base_game):
    """Test check_score_after_turns at turn limit with draw."""
    base_game.turn_number = 20
    base_game.turn_limit = 20
    # Equal hull
    base_game.ships["ship1"].hull = 8
    base_game.ships["ship2"].hull = 8

    result = check_score_after_turns(base_game)

    assert result.game_ended is True
    assert result.winner is None
    assert result.reason is not None
    assert "Draw" in result.reason
    assert "8 hull points" in result.reason


def test_check_score_after_turns_no_limit_set(base_game):
    """Test check_score_after_turns with no turn limit set."""
    base_game.turn_number = 50
    base_game.turn_limit = None

    result = check_score_after_turns(base_game)

    assert result.game_ended is False


def test_check_score_after_turns_multiple_ships_per_side(base_game):
    """Test check_score_after_turns with multiple ships per side."""
    # Add more ships
    ship3 = Ship(
        id="ship3",
        name="HMS Temeraire",
        side="P1",
        bow_hex=HexCoord(col=6, row=5),
        stern_hex=HexCoord(col=6, row=6),
        facing=Facing.N,
        battle_sail_speed=4,
        guns_L=10,
        guns_R=10,
        carronades_L=0,
        carronades_R=0,
        hull=10,
        rigging=10,
        crew=10,
        marines=2,
        load_L=LoadState.ROUNDSHOT,
        load_R=LoadState.ROUNDSHOT,
    )

    ship4 = Ship(
        id="ship4",
        name="USS United States",
        side="P2",
        bow_hex=HexCoord(col=16, row=5),
        stern_hex=HexCoord(col=16, row=6),
        facing=Facing.S,
        battle_sail_speed=4,
        guns_L=10,
        guns_R=10,
        carronades_L=0,
        carronades_R=0,
        hull=8,
        rigging=10,
        crew=10,
        marines=2,
        load_L=LoadState.ROUNDSHOT,
        load_R=LoadState.ROUNDSHOT,
    )

    base_game.ships["ship3"] = ship3
    base_game.ships["ship4"] = ship4
    base_game.turn_number = 20
    base_game.turn_limit = 20

    # P1 total: 12 + 10 = 22, P2 total: 12 + 8 = 20
    result = check_score_after_turns(base_game)

    assert result.game_ended is True
    assert result.winner == "P1"
    assert result.details["p1_hull"] == 22
    assert result.details["p2_hull"] == 20


def test_check_first_side_struck_two_ships_no_strikes(base_game):
    """Test check_first_side_struck_two_ships when no ships struck."""
    result = check_first_side_struck_two_ships(base_game)

    assert result.game_ended is False


def test_check_first_side_struck_two_ships_one_strike(base_game):
    """Test check_first_side_struck_two_ships with only one ship struck."""
    base_game.ships["ship1"].struck = True

    result = check_first_side_struck_two_ships(base_game)

    assert result.game_ended is False


def test_check_first_side_struck_two_ships_p1_loses(base_game):
    """Test check_first_side_struck_two_ships when P1 loses two ships."""
    # Add more ships
    ship3 = Ship(
        id="ship3",
        name="HMS Temeraire",
        side="P1",
        bow_hex=HexCoord(col=6, row=5),
        stern_hex=HexCoord(col=6, row=6),
        facing=Facing.N,
        battle_sail_speed=4,
        guns_L=10,
        guns_R=10,
        carronades_L=0,
        carronades_R=0,
        hull=12,
        rigging=10,
        crew=10,
        marines=2,
        load_L=LoadState.ROUNDSHOT,
        load_R=LoadState.ROUNDSHOT,
        struck=True,
    )

    base_game.ships["ship3"] = ship3
    base_game.ships["ship1"].struck = True

    result = check_first_side_struck_two_ships(base_game)

    assert result.game_ended is True
    assert result.winner == "P2"
    assert result.reason is not None
    assert "P1 has lost two ships" in result.reason
    assert result.details["p1_struck"] == 2
    assert result.details["p2_struck"] == 0


def test_check_first_side_struck_two_ships_p2_loses(base_game):
    """Test check_first_side_struck_two_ships when P2 loses two ships."""
    # Add more ships
    ship3 = Ship(
        id="ship3",
        name="USS United States",
        side="P2",
        bow_hex=HexCoord(col=16, row=5),
        stern_hex=HexCoord(col=16, row=6),
        facing=Facing.S,
        battle_sail_speed=4,
        guns_L=10,
        guns_R=10,
        carronades_L=0,
        carronades_R=0,
        hull=12,
        rigging=10,
        crew=10,
        marines=2,
        load_L=LoadState.ROUNDSHOT,
        load_R=LoadState.ROUNDSHOT,
        struck=True,
    )

    base_game.ships["ship3"] = ship3
    base_game.ships["ship2"].struck = True

    result = check_first_side_struck_two_ships(base_game)

    assert result.game_ended is True
    assert result.winner == "P1"
    assert result.reason is not None
    assert "P2 has lost two ships" in result.reason
    assert result.details["p1_struck"] == 0
    assert result.details["p2_struck"] == 2


def test_check_victory_condition_first_struck(base_game):
    """Test check_victory_condition dispatches to first_struck checker."""
    base_game.victory_condition = "first_struck"
    base_game.ships["ship1"].struck = True

    result = check_victory_condition(base_game)

    assert result.game_ended is True
    assert result.winner == "P2"


def test_check_victory_condition_score_after_turns(base_game):
    """Test check_victory_condition dispatches to score_after_turns checker."""
    base_game.victory_condition = "score_after_turns"
    base_game.turn_number = 20
    base_game.turn_limit = 20
    base_game.ships["ship1"].hull = 15
    base_game.ships["ship2"].hull = 8

    result = check_victory_condition(base_game)

    assert result.game_ended is True
    assert result.winner == "P1"


def test_check_victory_condition_first_side_struck_two_ships(base_game):
    """Test check_victory_condition dispatches to first_side_struck_two_ships checker."""
    base_game.victory_condition = "first_side_struck_two_ships"

    # Add another P1 ship
    ship3 = Ship(
        id="ship3",
        name="HMS Temeraire",
        side="P1",
        bow_hex=HexCoord(col=6, row=5),
        stern_hex=HexCoord(col=6, row=6),
        facing=Facing.N,
        battle_sail_speed=4,
        guns_L=10,
        guns_R=10,
        carronades_L=0,
        carronades_R=0,
        hull=12,
        rigging=10,
        crew=10,
        marines=2,
        load_L=LoadState.ROUNDSHOT,
        load_R=LoadState.ROUNDSHOT,
        struck=True,
    )

    base_game.ships["ship3"] = ship3
    base_game.ships["ship1"].struck = True

    result = check_victory_condition(base_game)

    assert result.game_ended is True
    assert result.winner == "P2"


def test_check_victory_condition_unknown_type(base_game):
    """Test check_victory_condition with unknown victory type."""
    base_game.victory_condition = "unknown_type"

    with pytest.raises(ValueError) as exc_info:
        check_victory_condition(base_game)

    assert "Unknown victory condition type" in str(exc_info.value)
    assert "unknown_type" in str(exc_info.value)


def test_create_victory_event():
    """Test create_victory_event creates proper event log entry."""
    result = VictoryResult(
        game_ended=True,
        winner="P1",
        reason="P1 wins by hull points",
        details={"p1_hull": 20, "p2_hull": 10},
    )

    event = create_victory_event(result, turn_number=15, phase=GamePhase.COMBAT)

    assert event.turn_number == 15
    assert event.phase == GamePhase.COMBAT
    assert event.event_type == "game_end"
    assert event.summary == "P1 wins by hull points"
    assert event.metadata["winner"] == "P1"
    assert event.metadata["details"] == {"p1_hull": 20, "p2_hull": 10}


def test_create_victory_event_draw():
    """Test create_victory_event for a draw."""
    result = VictoryResult(game_ended=True, winner=None, reason="Game ended in a draw")

    event = create_victory_event(result, turn_number=20, phase=GamePhase.PLANNING)

    assert event.turn_number == 20
    assert event.phase == GamePhase.PLANNING
    assert event.event_type == "game_end"
    assert event.summary == "Game ended in a draw"
    assert event.metadata["winner"] is None


def test_multiple_victory_conditions_first_struck_takes_precedence(base_game):
    """Test that first_struck is checked and ends game immediately."""
    base_game.victory_condition = "first_struck"
    base_game.turn_number = 20
    base_game.turn_limit = 20
    base_game.ships["ship1"].struck = True
    base_game.ships["ship1"].hull = 0  # Even with no hull

    result = check_victory_condition(base_game)

    # Should end by first_struck, P2 wins
    assert result.game_ended is True
    assert result.winner == "P2"
    assert result.reason is not None
    assert "strikes her colours" in result.reason


def test_score_after_turns_exact_turn_limit(base_game):
    """Test score_after_turns triggers exactly at turn limit."""
    base_game.turn_number = 20
    base_game.turn_limit = 20

    result = check_score_after_turns(base_game)

    assert result.game_ended is True


def test_score_after_turns_just_before_limit(base_game):
    """Test score_after_turns doesn't trigger before turn limit."""
    base_game.turn_number = 19
    base_game.turn_limit = 20

    result = check_score_after_turns(base_game)

    assert result.game_ended is False


def test_check_first_side_struck_two_ships_more_than_two(base_game):
    """Test check_first_side_struck_two_ships when side has more than two ships struck."""
    # Add more ships to P1
    for i in range(3, 6):
        ship = Ship(
            id=f"ship{i}",
            name=f"Ship {i}",
            side="P1",
            bow_hex=HexCoord(col=i, row=5),
            stern_hex=HexCoord(col=i, row=6),
            facing=Facing.N,
            battle_sail_speed=4,
            guns_L=10,
            guns_R=10,
            carronades_L=0,
            carronades_R=0,
            hull=12,
            rigging=10,
            crew=10,
            marines=2,
            load_L=LoadState.ROUNDSHOT,
            load_R=LoadState.ROUNDSHOT,
            struck=True,
        )
        base_game.ships[f"ship{i}"] = ship

    result = check_first_side_struck_two_ships(base_game)

    assert result.game_ended is True
    assert result.winner == "P2"
    assert result.details["p1_struck"] == 3


def test_victory_with_zero_hull_ships(base_game):
    """Test score victory calculation with zero hull ships."""
    base_game.victory_condition = "score_after_turns"
    base_game.turn_number = 20
    base_game.turn_limit = 20
    base_game.ships["ship1"].hull = 0
    base_game.ships["ship2"].hull = 5

    result = check_victory_condition(base_game)

    assert result.game_ended is True
    assert result.winner == "P2"
    assert result.details["p1_hull"] == 0
    assert result.details["p2_hull"] == 5


def test_check_first_struck_both_sides_struck_is_a_draw(base_game):
    """Ships of both sides striking in one combat phase end the game as a draw."""
    base_game.ships["ship1"].struck = True
    base_game.ships["ship2"].struck = True

    result = check_first_struck(base_game)

    assert result.game_ended is True
    assert result.winner is None
    assert result.reason == "Both sides struck: a draw"


def test_check_first_side_struck_two_ships_both_sides_is_a_draw(base_game):
    """Both sides reaching two struck ships in one combat phase is a draw."""
    for ship_id, side in (("ship3", "P1"), ("ship4", "P2")):
        base_game.ships[ship_id] = base_game.ships["ship1"].model_copy(
            update={"id": ship_id, "side": side}
        )
    for ship in base_game.ships.values():
        ship.struck = True

    result = check_first_side_struck_two_ships(base_game)

    assert result.game_ended is True
    assert result.winner is None
    assert result.reason == "Both sides lost two ships: draw"


BRITISH_AND_FRENCH = {Side.P1: Nationality.BRITISH, Side.P2: Nationality.FRENCH}


def add_struck_ship(game: Game, ship_id: str, side: str) -> None:
    """Add a struck copy of ship1 to the game on the given side."""
    game.ships[ship_id] = game.ships["ship1"].model_copy(
        update={"id": ship_id, "name": f"Ship {ship_id}", "side": side, "struck": True}
    )


@pytest.mark.parametrize(
    ("struck_id", "reason"),
    [
        ("ship1", "HMS Victory strikes her colours. The French are victorious."),
        ("ship2", "USS Constitution strikes her colours. The British are victorious."),
    ],
)
def test_first_struck_reason_names_the_victorious_nation(base_game, struck_id, reason):
    base_game.nationalities = BRITISH_AND_FRENCH
    base_game.ships[struck_id].struck = True

    assert check_first_struck(base_game).reason == reason


def test_both_sides_struck_reason_with_nationalities(base_game):
    base_game.nationalities = BRITISH_AND_FRENCH
    base_game.ships["ship1"].struck = True
    base_game.ships["ship2"].struck = True

    assert check_first_struck(base_game).reason == "Both sides struck: a draw"


@pytest.mark.parametrize(
    ("nationalities", "p1_hull", "p2_hull", "reason"),
    [
        (BRITISH_AND_FRENCH, 12, 8, "The British win on hull points: 12 vs 8"),
        (BRITISH_AND_FRENCH, 6, 10, "The French win on hull points: 10 vs 6"),
        ({}, 12, 8, "P1 wins on hull points: 12 vs 8"),
        ({}, 6, 10, "P2 wins on hull points: 10 vs 6"),
    ],
)
def test_hull_points_reason(base_game, nationalities, p1_hull, p2_hull, reason):
    base_game.nationalities = nationalities
    base_game.turn_number = base_game.turn_limit = 20
    base_game.ships["ship1"].hull = p1_hull
    base_game.ships["ship2"].hull = p2_hull

    assert check_score_after_turns(base_game).reason == reason


@pytest.mark.parametrize(
    ("nationalities", "losing_side", "reason"),
    [
        (BRITISH_AND_FRENCH, "P1", "The British have lost two ships: HMS Victory, Ship s3"),
        (BRITISH_AND_FRENCH, "P2", "The French have lost two ships: USS Constitution, Ship s3"),
        ({}, "P1", "P1 has lost two ships: HMS Victory, Ship s3"),
        ({}, "P2", "P2 has lost two ships: USS Constitution, Ship s3"),
    ],
)
def test_two_ships_lost_reason(base_game, nationalities, losing_side, reason):
    base_game.nationalities = nationalities
    base_game.ships["ship1" if losing_side == "P1" else "ship2"].struck = True
    add_struck_ship(base_game, "s3", losing_side)

    assert check_first_side_struck_two_ships(base_game).reason == reason


@pytest.mark.parametrize("nationalities", [BRITISH_AND_FRENCH, {}])
@pytest.mark.parametrize(
    ("victory_condition", "struck"),
    [
        ("first_struck", ["ship1"]),
        ("first_struck", ["ship1", "ship2"]),
        ("score_after_turns", []),
        ("first_side_struck_two_ships", ["ship1", "s3"]),
        ("first_side_struck_two_ships", ["ship1", "s3", "ship2", "s4"]),
    ],
)
def test_no_reason_shows_the_side_enum_repr(base_game, nationalities, victory_condition, struck):
    base_game.nationalities = nationalities
    base_game.victory_condition = victory_condition
    base_game.turn_number = base_game.turn_limit = 20
    base_game.ships["ship2"].hull = 5
    add_struck_ship(base_game, "s3", "P1")
    add_struck_ship(base_game, "s4", "P2")
    for ship in base_game.ships.values():
        ship.struck = ship.id in struck

    result = check_victory_condition(base_game)

    assert result.reason
    assert "Side." not in result.reason
    event = create_victory_event(result, base_game.turn_number, GamePhase.COMBAT)
    assert "Side." not in event.summary

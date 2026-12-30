"""Tests for scenario loader."""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from wsim_core.engine.movement_executor import calculate_stern_from_bow, turn_left, turn_right
from wsim_core.models.common import (
    CrewQuality,
    Facing,
    LoadState,
    Nationality,
    Side,
    WindDirection,
)
from wsim_core.models.hex import HexCoord
from wsim_core.serialization.scenario_loader import (
    ScenarioLoadError,
    initialize_game_from_scenario,
    load_scenario_from_dict,
    load_scenario_from_file,
)

SCENARIOS_DIR = Path(__file__).parent.parent.parent / "scenarios"


def test_load_valid_scenario_from_dict():
    """Test loading a valid scenario from a dictionary."""
    data = {
        "id": "test_scenario",
        "name": "Test Scenario",
        "description": "A test scenario",
        "map": {"width": 10, "height": 10},
        "wind": {"direction": "N"},
        "turn_limit": 10,
        "victory": {"type": "first_struck"},
        "ships": [
            {
                "id": "ship1",
                "side": "P1",
                "name": "Test Ship",
                "battle_sail_speed": 3,
                "start": {"bow": [5, 5], "facing": "N"},
                "guns": {"L": 10, "R": 10},
                "carronades": {"L": 0, "R": 0},
                "hull": 12,
                "rigging": 10,
                "crew": 10,
                "marines": 2,
                "initial_load": {"L": "R", "R": "R"},
            }
        ],
    }

    scenario = load_scenario_from_dict(data)

    assert scenario.id == "test_scenario"
    assert scenario.name == "Test Scenario"
    assert scenario.map.width == 10
    assert scenario.map.height == 10
    assert scenario.wind.direction == WindDirection.N
    assert scenario.turn_limit == 10
    assert len(scenario.ships) == 1
    assert scenario.ships[0].id == "ship1"
    # A scenario without sides loads with no nationality
    assert scenario.sides == {}
    assert initialize_game_from_scenario(scenario, "g").nationalities == {}


def test_load_scenario_with_optional_fields():
    """Test loading a scenario with optional fields."""
    data = {
        "id": "test_scenario",
        "name": "Test Scenario",
        "description": "A test scenario",
        "map": {"width": 10, "height": 10},
        "wind": {"direction": "N"},
        "victory": {"type": "score_after_turns", "metric": "remaining_hull"},
        "ships": [
            {
                "id": "ship1",
                "side": "P1",
                "name": "Test Ship",
                "battle_sail_speed": 3,
                "start": {"bow": [5, 5], "facing": "N"},
                "guns": {"L": 10, "R": 10},
                "hull": 12,
                "rigging": 10,
                "crew": 10,
                "marines": 2,
                "initial_load": {"L": "R", "R": "R"},
            }
        ],
    }

    scenario = load_scenario_from_dict(data)

    assert scenario.turn_limit is None
    assert scenario.ships[0].carronades.L == 0
    assert scenario.ships[0].carronades.R == 0


def test_load_scenario_missing_required_field():
    """Test that loading fails when required field is missing."""
    data = {
        "id": "test_scenario",
        "name": "Test Scenario",
        # Missing description
        "map": {"width": 10, "height": 10},
        "wind": {"direction": "N"},
        "victory": {"type": "first_struck"},
        "ships": [],
    }

    with pytest.raises(ScenarioLoadError, match="validation failed"):
        load_scenario_from_dict(data)


def test_load_scenario_invalid_wind_direction():
    """Test that loading fails with invalid wind direction."""
    data = {
        "id": "test_scenario",
        "name": "Test Scenario",
        "description": "A test scenario",
        "map": {"width": 10, "height": 10},
        "wind": {"direction": "INVALID"},
        "victory": {"type": "first_struck"},
        "ships": [],
    }

    with pytest.raises(ScenarioLoadError, match="validation failed"):
        load_scenario_from_dict(data)


@pytest.mark.parametrize("bad_facing", ["E", "W"])
def test_load_scenario_rejects_eight_way_facing(bad_facing):
    """A ship facing E or W is rejected with an error naming the field and value."""
    data = {
        "id": "test_scenario",
        "name": "Test Scenario",
        "description": "A test scenario",
        "map": {"width": 10, "height": 10},
        "wind": {"direction": "N"},
        "victory": {"type": "first_struck"},
        "ships": [
            {
                "id": "ship1",
                "side": "P1",
                "name": "Test Ship",
                "battle_sail_speed": 3,
                "start": {"bow": [5, 5], "facing": bad_facing},
                "guns": {"L": 10, "R": 10},
                "hull": 12,
                "rigging": 10,
                "crew": 10,
                "marines": 2,
                "initial_load": {"L": "R", "R": "R"},
            }
        ],
    }

    with pytest.raises(ScenarioLoadError) as exc_info:
        load_scenario_from_dict(data)

    message = str(exc_info.value)
    assert "ships.0.start.facing" in message
    assert f"'{bad_facing}'" in message


@pytest.mark.parametrize("bad_wind", ["E", "W"])
def test_load_scenario_rejects_eight_way_wind(bad_wind):
    """A wind from E or W is rejected with an error naming the field and value."""
    data = {
        "id": "test_scenario",
        "name": "Test Scenario",
        "description": "A test scenario",
        "map": {"width": 10, "height": 10},
        "wind": {"direction": bad_wind},
        "victory": {"type": "first_struck"},
        "ships": [],
    }

    with pytest.raises(ScenarioLoadError) as exc_info:
        load_scenario_from_dict(data)

    message = str(exc_info.value)
    assert "wind.direction" in message
    assert f"'{bad_wind}'" in message


def test_load_scenario_duplicate_ship_ids():
    """Test that loading fails when ship IDs are not unique."""
    data = {
        "id": "test_scenario",
        "name": "Test Scenario",
        "description": "A test scenario",
        "map": {"width": 10, "height": 10},
        "wind": {"direction": "N"},
        "victory": {"type": "first_struck"},
        "ships": [
            {
                "id": "ship1",
                "side": "P1",
                "name": "Test Ship 1",
                "battle_sail_speed": 3,
                "start": {"bow": [5, 5], "facing": "N"},
                "guns": {"L": 10, "R": 10},
                "hull": 12,
                "rigging": 10,
                "crew": 10,
                "marines": 2,
                "initial_load": {"L": "R", "R": "R"},
            },
            {
                "id": "ship1",  # Duplicate ID
                "side": "P2",
                "name": "Test Ship 2",
                "battle_sail_speed": 3,
                "start": {"bow": [6, 6], "facing": "S"},
                "guns": {"L": 10, "R": 10},
                "hull": 12,
                "rigging": 10,
                "crew": 10,
                "marines": 2,
                "initial_load": {"L": "R", "R": "R"},
            },
        ],
    }

    with pytest.raises(ScenarioLoadError, match="Duplicate ship IDs"):
        load_scenario_from_dict(data)


def test_load_scenario_ship_out_of_bounds():
    """Test that loading fails when ship starts outside map bounds."""
    data = {
        "id": "test_scenario",
        "name": "Test Scenario",
        "description": "A test scenario",
        "map": {"width": 10, "height": 10},
        "wind": {"direction": "N"},
        "victory": {"type": "first_struck"},
        "ships": [
            {
                "id": "ship1",
                "side": "P1",
                "name": "Test Ship",
                "battle_sail_speed": 3,
                "start": {"bow": [15, 15], "facing": "N"},  # Out of bounds
                "guns": {"L": 10, "R": 10},
                "hull": 12,
                "rigging": 10,
                "crew": 10,
                "marines": 2,
                "initial_load": {"L": "R", "R": "R"},
            }
        ],
    }

    with pytest.raises(ScenarioLoadError, match="outside map bounds"):
        load_scenario_from_dict(data)


def test_load_scenario_from_file():
    """Test loading a scenario from a JSON file."""
    data = {
        "id": "test_scenario",
        "name": "Test Scenario",
        "description": "A test scenario",
        "map": {"width": 10, "height": 10},
        "wind": {"direction": "N"},
        "victory": {"type": "first_struck"},
        "ships": [
            {
                "id": "ship1",
                "side": "P1",
                "name": "Test Ship",
                "battle_sail_speed": 3,
                "start": {"bow": [5, 5], "facing": "N"},
                "guns": {"L": 10, "R": 10},
                "hull": 12,
                "rigging": 10,
                "crew": 10,
                "marines": 2,
                "initial_load": {"L": "R", "R": "R"},
            }
        ],
    }

    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(data, f)
        temp_path = f.name

    try:
        scenario = load_scenario_from_file(temp_path)
        assert scenario.id == "test_scenario"
    finally:
        Path(temp_path).unlink()


def test_load_scenario_from_nonexistent_file():
    """Test that loading fails when file doesn't exist."""
    with pytest.raises(ScenarioLoadError, match="not found"):
        load_scenario_from_file("/nonexistent/path.json")


def test_load_scenario_from_directory():
    """Test that loading fails when path is a directory, not a file."""
    with (
        tempfile.TemporaryDirectory() as tmpdir,
        pytest.raises(ScenarioLoadError, match="not a file"),
    ):
        load_scenario_from_file(tmpdir)


def test_load_scenario_from_invalid_json_file():
    """Test that loading fails when JSON is malformed."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        f.write("{ invalid json }")
        temp_path = f.name

    try:
        with pytest.raises(ScenarioLoadError, match="Invalid JSON"):
            load_scenario_from_file(temp_path)
    finally:
        Path(temp_path).unlink()


def test_load_scenario_oserror_on_read():
    """Test that OSError during file read is handled properly."""
    # Create a temporary file that exists (so the file existence check passes)
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        f.write('{"test": "data"}')
        temp_path = Path(f.name)

    try:
        # Mock the open function to raise OSError when reading
        with (
            patch("builtins.open", side_effect=OSError("Permission denied")),
            pytest.raises(ScenarioLoadError, match="Failed to read scenario file"),
        ):
            load_scenario_from_file(temp_path)
    finally:
        temp_path.unlink()


def test_initialize_game_from_scenario():
    """Test initializing a game from a scenario."""
    data = {
        "id": "test_scenario",
        "name": "Test Scenario",
        "description": "A test scenario",
        "map": {"width": 10, "height": 10},
        "wind": {"direction": "N"},
        "turn_limit": 10,
        "victory": {"type": "first_struck"},
        "ships": [
            {
                "id": "ship1",
                "side": "P1",
                "name": "Test Ship 1",
                "battle_sail_speed": 3,
                "start": {"bow": [5, 5], "facing": "SE"},
                "guns": {"L": 10, "R": 10},
                "carronades": {"L": 2, "R": 2},
                "hull": 12,
                "rigging": 10,
                "crew": 10,
                "marines": 2,
                "initial_load": {"L": "R", "R": "E"},
            },
            {
                "id": "ship2",
                "side": "P2",
                "name": "Test Ship 2",
                "battle_sail_speed": 4,
                "start": {"bow": [8, 8], "facing": "NW"},
                "guns": {"L": 8, "R": 8},
                "hull": 10,
                "rigging": 8,
                "crew": 8,
                "marines": 1,
                "initial_load": {"L": "R", "R": "R"},
            },
        ],
    }

    scenario = load_scenario_from_dict(data)
    game = initialize_game_from_scenario(scenario, "game123")

    assert game.id == "game123"
    assert game.scenario_id == "test_scenario"
    assert game.turn_number == 1
    assert game.map_width == 10
    assert game.map_height == 10
    assert game.wind_direction == WindDirection.N
    assert game.turn_limit == 10
    assert game.victory_condition == "first_struck"
    assert len(game.ships) == 2

    # Check first ship
    ship1 = game.ships["ship1"]
    assert ship1.id == "ship1"
    assert ship1.name == "Test Ship 1"
    assert ship1.side == Side.P1
    assert ship1.bow_hex == HexCoord(col=5, row=5)
    assert ship1.stern_hex == HexCoord(col=4, row=5)  # NW from bow when facing SE
    assert ship1.facing == Facing.SE
    assert ship1.battle_sail_speed == 3
    assert ship1.guns_L == 10
    assert ship1.guns_R == 10
    assert ship1.carronades_L == 2
    assert ship1.carronades_R == 2
    assert ship1.hull == 12
    assert ship1.rigging == 10
    assert ship1.crew == 10
    assert ship1.marines == 2
    assert ship1.load_L == LoadState.ROUNDSHOT
    assert ship1.load_R == LoadState.EMPTY
    assert ship1.fouled_with == {}
    assert ship1.struck is False
    assert ship1.turns_without_bow_advance == 0

    # Check second ship
    ship2 = game.ships["ship2"]
    assert ship2.id == "ship2"
    assert ship2.side == Side.P2
    assert ship2.bow_hex == HexCoord(col=8, row=8)
    assert ship2.stern_hex == HexCoord(col=9, row=8)  # SE from bow when facing NW
    assert ship2.facing == Facing.NW


def test_stern_calculation_all_directions():
    """Test stern hex calculation for all facing directions."""
    data = {
        "id": "test_scenario",
        "name": "Test Scenario",
        "description": "A test scenario",
        "map": {"width": 20, "height": 20},
        "wind": {"direction": "N"},
        "victory": {"type": "first_struck"},
        "ships": [
            {
                "id": f"ship_{facing.lower()}",
                "side": "P1",
                "name": f"Ship {facing}",
                "battle_sail_speed": 3,
                "start": {"bow": [10, 10], "facing": facing},
                "guns": {"L": 10, "R": 10},
                "hull": 12,
                "rigging": 10,
                "crew": 10,
                "marines": 2,
                "initial_load": {"L": "R", "R": "R"},
            }
            for facing in ["N", "NE", "SE", "S", "SW", "NW"]
        ],
    }

    scenario = load_scenario_from_dict(data)
    game = initialize_game_from_scenario(scenario, "game123")

    # Expected stern positions relative to bow at (10, 10), an even column (odd-q)
    expected_sterns = {
        "N": (10, 11),  # South
        "NE": (9, 10),  # Southwest
        "SE": (9, 9),  # Northwest
        "S": (10, 9),  # North
        "SW": (11, 9),  # Northeast
        "NW": (11, 10),  # Southeast
    }

    for facing, (expected_col, expected_row) in expected_sterns.items():
        ship = game.ships[f"ship_{facing.lower()}"]
        assert ship.stern_hex.col == expected_col, f"Failed for {facing} facing (col)"
        assert ship.stern_hex.row == expected_row, f"Failed for {facing} facing (row)"


def test_load_real_scenario_frigate_duel():
    """Test loading the real Frigate Duel scenario."""
    scenario_path = Path(__file__).parent.parent.parent / "scenarios" / "mvp_frigate_duel_v1.json"

    if scenario_path.exists():
        scenario = load_scenario_from_file(scenario_path)
        assert scenario.id == "mvp_frigate_duel_v1"
        assert scenario.name == "Frigate Duel"
        assert len(scenario.ships) == 2
        assert scenario.map.width == 25
        assert scenario.map.height == 20

        # Initialize game to ensure it works
        game = initialize_game_from_scenario(scenario, "test_game")
        assert len(game.ships) == 2


def test_load_real_scenario_crossing_paths():
    """Test loading the real Crossing Paths scenario."""
    scenario_path = Path(__file__).parent.parent.parent / "scenarios" / "mvp_crossing_paths_v1.json"

    if scenario_path.exists():
        scenario = load_scenario_from_file(scenario_path)
        assert scenario.id == "mvp_crossing_paths_v1"
        assert scenario.name == "Crossing Paths"
        assert len(scenario.ships) == 4
        assert scenario.map.width == 80
        assert scenario.map.height == 20

        # Initialize game to ensure it works
        game = initialize_game_from_scenario(scenario, "test_game")
        assert len(game.ships) == 4


def test_load_real_scenario_two_ship_line_battle():
    """Test loading the real Two-Ship Line Battle scenario."""
    scenario_path = (
        Path(__file__).parent.parent.parent / "scenarios" / "mvp_two_ship_line_battle_v1.json"
    )

    if scenario_path.exists():
        scenario = load_scenario_from_file(scenario_path)
        assert scenario.id == "mvp_two_ship_line_battle_v1"
        assert scenario.name == "Two-Ship Line Battle"
        assert len(scenario.ships) == 4
        assert scenario.map.width == 28
        assert scenario.map.height == 18

        # Initialize game to ensure it works
        game = initialize_game_from_scenario(scenario, "test_game")
        assert len(game.ships) == 4


def test_load_scenario_from_file_with_validation_error():
    """Test that load_scenario_from_file handles ValidationError correctly."""
    # Create a temporary JSON file with invalid scenario data (missing required field)
    data = {
        "id": "test_scenario",
        "name": "Test Scenario",
        # Missing "description" field which is required
        "map": {"width": 10, "height": 10},
        "wind": {"direction": "N"},
        "victory": {"type": "first_struck"},
        "ships": [],
    }

    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(data, f)
        temp_file = f.name

    try:
        with pytest.raises(ScenarioLoadError, match="validation failed"):
            load_scenario_from_file(temp_file)
    finally:
        Path(temp_file).unlink()


def test_load_scenario_from_file_with_value_error_duplicate_ids():
    """Test that load_scenario_from_file handles ValueError from duplicate ship IDs."""
    # Create a temporary JSON file with duplicate ship IDs
    data = {
        "id": "test_scenario",
        "name": "Test Scenario",
        "description": "A test scenario",
        "map": {"width": 10, "height": 10},
        "wind": {"direction": "N"},
        "victory": {"type": "first_struck"},
        "ships": [
            {
                "id": "ship1",
                "side": "P1",
                "name": "Test Ship 1",
                "battle_sail_speed": 3,
                "start": {"bow": [5, 5], "facing": "N"},
                "guns": {"L": 10, "R": 10},
                "hull": 12,
                "rigging": 10,
                "crew": 10,
                "marines": 2,
                "initial_load": {"L": "R", "R": "R"},
            },
            {
                "id": "ship1",  # Duplicate ID
                "side": "P2",
                "name": "Test Ship 2",
                "battle_sail_speed": 3,
                "start": {"bow": [6, 6], "facing": "S"},
                "guns": {"L": 10, "R": 10},
                "hull": 12,
                "rigging": 10,
                "crew": 10,
                "marines": 2,
                "initial_load": {"L": "R", "R": "R"},
            },
        ],
    }

    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(data, f)
        temp_file = f.name

    try:
        with pytest.raises(ScenarioLoadError, match="Duplicate ship IDs"):
            load_scenario_from_file(temp_file)
    finally:
        Path(temp_file).unlink()


def test_load_scenario_from_file_with_value_error_out_of_bounds():
    """Test that load_scenario_from_file handles ValueError from ship out of bounds."""
    # Create a temporary JSON file with ship out of bounds
    data = {
        "id": "test_scenario",
        "name": "Test Scenario",
        "description": "A test scenario",
        "map": {"width": 10, "height": 10},
        "wind": {"direction": "N"},
        "victory": {"type": "first_struck"},
        "ships": [
            {
                "id": "ship1",
                "side": "P1",
                "name": "Test Ship",
                "battle_sail_speed": 3,
                "start": {"bow": [15, 15], "facing": "N"},  # Out of bounds
                "guns": {"L": 10, "R": 10},
                "hull": 12,
                "rigging": 10,
                "crew": 10,
                "marines": 2,
                "initial_load": {"L": "R", "R": "R"},
            }
        ],
    }

    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(data, f)
        temp_file = f.name

    try:
        with pytest.raises(ScenarioLoadError, match="outside map bounds"):
            load_scenario_from_file(temp_file)
    finally:
        Path(temp_file).unlink()


@pytest.mark.parametrize(
    "scenario_path", sorted(SCENARIOS_DIR.glob("*.json")), ids=lambda p: p.name
)
def test_every_starting_stern_is_on_the_ship_axis(scenario_path):
    """Every ship in every scenario starts with its stern directly behind its bow."""
    scenario = load_scenario_from_file(scenario_path)
    game = initialize_game_from_scenario(scenario, "stern-check")

    assert game.ships
    for ship in game.ships.values():
        assert ship.stern_hex == calculate_stern_from_bow(ship.bow_hex, ship.facing), ship.id


@pytest.mark.parametrize(
    ("file_name", "wind", "facings"),
    [
        (
            "mvp_frigate_duel_v1.json",
            "SW",
            {"p1_frigate_1": "SE", "p2_frigate_1": "N"},
        ),
        (
            "mvp_two_ship_line_battle_v1.json",
            "N",
            {"p1_frigate_1": "SE", "p1_brig_1": "SE", "p2_frigate_1": "SW", "p2_brig_1": "SW"},
        ),
        (
            "mvp_crossing_paths_v1.json",
            "N",
            {"p1_sloop_1": "SE", "p1_sloop_2": "SE", "p2_sloop_1": "SW", "p2_sloop_2": "SW"},
        ),
    ],
)
def test_scenarios_start_every_ship_in_attitude_a(file_name, wind, facings):
    """Every ship starts two facing steps (120 degrees) from the wind: attitude A."""
    scenario = load_scenario_from_file(SCENARIOS_DIR / file_name)

    assert scenario.wind.direction == WindDirection(wind)
    assert {ship.id: ship.start.facing.value for ship in scenario.ships} == facings

    from_wind = Facing(scenario.wind.direction.value)
    attitude_a = {turn_left(turn_left(from_wind)), turn_right(turn_right(from_wind))}
    for ship in scenario.ships:
        assert ship.start.facing in attitude_a, ship.id


@pytest.mark.parametrize(
    "file_name",
    [
        "mvp_frigate_duel_v1.json",
        "mvp_two_ship_line_battle_v1.json",
        "mvp_crossing_paths_v1.json",
    ],
)
def test_scenarios_set_british_against_french(file_name):
    """Each scenario has P1 fly British colours and P2 French, and the game keeps them."""
    scenario = load_scenario_from_file(SCENARIOS_DIR / file_name)

    game = initialize_game_from_scenario(scenario, "test_game")

    assert game.nationalities == {Side.P1: Nationality.BRITISH, Side.P2: Nationality.FRENCH}


@pytest.mark.parametrize(
    ("file_name", "names"),
    [
        ("mvp_frigate_duel_v1.json", ["HMS Swift", "Vengeur"]),
        ("mvp_two_ship_line_battle_v1.json", ["HMS Arrow", "HMS Kite", "Tempete", "Mouche"]),
        ("mvp_crossing_paths_v1.json", ["HMS Lark", "HMS Wren", "Alouette", "Fauvette"]),
    ],
)
def test_scenario_ship_names(file_name, names):
    """British ships keep the HMS prefix; French ships carry no prefix."""
    scenario = load_scenario_from_file(SCENARIOS_DIR / file_name)

    assert [ship.name for ship in scenario.ships] == names


def test_load_scenario_rejects_unknown_nationality():
    with pytest.raises(ScenarioLoadError):
        load_scenario_from_dict(
            {
                "id": "s",
                "name": "S",
                "description": "",
                "map": {"width": 5, "height": 5},
                "wind": {"direction": "N"},
                "victory": {"type": "first_struck"},
                "sides": {"P1": {"nationality": "spanish"}},
                "ships": [],
            }
        )


def _frigate_duel_with_sides(sides: dict) -> dict:
    data = json.loads((SCENARIOS_DIR / "mvp_frigate_duel_v1.json").read_text())
    data["sides"] = sides
    return data


def test_load_scenario_rejects_both_sides_same_nationality():
    """A Duel with two British sides fails to load, from a dict and from a file."""
    data = _frigate_duel_with_sides(
        {"P1": {"nationality": "british"}, "P2": {"nationality": "british"}}
    )

    with pytest.raises(ScenarioLoadError, match="same nationality"):
        load_scenario_from_dict(data)

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "both_british.json"
        path.write_text(json.dumps(data))
        with pytest.raises(ScenarioLoadError, match="same nationality"):
            load_scenario_from_file(path)


def test_load_scenario_with_one_side_without_nationality():
    """A scenario that gives only one side a nationality still loads."""
    scenario = load_scenario_from_dict(_frigate_duel_with_sides({"P1": {"nationality": "british"}}))

    game = initialize_game_from_scenario(scenario, "test_game")

    assert game.nationalities == {Side.P1: Nationality.BRITISH}


def _frigate_duel_data() -> dict:
    return json.loads((SCENARIOS_DIR / "mvp_frigate_duel_v1.json").read_text())


def test_frigate_duel_crew_quality_follows_nation():
    """HMS Swift takes the British default (crack) and Vengeur the French one (average)."""
    scenario = load_scenario_from_file(SCENARIOS_DIR / "mvp_frigate_duel_v1.json")

    game = initialize_game_from_scenario(scenario, "test_game")

    assert game.ships["p1_frigate_1"].crew_quality == CrewQuality.CRACK
    assert game.ships["p2_frigate_1"].crew_quality == CrewQuality.AVERAGE


def test_new_game_ships_have_not_fired_either_broadside():
    """Each broadside of a new game is still due its Initial Broadside."""
    scenario = load_scenario_from_file(SCENARIOS_DIR / "mvp_frigate_duel_v1.json")

    game = initialize_game_from_scenario(scenario, "test_game")

    assert all(not ship.fired_L and not ship.fired_R for ship in game.ships.values())


def test_scenario_crew_quality_override_wins_over_nation_default():
    data = _frigate_duel_data()
    data["ships"][0]["crew_quality"] = "poor"
    data["ships"][1]["crew_quality"] = "elite"

    game = initialize_game_from_scenario(load_scenario_from_dict(data), "test_game")

    assert game.ships["p1_frigate_1"].crew_quality == CrewQuality.POOR
    assert game.ships["p2_frigate_1"].crew_quality == CrewQuality.ELITE


def test_crew_quality_is_average_for_a_side_without_nationality():
    scenario = load_scenario_from_dict(_frigate_duel_with_sides({}))

    game = initialize_game_from_scenario(scenario, "test_game")

    assert game.ships["p1_frigate_1"].crew_quality == CrewQuality.AVERAGE


def test_load_scenario_rejects_unknown_crew_quality():
    data = _frigate_duel_data()
    data["ships"][0]["crew_quality"] = "legendary"

    with pytest.raises(ScenarioLoadError):
        load_scenario_from_dict(data)

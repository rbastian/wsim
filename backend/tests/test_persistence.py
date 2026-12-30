"""Tests for game persistence functionality."""

import json
import tempfile
from pathlib import Path

import pytest

from wsim_core.models.common import (
    Broadside,
    CrewQuality,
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
from wsim_core.serialization.game_persistence import GamePersistence


@pytest.fixture
def temp_save_dir():
    """Create temporary directory for test saves."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def sample_game():
    """Create a sample game for testing."""
    ship1 = Ship(
        id="ship1",
        name="Test Ship 1",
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
        name="Test Ship 2",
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
        id="test-game-123",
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


def test_persistence_init(temp_save_dir):
    """Test GamePersistence initialization."""
    persistence = GamePersistence(temp_save_dir)
    assert persistence.save_directory == temp_save_dir
    assert temp_save_dir.exists()


def test_persistence_creates_directory():
    """Test that GamePersistence creates save directory if missing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        save_path = Path(tmpdir) / "new_directory" / "saves"
        _ = GamePersistence(save_path)
        assert save_path.exists()


def test_save_game(temp_save_dir, sample_game):
    """Test saving a game to JSON."""
    persistence = GamePersistence(temp_save_dir)

    file_path = persistence.save_game(sample_game)

    assert file_path.exists()
    assert file_path.name == f"{sample_game.id}.json"
    assert file_path.parent == temp_save_dir


def test_save_game_creates_valid_json(temp_save_dir, sample_game):
    """Test that saved game is valid JSON."""
    persistence = GamePersistence(temp_save_dir)

    file_path = persistence.save_game(sample_game)

    with open(file_path) as f:
        data = json.load(f)

    assert data["id"] == sample_game.id
    assert data["scenario_id"] == sample_game.scenario_id
    assert data["turn_number"] == sample_game.turn_number
    assert "ship1" in data["ships"]
    assert "ship2" in data["ships"]


def test_load_game(temp_save_dir, sample_game):
    """Test loading a game from JSON."""
    persistence = GamePersistence(temp_save_dir)

    # Save first
    persistence.save_game(sample_game)

    # Load
    loaded_game = persistence.load_game(sample_game.id)

    assert loaded_game.id == sample_game.id
    assert loaded_game.scenario_id == sample_game.scenario_id
    assert loaded_game.turn_number == sample_game.turn_number
    assert loaded_game.phase == sample_game.phase
    assert len(loaded_game.ships) == len(sample_game.ships)


def test_load_game_preserves_ship_data(temp_save_dir, sample_game):
    """Test that loading preserves all ship data."""
    persistence = GamePersistence(temp_save_dir)

    persistence.save_game(sample_game)
    loaded_game = persistence.load_game(sample_game.id)

    ship1_original = sample_game.ships["ship1"]
    ship1_loaded = loaded_game.ships["ship1"]

    assert ship1_loaded.id == ship1_original.id
    assert ship1_loaded.name == ship1_original.name
    assert ship1_loaded.side == ship1_original.side
    assert ship1_loaded.bow_hex == ship1_original.bow_hex
    assert ship1_loaded.stern_hex == ship1_original.stern_hex
    assert ship1_loaded.facing == ship1_original.facing
    assert ship1_loaded.hull == ship1_original.hull
    assert ship1_loaded.rigging == ship1_original.rigging
    assert ship1_loaded.crew == ship1_original.crew
    assert ship1_loaded.marines == ship1_original.marines


def test_load_game_without_track_maxima(temp_save_dir, sample_game):
    """A saved game written before the max fields existed loads with max = current."""
    persistence = GamePersistence(temp_save_dir)
    file_path = persistence.save_game(sample_game)

    data = json.loads(file_path.read_text())
    for ship in data["ships"].values():
        for field in ("hull_max", "rigging_max", "crew_max", "marines_max"):
            del ship[field]
        ship["hull"] = 7
    file_path.write_text(json.dumps(data))

    loaded_ship = persistence.load_game(sample_game.id).ships["ship1"]

    assert loaded_ship.hull_max == 7
    assert loaded_ship.rigging_max == loaded_ship.rigging
    assert loaded_ship.crew_max == loaded_ship.crew
    assert loaded_ship.marines_max == loaded_ship.marines


def test_load_game_without_crew_quality(temp_save_dir, sample_game):
    """A saved game written before crew quality existed loads its ships as average."""
    persistence = GamePersistence(temp_save_dir)
    file_path = persistence.save_game(sample_game)

    data = json.loads(file_path.read_text())
    for ship in data["ships"].values():
        del ship["crew_quality"]
    file_path.write_text(json.dumps(data))

    loaded = persistence.load_game(sample_game.id)

    assert all(ship.crew_quality == CrewQuality.AVERAGE for ship in loaded.ships.values())


def test_load_game_keeps_crew_quality(temp_save_dir, sample_game):
    persistence = GamePersistence(temp_save_dir)
    sample_game.ships["ship1"].crew_quality = CrewQuality.CRACK
    persistence.save_game(sample_game)

    assert persistence.load_game(sample_game.id).ships["ship1"].crew_quality == CrewQuality.CRACK


def test_load_game_without_nationalities(temp_save_dir, sample_game):
    """A saved game written before nationalities existed loads with none."""
    persistence = GamePersistence(temp_save_dir)
    file_path = persistence.save_game(sample_game)

    data = json.loads(file_path.read_text())
    del data["nationalities"]
    file_path.write_text(json.dumps(data))

    assert persistence.load_game(sample_game.id).nationalities == {}


def test_load_game_keeps_nationalities(temp_save_dir, sample_game):
    persistence = GamePersistence(temp_save_dir)
    sample_game.nationalities = {Side.P1: Nationality.BRITISH, Side.P2: Nationality.FRENCH}
    persistence.save_game(sample_game)

    loaded = persistence.load_game(sample_game.id)

    assert loaded.nationalities == {Side.P1: Nationality.BRITISH, Side.P2: Nationality.FRENCH}


def test_load_nonexistent_game(temp_save_dir):
    """Test loading a game that doesn't exist."""
    persistence = GamePersistence(temp_save_dir)

    with pytest.raises(FileNotFoundError):
        persistence.load_game("nonexistent-game")


def test_delete_saved_game(temp_save_dir, sample_game):
    """Test deleting a saved game."""
    persistence = GamePersistence(temp_save_dir)

    file_path = persistence.save_game(sample_game)
    assert file_path.exists()

    persistence.delete_saved_game(sample_game.id)
    assert not file_path.exists()


def test_delete_nonexistent_game(temp_save_dir):
    """Test deleting a game that doesn't exist."""
    persistence = GamePersistence(temp_save_dir)

    with pytest.raises(FileNotFoundError):
        persistence.delete_saved_game("nonexistent-game")


def test_list_saved_games_empty(temp_save_dir):
    """Test listing saved games when directory is empty."""
    persistence = GamePersistence(temp_save_dir)

    game_ids = persistence.list_saved_games()
    assert game_ids == []


def test_list_saved_games(temp_save_dir, sample_game):
    """Test listing saved games."""
    persistence = GamePersistence(temp_save_dir)

    # Save multiple games
    persistence.save_game(sample_game)

    game2 = sample_game.model_copy(deep=True)
    game2.id = "test-game-456"
    persistence.save_game(game2)

    game_ids = persistence.list_saved_games()
    assert len(game_ids) == 2
    assert sample_game.id in game_ids
    assert game2.id in game_ids


def test_game_exists(temp_save_dir, sample_game):
    """Test checking if game file exists."""
    persistence = GamePersistence(temp_save_dir)

    assert not persistence.game_exists(sample_game.id)

    persistence.save_game(sample_game)
    assert persistence.game_exists(sample_game.id)

    persistence.delete_saved_game(sample_game.id)
    assert not persistence.game_exists(sample_game.id)


def test_save_all_games(temp_save_dir, sample_game):
    """Test saving multiple games at once."""
    persistence = GamePersistence(temp_save_dir)

    game2 = sample_game.model_copy(deep=True)
    game2.id = "test-game-456"

    game3 = sample_game.model_copy(deep=True)
    game3.id = "test-game-789"

    saved_paths = persistence.save_all_games([sample_game, game2, game3])

    assert len(saved_paths) == 3
    assert all(p.exists() for p in saved_paths)


def test_load_all_games(temp_save_dir, sample_game):
    """Test loading all saved games."""
    persistence = GamePersistence(temp_save_dir)

    # Save multiple games
    game2 = sample_game.model_copy(deep=True)
    game2.id = "test-game-456"

    persistence.save_game(sample_game)
    persistence.save_game(game2)

    # Load all
    loaded_games = persistence.load_all_games()

    assert len(loaded_games) == 2
    game_ids = {g.id for g in loaded_games}
    assert sample_game.id in game_ids
    assert game2.id in game_ids


def test_clear_all_saved_games(temp_save_dir, sample_game):
    """Test clearing all saved games."""
    persistence = GamePersistence(temp_save_dir)

    # Save multiple games
    game2 = sample_game.model_copy(deep=True)
    game2.id = "test-game-456"

    persistence.save_game(sample_game)
    persistence.save_game(game2)

    assert len(persistence.list_saved_games()) == 2

    count = persistence.clear_all_saved_games()
    assert count == 2
    assert len(persistence.list_saved_games()) == 0


def test_save_game_with_event_log(temp_save_dir, sample_game):
    """Test saving game with event log entries."""
    from wsim_core.models.events import EventLogEntry

    persistence = GamePersistence(temp_save_dir)

    # Add event to game
    event = EventLogEntry(
        turn_number=1,
        phase=GamePhase.MOVEMENT,
        event_type="movement",
        summary="Ship moved",
    )
    sample_game.add_event(event)

    persistence.save_game(sample_game)
    loaded_game = persistence.load_game(sample_game.id)

    assert len(loaded_game.event_log) == 1
    assert loaded_game.event_log[0].summary == "Ship moved"


def test_save_game_preserves_optional_fields(temp_save_dir, sample_game):
    """Test that optional fields are preserved."""
    persistence = GamePersistence(temp_save_dir)

    # Set optional fields
    sample_game.game_ended = True
    sample_game.winner = "P1"

    persistence.save_game(sample_game)
    loaded_game = persistence.load_game(sample_game.id)

    assert loaded_game.game_ended is True
    assert loaded_game.winner == "P1"


def test_roundtrip_multiple_times(temp_save_dir, sample_game):
    """Test saving and loading multiple times."""
    persistence = GamePersistence(temp_save_dir)

    # Save and load multiple times
    for i in range(3):
        sample_game.turn_number = i + 1
        persistence.save_game(sample_game)
        loaded_game = persistence.load_game(sample_game.id)
        assert loaded_game.turn_number == i + 1


@pytest.mark.parametrize(
    ("path", "bad_value"),
    [(("ships", "ship1", "facing"), "E"), (("wind_direction",), "W")],
)
def test_load_game_with_old_eight_way_direction_fails(temp_save_dir, sample_game, path, bad_value):
    """A saved game with an E or W facing or wind fails to load with a clear error."""
    persistence = GamePersistence(temp_save_dir)
    file_path = persistence.save_game(sample_game)

    data = json.loads(file_path.read_text(encoding="utf-8"))
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = bad_value
    file_path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError) as exc_info:
        persistence.load_game(sample_game.id)

    message = str(exc_info.value)
    assert ".".join(path) in message
    assert f"'{bad_value}'" in message


def test_load_game_without_simultaneous_fire_fields_uses_defaults(temp_save_dir, sample_game):
    """A game saved before pending_broadsides and combat_done loads with their defaults."""
    persistence = GamePersistence(temp_save_dir)
    file_path = persistence.save_game(sample_game)
    data = json.loads(file_path.read_text(encoding="utf-8"))
    del data["pending_broadsides"]
    del data["combat_done"]
    file_path.write_text(json.dumps(data), encoding="utf-8")

    loaded_game = persistence.load_game(sample_game.id)

    assert loaded_game.pending_broadsides == []
    assert loaded_game.combat_done == {"P1": False, "P2": False}


def test_load_game_saved_mid_combat_in_the_old_hit_format(temp_save_dir, sample_game):
    """A pending broadside saved before the Hit Tables (hits by aim) loads as hit counts."""
    persistence = GamePersistence(temp_save_dir)
    file_path = persistence.save_game(sample_game)
    data = json.loads(file_path.read_text(encoding="utf-8"))
    ship_ids = list(data["ships"])
    data["phase"] = "combat"
    data["pending_broadsides"] = [
        {
            "firing_ship_id": ship_ids[0],
            "broadside": "L",
            "target_ship_id": ship_ids[1],
            "aim": aim,
            "hits": 3,
            "crew_casualties": 2,
            "gun_damage": 1,
            "range": 2,
            "range_bracket": "short",
        }
        for aim in ("hull", "rigging")
    ]
    for ship in data["ships"].values():
        del ship["fired_L"]
        del ship["fired_R"]
    file_path.write_text(json.dumps(data), encoding="utf-8")

    loaded_game = persistence.load_game(sample_game.id)

    hull_shot, rigging_shot = loaded_game.pending_broadsides
    assert (hull_shot.hull_hits, hull_shot.rigging_hits) == (3, 0)
    assert (rigging_shot.hull_hits, rigging_shot.rigging_hits) == (0, 3)
    assert (hull_shot.crew_hits, hull_shot.gun_hits, hull_shot.range) == (2, 1, 2)
    assert hull_shot.gun_broadside == Broadside.L
    assert hull_shot.final_table is None
    assert all(ship.fired_L and ship.fired_R for ship in loaded_game.ships.values())

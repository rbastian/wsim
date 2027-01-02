"""Tests for the wsim-play command line harness."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import wsim_api.store as store_module
from wsim_api.persistent_store import PersistentGameStore
from wsim_core.engine.legal_moves import legal_moves
from wsim_core.models.common import Facing, GamePhase, LoadState
from wsim_core.models.game import Game
from wsim_core.models.hex import HexCoord
from wsim_play import cli

BACKEND_DIR = Path(__file__).parent.parent
SCENARIO = "mvp_frigate_duel_v1"
P1_SHIP = "p1_frigate_1"
P2_SHIP = "p2_frigate_1"


def run(capsys, games_dir: Path, *args: str) -> tuple[int, str, str]:
    """Run the CLI in-process; return the exit code, stdout and stderr."""
    code = cli.main(["--games-dir", str(games_dir), *args])
    out, err = capsys.readouterr()
    return code, out, err


def run_json(capsys, games_dir: Path, *args: str) -> tuple[int, dict]:
    """Run the CLI with --json; return the exit code and the parsed stdout."""
    code, out, err = run(capsys, games_dir, "--json", *args)
    assert err == ""
    return code, json.loads(out)


def new_game(capsys, games_dir: Path, *extra: str) -> str:
    """Create a frigate duel game and return its id."""
    code, data = run_json(capsys, games_dir, "new", SCENARIO, *extra)
    assert code == 0
    return data["game_id"]


def stored(games_dir: Path, game_id: str) -> Game:
    """The game as saved in the games directory."""
    game = PersistentGameStore(save_directory=games_dir).get_game(game_id)
    assert game is not None
    return game


def save(games_dir: Path, game: Game) -> None:
    """Overwrite the saved game."""
    PersistentGameStore(save_directory=games_dir).update_game(game)


def place_in_range(games_dir: Path, game_id: str, phase: GamePhase = GamePhase.COMBAT) -> Game:
    """Put the two frigates side by side, P1's right broadside and P2's left on each other."""
    game = stored(games_dir, game_id)
    p1, p2 = game.ships[P1_SHIP], game.ships[P2_SHIP]
    p1.bow_hex, p1.stern_hex, p1.facing = (
        HexCoord(col=10, row=10),
        HexCoord(col=10, row=11),
        Facing.N,
    )
    p2.bow_hex, p2.stern_hex, p2.facing = (
        HexCoord(col=12, row=10),
        HexCoord(col=12, row=11),
        Facing.N,
    )
    game.phase = phase
    save(games_dir, game)
    return game


def foul(games_dir: Path, game_id: str) -> Game:
    """Make the two frigates fouled on turn 1 and put the game in turn 2's unfouling phase."""
    game = place_in_range(games_dir, game_id, GamePhase.UNFOULING)
    game.turn_number = 2
    game.ships[P1_SHIP].fouled_with = {P2_SHIP: 1}
    game.ships[P2_SHIP].fouled_with = {P1_SHIP: 1}
    save(games_dir, game)
    return game


@pytest.fixture
def games_dir(tmp_path: Path) -> Path:
    return tmp_path / "games"


# Acceptance 1: separate processes share the games directory


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")
def test_subprocess_new_then_state_shows_same_game(tmp_path: Path):
    def wsim_play(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["uv", "run", "--no-sync", "wsim-play", "--games-dir", str(tmp_path), *args],
            cwd=BACKEND_DIR,
            capture_output=True,
            text=True,
            timeout=120,
        )

    created = wsim_play("new", SCENARIO, "--seed", "1")
    assert created.returncode == 0, created.stderr
    match = re.search(r"Game ([0-9a-f-]{36})", created.stdout)
    assert match is not None
    game_id = match.group(1)
    assert "HMS Swift" in created.stdout

    shown = wsim_play("state", game_id)
    assert shown.returncode == 0, shown.stderr
    assert game_id in shown.stdout
    assert "HMS Swift" in shown.stdout
    assert "Turn 1 of 20" in shown.stdout


# Acceptance 2: each command


def test_scenarios_lists_ids_and_names(capsys, games_dir):
    code, out, _ = run(capsys, games_dir, "scenarios")
    assert code == 0
    assert SCENARIO in out
    assert "Frigate Duel" in out


def test_new_creates_a_seeded_game(capsys, games_dir):
    code, out, err = run(capsys, games_dir, "new", SCENARIO, "--seed", "7")
    assert code == 0, err
    game_id = re.search(r"Game ([0-9a-f-]{36})", out).group(1)
    assert "Frigate Duel" in out
    assert SCENARIO in out
    assert "Waiting for: British (P1) orders, French (P2) orders" in out
    game = stored(games_dir, game_id)
    assert game.seed == 7
    assert game.phase == GamePhase.PLANNING


def test_games_lists_stored_games(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    code, out, _ = run(capsys, games_dir, "games")
    assert code == 0
    line = next(line for line in out.splitlines() if game_id in line)
    assert SCENARIO in line
    assert "Frigate Duel" in line
    assert "turn 1" in line
    assert "planning" in line


def test_state_shows_the_text_view(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    code, out, _ = run(capsys, games_dir, "state", game_id)
    assert code == 0
    assert "Turn 1 of 20" in out
    assert "Phase: planning" in out
    assert "Wind from SW" in out
    assert "p1_frigate_1 HMS Swift" in out
    assert "British (P1)" in out
    assert "bow (3,3)" in out
    assert "facing SE" in out
    assert "hull 12/12" in out
    assert "crew quality crack" in out
    assert "L 10 guns loaded" in out


def test_orders_submits_a_sides_orders(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    code, out, err = run(capsys, games_dir, "orders", game_id, "P1", f"{P1_SHIP}=1")
    assert code == 0, err
    assert "Waiting for: British (P1) ready, French (P2) orders" in out
    game = stored(games_dir, game_id)
    assert game.p1_orders is not None
    assert game.p1_orders.submitted
    assert [(o.ship_id, o.movement_string) for o in game.p1_orders.orders] == [(P1_SHIP, "1")]


def test_ready_marks_a_side_ready(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    run(capsys, games_dir, "orders", game_id, "P1", f"{P1_SHIP}=0")
    code, out, err = run(capsys, games_dir, "ready", game_id, "P1")
    assert code == 0, err
    assert stored(games_dir, game_id).p1_orders.ready
    assert "Waiting for: French (P2) orders" in out


def test_fire_fires_a_broadside(capsys, games_dir):
    game_id = new_game(capsys, games_dir, "--seed", "3")
    place_in_range(games_dir, game_id)
    code, out, err = run(capsys, games_dir, "fire", game_id, P1_SHIP, "R", P2_SHIP, "hull")
    assert code == 0, err
    assert "HMS Swift" in out
    game = stored(games_dir, game_id)
    assert game.ships[P1_SHIP].load_R == LoadState.EMPTY
    assert len(game.pending_broadsides) == 1
    assert game.event_log[-1].event_type == "broadside_fire"


def test_done_marks_a_side_done_firing(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    place_in_range(games_dir, game_id)
    code, out, err = run(capsys, games_dir, "done", game_id, "P1")
    assert code == 0, err
    game = stored(games_dir, game_id)
    assert game.combat_done == {"P1": True, "P2": False}
    assert "Waiting for: French (P2) to fire or finish" in out


def test_unfoul_attempts_to_unfoul(capsys, games_dir):
    game_id = new_game(capsys, games_dir, "--seed", "5")
    foul(games_dir, game_id)
    code, out, err = run(capsys, games_dir, "unfoul", game_id, P1_SHIP, P2_SHIP, "--cut-rigging")
    assert code == 0, err
    game = stored(games_dir, game_id)
    assert game.ships[P1_SHIP].rigging == 9
    assert len(game.unfouling_attempts) == 1
    assert game.unfouling_attempts[0].cut_rigging
    assert "HMS Swift tries to unfoul from Vengeur" in out
    assert "Phase: unfouling" in out
    assert "Waiting for: British (P1) to unfoul or finish, French (P2) to unfoul or finish" in out
    assert "A/a p1_frigate_1 HMS Swift" in out


def test_unfoul_done_marks_a_side_done_unfouling(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    foul(games_dir, game_id)
    code, out, err = run(capsys, games_dir, "unfoul-done", game_id, "P1")
    assert code == 0, err
    game = stored(games_dir, game_id)
    assert game.unfouling_done == {"P1": True, "P2": False}
    assert game.phase == GamePhase.UNFOULING
    assert "Phase: unfouling" in out
    assert "Waiting for: French (P2) to unfoul or finish" in out
    assert "A/a p1_frigate_1 HMS Swift" in out


def test_log_prints_events_of_a_turn(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    run(capsys, games_dir, "orders", game_id, "P1", f"{P1_SHIP}=1")
    run(capsys, games_dir, "orders", game_id, "P2", f"{P2_SHIP}=1")
    run(capsys, games_dir, "ready", game_id, "P1")
    run(capsys, games_dir, "ready", game_id, "P2")
    game = stored(games_dir, game_id)
    turn_one = [e.summary for e in game.event_log if e.turn_number == 1]
    assert turn_one

    code, out, _ = run(capsys, games_dir, "log", game_id, "--turn", "1")
    assert code == 0
    for summary in turn_one:
        assert summary in out

    code, out, _ = run(capsys, games_dir, "log", game_id, "--turn", "9")
    assert (code, out) == (0, "")


# Acceptance 3: the phases with no decision run by themselves


def test_both_ready_resolves_movement_and_runs_to_next_turn(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    run(capsys, games_dir, "orders", game_id, "P1", f"{P1_SHIP}=1")
    run(capsys, games_dir, "orders", game_id, "P2", f"{P2_SHIP}=1")
    run(capsys, games_dir, "ready", game_id, "P1")
    code, data = run_json(capsys, games_dir, "ready", game_id, "P2")
    assert code == 0
    steps = [step["step"] for step in data["auto_steps"]]
    # Far apart: neither side has a target, so both are marked done and the turn advances
    assert steps == [
        "resolve movement",
        "British (P1) done firing",
        "French (P2) done firing",
        "advance to turn 2",
    ]
    assert data["auto_steps"][0]["events"]
    assert data["state"]["turn_number"] == 2
    assert data["state"]["phase"] == "planning"


def test_auto_steps_are_printed(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    run(capsys, games_dir, "orders", game_id, "P1", f"{P1_SHIP}=1")
    run(capsys, games_dir, "orders", game_id, "P2", f"{P2_SHIP}=1")
    run(capsys, games_dir, "ready", game_id, "P1")
    _, out, _ = run(capsys, games_dir, "ready", game_id, "P2")
    assert "== resolve movement ==" in out
    assert "== British (P1) done firing ==" in out
    assert "== advance to turn 2 ==" in out


def test_side_with_a_target_is_not_marked_done(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    game = place_in_range(games_dir, game_id)
    game.ships[P2_SHIP].load_L = LoadState.EMPTY
    save(games_dir, game)

    code, data = run_json(capsys, games_dir, "state", game_id)
    assert code == 0
    assert [step["step"] for step in data["auto_steps"]] == ["French (P2) done firing"]
    assert data["state"]["combat_done"] == {"P1": False, "P2": True}
    assert data["state"]["phase"] == "combat"


def test_combat_view_lists_targets_from_the_preview(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    place_in_range(games_dir, game_id)
    _, out, _ = run(capsys, games_dir, "state", game_id)
    line = next(line for line in out.splitlines() if f"{P1_SHIP} R -> {P2_SHIP}" in line)
    assert "range 2" in line
    assert "guns 10" in line
    assert "rake no" in line
    assert "hit table" in line


def test_auto_loop_stops_when_the_game_ends(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    game = stored(games_dir, game_id)
    # On the last turn of a game scored on hull points, P2 has less hull
    game.victory_condition = "score_after_turns"
    game.turn_number = game.turn_limit
    game.ships[P2_SHIP].hull = 5
    save(games_dir, game)
    turn = str(game.turn_limit)
    run(capsys, games_dir, "orders", game_id, "P1", f"{P1_SHIP}=1")
    run(capsys, games_dir, "orders", game_id, "P2", f"{P2_SHIP}=1")
    run(capsys, games_dir, "ready", game_id, "P1")
    code, out, _ = run(capsys, games_dir, "ready", game_id, "P2")
    assert code == 0
    assert "Game over: British (P1) wins" in out
    assert "advance" not in out
    game = stored(games_dir, game_id)
    assert game.game_ended
    assert str(game.turn_number) == turn

    # An action on an ended game is the API's refusal
    code, _, err = run(capsys, games_dir, "done", game_id, "P1")
    assert code == 2
    assert err


# Acceptance 4: exit codes and streams


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["frobnicate"],
        ["new"],
        ["new", "no_such_scenario"],
        ["new", SCENARIO, "--seed", "abc"],
        ["orders", "{game}", "P3", f"{P1_SHIP}=1"],
        ["orders", "{game}", "P1"],
        ["orders", "{game}", "P1", P1_SHIP],
        ["orders", "{game}", "P1", f"{P1_SHIP}="],
        ["orders", "{game}", "P1", "=1"],
        ["orders", "{game}", "P1", f"{P1_SHIP}=1", f"{P1_SHIP}=0"],
        ["fire", "{game}", P1_SHIP, "X", P2_SHIP, "hull"],
        ["fire", "{game}", P1_SHIP, "R", P2_SHIP],
        ["fire", "{game}", P1_SHIP, "R", P2_SHIP, "sails"],
        ["log", "{game}", "--turn", "0"],
        ["state", "no-such-game"],
        ["log", "no-such-game"],
        ["ready", "no-such-game", "P1"],
        ["moves", "no-such-game", P1_SHIP],
        ["moves", "{game}", "no_such_ship"],
        ["moves", "{game}"],
    ],
)
def test_usage_errors_exit_1(capsys, games_dir, args):
    game_id = new_game(capsys, games_dir) if "{game}" in args else ""
    argv = [arg.replace("{game}", game_id) for arg in args]
    code, out, err = run(capsys, games_dir, *argv)
    assert code == 1
    assert err.strip()
    assert "Traceback" not in err


def test_unusable_games_directory_exits_1(capsys, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    code, _, err = run(capsys, blocker / "games", "games")
    assert code == 1
    assert err.strip()


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        # More forward moves than the frigate's allowance of 4
        (["orders", "{game}", "P1", f"{P1_SHIP}=9"], None),
        (["orders", "{game}", "P1", f"{P2_SHIP}=1"], "Invalid ship IDs"),
        (["ready", "{game}", "P1"], "orders have not been submitted"),
        (["fire", "{game}", P1_SHIP, "R", P2_SHIP, "hull"], "Cannot fire in phase planning"),
        (["unfoul-done", "{game}", "P1"], "Cannot unfoul in phase planning"),
        (["new", SCENARIO, "--seed", "-1"], None),
    ],
)
def test_api_refusals_exit_2_with_reason_on_stderr(capsys, games_dir, args, reason):
    game_id = new_game(capsys, games_dir)
    argv = [arg.replace("{game}", game_id) for arg in args]
    code, out, err = run(capsys, games_dir, *argv)
    assert code == 2
    assert out == ""
    assert err.strip()
    if reason is not None:
        assert reason in err


def test_order_the_wind_forbids_prints_the_api_reason(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    game = stored(games_dir, game_id)
    # Facing into the wind (SW): attitude D, no movement allowance
    ship = game.ships[P1_SHIP]
    ship.bow_hex, ship.stern_hex, ship.facing = (
        HexCoord(col=10, row=10),
        HexCoord(col=11, row=9),
        Facing.SW,
    )
    save(games_dir, game)
    code, _, err = run(capsys, games_dir, "orders", game_id, "P1", f"{P1_SHIP}=1")
    assert code == 2
    assert "Attitude D allows no movement" in err


def test_unexpected_error_exits_3(capsys, games_dir, monkeypatch):
    game_id = new_game(capsys, games_dir)

    def boom(*args, **kwargs):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(cli, "render_view", boom)
    code, out, err = run(capsys, games_dir, "state", game_id)
    assert code == 3
    assert "kaboom" in err


@pytest.mark.parametrize("command", [["games"], ["state", "{game}"]])
def test_unreadable_save_file_exits_3(capsys, games_dir, command):
    game_id = new_game(capsys, games_dir)
    (games_dir / "broken.json").write_text("{not json")
    argv = [arg.replace("{game}", game_id) for arg in command]
    code, out, err = run(capsys, games_dir, *argv)
    assert code == 3
    assert out == ""
    assert "broken" in err
    code, data = run_json(capsys, games_dir, *argv)
    assert code == 3
    assert data["error"]["exit_code"] == 3
    assert data["error"]["status"] is None
    assert "broken" in data["error"]["detail"]


def test_games_dir_precedence(capsys, tmp_path, monkeypatch):
    env_dir = tmp_path / "env"
    flag_dir = tmp_path / "flag"
    monkeypatch.setenv("WSIM_PLAY_DIR", str(env_dir))
    assert cli.main(["--json", "new", SCENARIO]) == 0
    capsys.readouterr()
    assert len(list(env_dir.glob("*.json"))) == 1
    assert cli.main(["--games-dir", str(flag_dir), "--json", "new", SCENARIO]) == 0
    capsys.readouterr()
    assert len(list(flag_dir.glob("*.json"))) == 1
    assert len(list(env_dir.glob("*.json"))) == 1


def test_default_games_dir_is_in_the_backend_directory(monkeypatch):
    monkeypatch.delenv("WSIM_PLAY_DIR", raising=False)
    assert cli.resolve_games_dir(None) == BACKEND_DIR / ".wsim-play"


# Acceptance 5: --json


GAME_KEYS = {"command", "game_id", "state", "events", "auto_steps", "view"}


def test_json_success_has_the_design_keys(capsys, games_dir):
    code, data = run_json(capsys, games_dir, "new", SCENARIO, "--seed", "1")
    assert code == 0
    assert set(data) == GAME_KEYS
    assert data["command"] == "new"
    assert data["state"]["id"] == data["game_id"]
    assert data["state"]["seed"] == 1
    assert data["events"] == []
    assert data["auto_steps"] == []
    assert data["view"] is None


def test_json_action_reports_its_events(capsys, games_dir):
    game_id = new_game(capsys, games_dir, "--seed", "3")
    place_in_range(games_dir, game_id)
    code, data = run_json(capsys, games_dir, "fire", game_id, P1_SHIP, "R", P2_SHIP, "hull")
    assert code == 0
    assert [e["event_type"] for e in data["events"]] == ["broadside_fire"]


@pytest.mark.parametrize("command", ["scenarios", "games"])
def test_json_lists_put_items(capsys, games_dir, command):
    new_game(capsys, games_dir)
    code, data = run_json(capsys, games_dir, command)
    assert code == 0
    assert set(data) == GAME_KEYS | {"items"}
    assert data["items"]


@pytest.mark.parametrize(
    ("args", "exit_code", "status"),
    [
        (["state", "no-such-game"], 1, None),
        (["orders", "P1"], 1, None),
        (["ready", "{game}", "P1"], 2, 400),
    ],
)
def test_json_error_has_the_design_keys(capsys, games_dir, args, exit_code, status):
    game_id = new_game(capsys, games_dir)
    argv = [arg.replace("{game}", game_id) for arg in args]
    code, data = run_json(capsys, games_dir, *argv)
    assert code == exit_code
    assert set(data) == {"error"}
    assert data["error"]["exit_code"] == exit_code
    assert data["error"]["status"] == status
    assert data["error"]["detail"]


# Acceptance 6: the ASCII map


def map_rows(out: str, game: Game) -> dict[int, str]:
    """The map rows of the text view, by row number."""
    rows = {}
    for line in out.splitlines():
        match = re.match(r"^\s*(\d+) (.*)$", line)
        if match and len(match.group(2)) >= game.map_width * 2 - 1:
            rows[int(match.group(1))] = match.group(2)
    assert sorted(rows) == list(range(game.map_height))
    return rows


def test_map_puts_letters_at_bow_and_stern(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    game = stored(games_dir, game_id)
    _, out, _ = run(capsys, games_dir, "state", game_id)
    rows = map_rows(out, game)

    for index, ship in enumerate(game.ships.values()):
        letter = chr(ord("A") + index)
        assert rows[ship.bow_hex.row][ship.bow_hex.col * 2] == letter
        assert rows[ship.stern_hex.row][ship.stern_hex.col * 2] == letter.lower()
    assert "A/a p1_frigate_1 HMS Swift" in out
    assert "B/b p2_frigate_1 Vengeur" in out
    open_sea = sum(row.count(".") for row in rows.values())
    assert open_sea == game.map_width * game.map_height - 2 * len(game.ships)


def test_map_leaves_out_escaped_ships(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    game = place_in_range(games_dir, game_id, GamePhase.PLANNING)
    # Movement leaves an escaped ship's old coordinates in place; put them under P1's ship,
    # which is drawn first.
    escaped = game.ships[P2_SHIP]
    escaped.escaped = True
    escaped.bow_hex, escaped.stern_hex = HexCoord(col=10, row=10), HexCoord(col=10, row=11)
    save(games_dir, game)
    _, out, _ = run(capsys, games_dir, "state", game_id)
    rows = map_rows(out, game)
    assert rows[10][20] == "A"
    assert rows[11][20] == "a"
    assert not any("B" in row or "b" in row for row in rows.values())
    assert "A/a p1_frigate_1 HMS Swift\n" in out
    assert "B/b p2_frigate_1 Vengeur (escaped, off the map)" in out
    assert "escaped" in out.split("Bow uppercase")[0]


# Acceptance 7: the store is restored


def test_main_restores_the_global_store(capsys, games_dir):
    before = store_module._game_store
    new_game(capsys, games_dir)
    run(capsys, games_dir, "state", "no-such-game")
    assert store_module._game_store is before


# wsim-play moves (wsim-5fi)

MOVES_NOTE = "Collisions with moving ships are not predicted."


def test_moves_lists_each_end_state(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    code, out, err = run(capsys, games_dir, "moves", game_id, P1_SHIP)
    assert code == 0, err
    game = stored(games_dir, game_id)
    options = legal_moves(game, P1_SHIP)
    lines = out.strip().splitlines()
    assert lines[-1] == MOVES_NOTE
    for option in options:
        assert any(line.split()[0] == option.notation for line in lines), option.notation
    assert "bow (3,3) stern" in out


def test_moves_shows_drift_warning_and_arcs(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    game = place_in_range(games_dir, game_id, GamePhase.PLANNING)
    game.ships[P1_SHIP].turns_without_bow_advance = 1
    save(games_dir, game)
    code, out, err = run(capsys, games_dir, "moves", game_id, P1_SHIP)
    assert code == 0, err
    hold = next(line for line in out.splitlines() if line.split()[0] == "0")
    assert "may drift downwind" in hold
    assert f"R: {P2_SHIP} range 2 (legal target)" in hold


def test_moves_works_in_any_phase_for_either_side(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    place_in_range(games_dir, game_id, GamePhase.COMBAT)
    code, out, err = run(capsys, games_dir, "moves", game_id, P2_SHIP)
    assert code == 0, err
    assert MOVES_NOTE in out


def test_moves_json_has_the_design_keys(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    code, data = run_json(capsys, games_dir, "moves", game_id, P1_SHIP)
    assert code == 0
    assert set(data) == {"command", "game_id", "ship_id", "moves", "note"}
    assert data["command"] == "moves"
    assert data["game_id"] == game_id
    assert data["ship_id"] == P1_SHIP
    assert data["note"] == MOVES_NOTE
    expected = legal_moves(stored(games_dir, game_id), P1_SHIP)
    assert data["moves"] == [option.model_dump(mode="json") for option in expected]
    assert set(data["moves"][0]) == {
        "notation",
        "bow",
        "stern",
        "facing",
        "escaped",
        "attitude",
        "other_orders",
        "collides_with",
        "arcs",
        "drift_warning",
    }


def test_state_in_planning_counts_end_states(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    game = stored(games_dir, game_id)
    counts = {ship_id: len(legal_moves(game, ship_id)) for ship_id in (P1_SHIP, P2_SHIP)}
    code, out, err = run(capsys, games_dir, "state", game_id)
    assert code == 0, err
    for ship_id, count in counts.items():
        assert f"{ship_id}: {count} end states (wsim-play moves {game_id} {ship_id})" in out
    code, data = run_json(capsys, games_dir, "state", game_id)
    assert code == 0
    assert data["move_counts"] == counts


def test_state_counts_only_sides_still_to_order(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    run(capsys, games_dir, "orders", game_id, "P1", f"{P1_SHIP}=1")
    code, data = run_json(capsys, games_dir, "state", game_id)
    assert code == 0
    assert set(data["move_counts"]) == {P2_SHIP}
    place_in_range(games_dir, game_id, GamePhase.COMBAT)
    code, out, _ = run(capsys, games_dir, "state", game_id)
    assert "end states" not in out
    code, data = run_json(capsys, games_dir, "state", game_id)
    assert data["move_counts"] == {}


def test_moves_marks_an_order_that_collides(capsys, games_dir):
    game_id = new_game(capsys, games_dir)
    place_in_range(games_dir, game_id, GamePhase.PLANNING)
    code, out, err = run(capsys, games_dir, "moves", game_id, P1_SHIP)
    assert code == 0, err
    line = next(line for line in out.splitlines() if line.split()[0] == "R1R1")
    assert f"collides with {P2_SHIP} if it holds still" in line
    assert "R: " not in line

"""Games created with a dice seed roll the same dice, across requests and reloads."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import wsim_api.store
from wsim_api.main import app
from wsim_api.persistent_store import PersistentGameStore
from wsim_api.store import GameStore, get_game_store
from wsim_core.engine.rng import GameDice, SeededRNG

client = TestClient(app)

SCENARIO = "mvp_crossing_paths_v1"
SEED = 11
SHIPS = ("p1_sloop_1", "p1_sloop_2", "p2_sloop_1", "p2_sloop_2")
# Found by trial: with SEED, every ship sailing 3 each turn gives a collision with
# a fouling roll and broadside fire on turn 1, and unfouling attempts on turn 2.
TURN_ORDERS: list[dict[str, str]] = [dict.fromkeys(SHIPS, "3")] * 3

Call = Callable[..., Any]


@pytest.fixture(autouse=True)
def fresh_store(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give each test an empty in-memory store."""
    monkeypatch.setattr(wsim_api.store, "_game_store", GameStore())


def call(method: str, path: str, body: dict | None = None) -> Any:
    """Send a request to the app and return the response."""
    return client.request(method, path, json=body)


def create_game(send: Call = call, **body: Any) -> dict:
    response = send("POST", "/games", {"scenario_id": SCENARIO, **body})
    assert response.status_code == 201, response.json()
    return response.json()["state"]


def submit_orders(
    game_id: str, turn: int, orders: dict[str, str], state: dict, send: Call = call
) -> None:
    """Submit each side's orders; a ship still fouled in state is ordered not to move."""
    for side in ("P1", "P2"):
        side_orders = [
            {
                "ship_id": ship_id,
                "movement_string": "0" if state["ships"][ship_id]["fouled_with"] else move,
            }
            for ship_id, move in orders.items()
            if ship_id.startswith(side.lower())
        ]
        response = send(
            "POST", f"/games/{game_id}/turns/{turn}/orders", {"side": side, "orders": side_orders}
        )
        assert response.status_code == 200, response.json()


def play(game_id: str, send: Call = call) -> dict:
    """Play TURN_ORDERS, with every broadside and unfouling attempt, and return the game state.

    Fire and unfouling that the rules refuse roll no dice, so the script tries
    every combination and ignores the refusals.
    """
    state = send("GET", f"/games/{game_id}").json()
    for turn, orders in enumerate(TURN_ORDERS, start=1):
        if state["game_ended"]:
            break
        if state["phase"] == "unfouling":
            for ship in state["ships"].values():
                for partner_id in ship["fouled_with"]:
                    send(
                        "POST",
                        f"/games/{game_id}/turns/{turn}/unfouling/attempt",
                        {
                            "ship_id": ship["id"],
                            "partner_ship_id": partner_id,
                            "cut_rigging": False,
                        },
                    )
            for side in ("P1", "P2"):
                send("POST", f"/games/{game_id}/turns/{turn}/unfouling/done", {"side": side})
            state = send("GET", f"/games/{game_id}").json()
        submit_orders(game_id, turn, orders, state, send)
        response = send("POST", f"/games/{game_id}/turns/{turn}/resolve/movement")
        assert response.status_code == 200, response.json()
        state = response.json()["state"]
        if state["phase"] == "combat":
            for ship_id, ship in state["ships"].items():
                for broadside in ("L", "R"):
                    for target_id, target in state["ships"].items():
                        if target["side"] != ship["side"]:
                            send(
                                "POST",
                                f"/games/{game_id}/turns/{turn}/combat/fire",
                                {
                                    "ship_id": ship_id,
                                    "broadside": broadside,
                                    "target_ship_id": target_id,
                                    "aim": "hull",
                                },
                            )
            for side in ("P1", "P2"):
                send("POST", f"/games/{game_id}/turns/{turn}/combat/done", {"side": side})
        state = send("GET", f"/games/{game_id}").json()
        if state["game_ended"]:
            break
        send("POST", f"/games/{game_id}/turns/{turn}/resolve/reload")
        state = send("POST", f"/games/{game_id}/turns/{turn}/advance").json()["state"]
    return state


def event_types(state: dict) -> set[str]:
    return {event["event_type"] for event in state["event_log"]}


class TestGameDice:
    def test_resumes_the_seeded_sequence_and_counts_each_die(self) -> None:
        uninterrupted = SeededRNG(5)
        expected = [uninterrupted.roll_d6() for _ in range(10)]

        dice = GameDice(5, rolls_used=4)

        assert [*dice.roll_2d6(), *dice.roll_dice(3), dice.roll_d6()] == expected[4:]
        assert dice.rolls_used == 10

    def test_refuses_dice_other_than_d6(self) -> None:
        with pytest.raises(ValueError):
            GameDice(5, rolls_used=0).roll_dice(1, sides=8)


class TestCreateWithSeed:
    def test_seed_is_stored_with_no_dice_used(self) -> None:
        state = create_game(seed=7)
        assert state["seed"] == 7
        assert state["rolls_used"] == 0

    @pytest.mark.parametrize("body", [{}, {"seed": None}])
    def test_unseeded_game_uses_no_count(self, body: dict) -> None:
        state = create_game(**body)
        assert state["seed"] is None
        assert state["rolls_used"] == 0

        final = play(state["id"])

        assert "fouling_check" in event_types(final)
        assert final["seed"] is None
        assert final["rolls_used"] == 0

    @pytest.mark.parametrize("seed", [-1, 2**53, True, "7", 1.5])
    def test_invalid_seed_is_refused(self, seed: object) -> None:
        response = call("POST", "/games", {"scenario_id": SCENARIO, "seed": seed})
        assert response.status_code == 422

    def test_largest_seed_is_accepted(self) -> None:
        assert create_game(seed=2**53 - 1)["seed"] == 2**53 - 1


class TestReplay:
    def test_same_seed_and_orders_give_the_same_game(self) -> None:
        first = play(create_game(seed=SEED)["id"])
        second = play(create_game(seed=SEED)["id"])

        types = event_types(first)
        for expected in ("broadside_fire", "collision", "fouling_check", "unfouling_attempt"):
            assert expected in types
        assert first["rolls_used"] > 0
        assert first["event_log"] == second["event_log"]
        assert first["rolls_used"] == second["rolls_used"]
        assert first["ships"] == second["ships"]

    def test_reloading_before_every_request_gives_the_same_game(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        uninterrupted = play(create_game(seed=SEED)["id"])

        def send_after_reload(method: str, path: str, body: dict | None = None) -> Any:
            store = PersistentGameStore(save_directory=tmp_path, auto_load=True)
            monkeypatch.setattr(wsim_api.store, "_game_store", store)
            return call(method, path, body)

        reloaded = play(create_game(send_after_reload, seed=SEED)["id"], send_after_reload)

        assert reloaded["event_log"] == uninterrupted["event_log"]
        assert reloaded["rolls_used"] == uninterrupted["rolls_used"]


def fail(*args: object, **kwargs: object) -> None:
    raise HTTPException(status_code=500, detail="forced failure")


class TestFailedRequestKeepsCount:
    def test_movement_failing_after_collision_rolls(self, monkeypatch: pytest.MonkeyPatch) -> None:
        state = create_game(seed=SEED)
        game_id = state["id"]
        submit_orders(game_id, 1, TURN_ORDERS[0], state)
        fouling_rolls: list[object] = []
        real_apply_fouling = wsim_api.routers.games.apply_fouling

        def spy_apply_fouling(ships: Any, result: Any, turn: int) -> Any:
            fouling_rolls.append(result)
            return real_apply_fouling(ships, result, turn)

        monkeypatch.setattr("wsim_api.routers.games.apply_fouling", spy_apply_fouling)
        monkeypatch.setattr("wsim_api.routers.games.check_and_apply_drift", fail)

        response = call("POST", f"/games/{game_id}/turns/1/resolve/movement")

        assert response.status_code == 500
        assert fouling_rolls
        assert get_game_store().get_game(game_id).rolls_used == 0  # type: ignore[union-attr]

    def test_fire_failing_after_the_roll(self, monkeypatch: pytest.MonkeyPatch) -> None:
        state = create_game(seed=SEED)
        game_id = state["id"]
        submit_orders(game_id, 1, TURN_ORDERS[0], state)
        response = call("POST", f"/games/{game_id}/turns/1/resolve/movement")
        assert response.status_code == 200
        rolls_before = response.json()["state"]["rolls_used"]
        assert rolls_before > 0
        monkeypatch.setattr("wsim_api.routers.games.broadside_fire_summary", fail)

        response = call(
            "POST",
            f"/games/{game_id}/turns/1/combat/fire",
            {
                "ship_id": "p1_sloop_1",
                "broadside": "R",
                "target_ship_id": "p2_sloop_1",
                "aim": "hull",
            },
        )

        assert response.status_code == 500
        assert get_game_store().get_game(game_id).rolls_used == rolls_before  # type: ignore[union-attr]

    def test_fire_after_a_failed_save_uses_fresh_dice(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The count moves with the in-memory state, so a failed save reuses no die."""
        fire = {
            "ship_id": "p1_sloop_1",
            "broadside": "R",
            "target_ship_id": "p2_sloop_1",
            "aim": "hull",
        }

        def fire_once(game_id: str) -> tuple[int, dict]:
            response = call("POST", f"/games/{game_id}/turns/1/combat/fire", fire)
            assert response.status_code == 200, response.json()
            fired = response.json()["state"]
            return fired["rolls_used"], fired["ships"]

        reference = create_game(seed=SEED)
        submit_orders(reference["id"], 1, TURN_ORDERS[0], reference)
        moved = call("POST", f"/games/{reference['id']}/turns/1/resolve/movement").json()["state"]
        expected = fire_once(reference["id"])

        store = PersistentGameStore(save_directory=tmp_path)
        monkeypatch.setattr(wsim_api.store, "_game_store", store)
        state = create_game(seed=SEED)
        game_id = state["id"]
        submit_orders(game_id, 1, TURN_ORDERS[0], state)
        real_save_game = store._persistence.save_game
        monkeypatch.setattr(store._persistence, "save_game", fail)

        response = call("POST", f"/games/{game_id}/turns/1/resolve/movement")

        assert response.status_code == 500
        assert store.get_game(game_id).rolls_used == moved["rolls_used"]  # type: ignore[union-attr]
        monkeypatch.setattr(store._persistence, "save_game", real_save_game)
        assert fire_once(game_id) == expected


class TestOldSave:
    def test_save_without_seed_and_rolls_used_loads_and_plays(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            wsim_api.store, "_game_store", PersistentGameStore(save_directory=tmp_path)
        )
        game_id = create_game(seed=SEED)["id"]
        save_file = tmp_path / f"{game_id}.json"
        data = json.loads(save_file.read_text())
        del data["seed"], data["rolls_used"]
        save_file.write_text(json.dumps(data))
        monkeypatch.setattr(
            wsim_api.store, "_game_store", PersistentGameStore(save_directory=tmp_path)
        )

        final = play(game_id)

        assert final["seed"] is None
        assert final["rolls_used"] == 0
        assert final["turn_number"] > 1

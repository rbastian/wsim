"""Tests for the game revision counter: every state change increments it once."""

import pytest
from fastapi.testclient import TestClient

from wsim_api.main import app
from wsim_api.store import get_game_store
from wsim_core.models.game import Game

from .test_games_router import (
    attempt_unfouling,
    combat_done,
    create_test_game,
    fire,
    frigates_in_combat,
    game_in_unfouling,
    get_ship_orders,
    stub_fire,
    unfouling_done,
    use_dice,
)

client = TestClient(app)


def revision(game_id: str) -> int:
    response = client.get(f"/games/{game_id}")
    assert response.status_code == 200
    return response.json()["revision"]


def assert_one_increment(game_id: str, before: int, response) -> None:
    """The response and a later GET both show the revision one past `before`."""
    assert response.status_code == 200, response.text
    assert response.json()["state"]["revision"] == before + 1
    assert revision(game_id) == before + 1


def submit_orders(game_id: str, state: dict, side: str, turn: int = 1):
    return client.post(
        f"/games/{game_id}/turns/{turn}/orders",
        json={"side": side, "orders": get_ship_orders(state, side, "0")},
    )


def both_ready(game_id: str, state: dict) -> None:
    for side in ["P1", "P2"]:
        assert submit_orders(game_id, state, side).status_code == 200
        assert (
            client.post(f"/games/{game_id}/turns/1/ready", json={"side": side}).status_code == 200
        )


def test_new_game_starts_at_revision_zero() -> None:
    data = create_test_game()
    assert data["state"]["revision"] == 0
    assert revision(data["game_id"]) == 0


def test_saved_game_without_revision_loads_as_zero() -> None:
    data = create_test_game()
    stored = Game.model_validate(data["state"]).model_dump(mode="json")
    del stored["revision"]
    assert Game.model_validate(stored).revision == 0


def test_revision_cannot_be_negative() -> None:
    data = create_test_game()
    with pytest.raises(ValueError):
        Game.model_validate({**data["state"], "revision": -1})


def test_submit_orders_increments_revision() -> None:
    data = create_test_game()
    game_id = data["game_id"]
    assert_one_increment(game_id, 0, submit_orders(game_id, data["state"], "P1"))


def test_mark_ready_increments_revision() -> None:
    data = create_test_game()
    game_id = data["game_id"]
    submit_orders(game_id, data["state"], "P1")
    before = revision(game_id)
    response = client.post(f"/games/{game_id}/turns/1/ready", json={"side": "P1"})
    assert_one_increment(game_id, before, response)


def test_resolve_movement_increments_revision() -> None:
    data = create_test_game()
    game_id = data["game_id"]
    both_ready(game_id, data["state"])
    before = revision(game_id)
    response = client.post(f"/games/{game_id}/turns/1/resolve/movement")
    assert_one_increment(game_id, before, response)


def test_fire_increments_revision(monkeypatch: pytest.MonkeyPatch) -> None:
    game_id = frigates_in_combat()
    stub_fire(monkeypatch, {"p1_frigate_1": (1, 0, 0), "p2_frigate_1": (1, 0, 0)})
    before = revision(game_id)
    response = fire(game_id, "p1_frigate_1", "L", "p2_frigate_1")
    assert_one_increment(game_id, before, response)


def test_combat_done_increments_revision() -> None:
    game_id = frigates_in_combat()
    before = revision(game_id)
    assert_one_increment(game_id, before, combat_done(game_id, "P1"))
    assert_one_increment(game_id, before + 1, combat_done(game_id, "P2"))


def test_resolve_reload_increments_revision() -> None:
    game_id = frigates_in_combat()
    store = get_game_store()
    game = store.get_game(game_id)
    assert game is not None
    game.combat_done = {"P1": True, "P2": True}
    store.update_game(game)
    before = revision(game_id)
    response = client.post(f"/games/{game_id}/turns/1/resolve/reload")
    assert_one_increment(game_id, before, response)


def test_advance_increments_revision() -> None:
    game_id = frigates_in_combat()
    combat_done(game_id, "P1")
    combat_done(game_id, "P2")
    before = revision(game_id)
    response = client.post(f"/games/{game_id}/turns/1/advance")
    assert_one_increment(game_id, before, response)


def test_unfouling_attempt_increments_revision(monkeypatch: pytest.MonkeyPatch) -> None:
    game_id, state = game_in_unfouling()
    use_dice(monkeypatch, 6)
    assert_one_increment(game_id, state["revision"], attempt_unfouling(game_id))


def test_unfouling_done_increments_revision() -> None:
    game_id, state = game_in_unfouling()
    assert_one_increment(game_id, state["revision"], unfouling_done(game_id, "P1"))


def test_repeated_done_leaves_revision_unchanged() -> None:
    game_id = frigates_in_combat()
    combat_done(game_id, "P1")
    before = revision(game_id)
    assert combat_done(game_id, "P1").json()["state"]["revision"] == before

    game_id, _ = game_in_unfouling()
    unfouling_done(game_id, "P1")
    before = revision(game_id)
    assert unfouling_done(game_id, "P1").json()["state"]["revision"] == before


def test_refused_action_leaves_revision_unchanged() -> None:
    data = create_test_game()
    game_id = data["game_id"]
    response = client.post(f"/games/{game_id}/turns/1/resolve/movement")
    assert response.status_code == 400
    assert revision(game_id) == 0

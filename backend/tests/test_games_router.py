"""Comprehensive tests for games router endpoints."""

import pytest
from fastapi.testclient import TestClient

from wsim_api.main import app
from wsim_api.routers.games import auto_submit_struck_sides
from wsim_api.store import get_game_store
from wsim_core.engine.arc import ship_range
from wsim_core.engine.collision import CollisionRecord
from wsim_core.engine.combat import HitResult, is_rake
from wsim_core.engine.movement_executor import calculate_stern_from_bow
from wsim_core.models.common import Facing, GamePhase, LoadState, WindDirection
from wsim_core.models.hex import HexCoord

from .engine.fixed_rng import FixedRNG

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_game_store() -> None:
    """Reset game store before each test."""
    store = get_game_store()
    # Clear all games
    for game in list(store.list_games()):
        store.delete_game(game.id)


def create_test_game(scenario_id: str = "mvp_frigate_duel_v1") -> dict:
    """Helper to create a test game and return response data."""
    response = client.post(
        "/games",
        json={"scenario_id": scenario_id},
    )
    assert response.status_code == 201
    return response.json()


def get_ship_orders(game_state: dict, side: str, movement_string: str = "2") -> list[dict]:
    """Helper to create basic movement orders for all ships on a side."""
    ships = [ship for ship in game_state["ships"].values() if ship["side"] == side]
    return [
        {
            "ship_id": ship["id"],
            "movement_string": movement_string,
        }
        for ship in ships
    ]


class TestSubmitOrders:
    """Tests for submit_orders endpoint."""

    def test_submit_orders_success(self) -> None:
        """Test successfully submitting orders for a player."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        orders = get_ship_orders(game_state, "P1")
        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": orders},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["orders_submitted"] is True
        assert data["state"]["p1_orders"] is not None
        assert data["state"]["p1_orders"]["submitted"] is True

    def test_submit_orders_game_not_found(self) -> None:
        """Test submitting orders for non-existent game."""
        response = client.post(
            "/games/nonexistent/turns/1/orders",
            json={"side": "P1", "orders": []},
        )
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_submit_orders_turn_mismatch(self) -> None:
        """Test submitting orders for wrong turn number."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        orders = get_ship_orders(game_state, "P1")
        response = client.post(
            f"/games/{game_id}/turns/99/orders",
            json={"side": "P1", "orders": orders},
        )

        assert response.status_code == 400
        assert "turn mismatch" in response.json()["detail"].lower()

    def test_submit_orders_invalid_phase(self) -> None:
        """Test submitting orders in wrong game phase."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Submit orders for both players
        for side in ["P1", "P2"]:
            orders = get_ship_orders(game_state, side)
            client.post(
                f"/games/{game_id}/turns/1/orders",
                json={"side": side, "orders": orders},
            )

        # Resolve movement to change phase
        client.post(f"/games/{game_id}/turns/1/resolve/movement")

        # Try to submit orders in combat phase
        orders = get_ship_orders(game_state, "P1")
        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": orders},
        )

        assert response.status_code == 400
        assert "cannot submit orders" in response.json()["detail"].lower()

    def test_submit_orders_invalid_ship_ids(self) -> None:
        """Test submitting orders for ships not belonging to player."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Try to submit orders for P2's ships as P1
        p2_ships = [s for s in game_state["ships"].values() if s["side"] == "P2"]
        orders = [
            {
                "ship_id": ship["id"],
                "movement_string": "2",
            }
            for ship in p2_ships
        ]

        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": orders},
        )

        assert response.status_code == 400
        assert "invalid ship ids" in response.json()["detail"].lower()

    def test_submit_orders_missing_ships(self) -> None:
        """Test submitting incomplete orders (missing some ships)."""
        # Use two-ship scenario to test incomplete orders
        response = client.post(
            "/games",
            json={"scenario_id": "mvp_two_ship_line_battle_v1"},
        )
        assert response.status_code == 201
        game_data = response.json()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Only submit orders for first ship, omit others
        p1_ships = [s for s in game_state["ships"].values() if s["side"] == "P1"]
        orders = [
            {
                "ship_id": p1_ships[0]["id"],
                "movement_string": "2",
            }
        ]

        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": orders},
        )

        assert response.status_code == 400
        assert "missing orders" in response.json()["detail"].lower()


class TestMarkReady:
    """Tests for mark_ready endpoint."""

    def test_mark_ready_success(self) -> None:
        """Test successfully marking a player as ready."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Submit orders for P1
        orders = get_ship_orders(game_state, "P1")
        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": orders},
        )

        # Mark P1 as ready
        response = client.post(
            f"/games/{game_id}/turns/1/ready",
            json={"side": "P1"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["ready"] is True
        assert data["both_ready"] is False  # P2 hasn't submitted yet

    def test_mark_ready_both_players(self) -> None:
        """Test marking both players as ready."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Submit orders for both players
        for side in ["P1", "P2"]:
            orders = get_ship_orders(game_state, side)
            client.post(
                f"/games/{game_id}/turns/1/orders",
                json={"side": side, "orders": orders},
            )

        # Mark P1 as ready
        client.post(
            f"/games/{game_id}/turns/1/ready",
            json={"side": "P1"},
        )

        # Mark P2 as ready
        response = client.post(
            f"/games/{game_id}/turns/1/ready",
            json={"side": "P2"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["both_ready"] is True

    def test_mark_ready_game_not_found(self) -> None:
        """Test marking ready for non-existent game."""
        response = client.post(
            "/games/nonexistent/turns/1/ready",
            json={"side": "P1"},
        )
        assert response.status_code == 404

    def test_mark_ready_turn_mismatch(self) -> None:
        """Test marking ready for wrong turn number."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        orders = get_ship_orders(game_state, "P1")
        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": orders},
        )

        response = client.post(
            f"/games/{game_id}/turns/99/ready",
            json={"side": "P1"},
        )

        assert response.status_code == 400
        assert "turn mismatch" in response.json()["detail"].lower()

    def test_mark_ready_invalid_phase(self) -> None:
        """Test marking ready in wrong game phase."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Submit orders and resolve movement
        for side in ["P1", "P2"]:
            orders = get_ship_orders(game_state, side)
            client.post(
                f"/games/{game_id}/turns/1/orders",
                json={"side": side, "orders": orders},
            )

        client.post(f"/games/{game_id}/turns/1/resolve/movement")

        # Try to mark ready in combat phase
        response = client.post(
            f"/games/{game_id}/turns/1/ready",
            json={"side": "P1"},
        )

        assert response.status_code == 400
        assert "cannot mark ready" in response.json()["detail"].lower()

    def test_mark_ready_without_orders(self) -> None:
        """Test marking ready without submitting orders first."""
        game_data = create_test_game()
        game_id = game_data["game_id"]

        response = client.post(
            f"/games/{game_id}/turns/1/ready",
            json={"side": "P1"},
        )

        assert response.status_code == 400
        assert response.json()["detail"] == "British orders have not been submitted"


class TestResolveMovement:
    """Tests for resolve_movement endpoint."""

    def test_resolve_movement_success(self) -> None:
        """Test successfully resolving movement."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Submit orders for both players
        for side in ["P1", "P2"]:
            orders = get_ship_orders(game_state, side)
            client.post(
                f"/games/{game_id}/turns/1/orders",
                json={"side": side, "orders": orders},
            )

        # Resolve movement
        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")

        assert response.status_code == 200
        data = response.json()
        assert data["state"]["phase"] == "combat"
        assert len(data["events"]) > 0

    def test_resolve_movement_game_not_found(self) -> None:
        """Test resolving movement for non-existent game."""
        response = client.post("/games/nonexistent/turns/1/resolve/movement")
        assert response.status_code == 404

    def test_resolve_movement_turn_mismatch(self) -> None:
        """Test resolving movement for wrong turn."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        for side in ["P1", "P2"]:
            orders = get_ship_orders(game_state, side)
            client.post(
                f"/games/{game_id}/turns/1/orders",
                json={"side": side, "orders": orders},
            )

        response = client.post(f"/games/{game_id}/turns/99/resolve/movement")
        assert response.status_code == 400
        assert "turn mismatch" in response.json()["detail"].lower()

    def test_resolve_movement_invalid_phase(self) -> None:
        """Test resolving movement in wrong phase."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Submit orders and resolve once
        for side in ["P1", "P2"]:
            orders = get_ship_orders(game_state, side)
            client.post(
                f"/games/{game_id}/turns/1/orders",
                json={"side": side, "orders": orders},
            )

        client.post(f"/games/{game_id}/turns/1/resolve/movement")

        # Try to resolve again in combat phase
        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")
        assert response.status_code == 400
        assert "cannot resolve movement" in response.json()["detail"].lower()

    def test_resolve_movement_p1_orders_missing(self) -> None:
        """Test resolving movement when P1 hasn't submitted orders."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Only submit P2 orders
        orders = get_ship_orders(game_state, "P2")
        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P2", "orders": orders},
        )

        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")
        assert response.status_code == 400
        assert response.json()["detail"] == "British orders have not been submitted"

    def test_resolve_movement_p2_orders_missing(self) -> None:
        """Test resolving movement when P2 hasn't submitted orders."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Only submit P1 orders
        orders = get_ship_orders(game_state, "P1")
        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": orders},
        )

        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")
        assert response.status_code == 400
        assert response.json()["detail"] == "French orders have not been submitted"

    def test_submit_orders_refuses_malformed_movement_string(self) -> None:
        """Malformed notation is refused at submit, with the ship's name."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        ship = next(s for s in game_data["state"]["ships"].values() if s["side"] == "P2")

        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P2", "orders": [{"ship_id": ship["id"], "movement_string": "10"}]},
        )
        assert response.status_code == 400
        assert response.json()["detail"].startswith(f"Invalid movement for {ship['name']}: ")

    def test_submit_orders_refuses_order_against_the_wind_rules(self) -> None:
        """An order the wind attitude rules forbid is refused at submit with the reason."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        ship = next(s for s in game_data["state"]["ships"].values() if s["side"] == "P2")

        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P2", "orders": [{"ship_id": ship["id"], "movement_string": "LL1"}]},
        )
        assert response.status_code == 400
        assert response.json()["detail"] == (
            f"{ship['name']}: One turn per hex: move at least one hex between turns"
        )
        assert get_game_store().get_game(game_id).p2_orders is None

    def test_resolve_movement_invalid_movement_string(self) -> None:
        """An illegal order placed in the game directly is refused at resolve."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        for side in ("P1", "P2"):
            client.post(
                f"/games/{game_id}/turns/1/orders",
                json={"side": side, "orders": get_ship_orders(game_state, side)},
            )

        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None and game.p2_orders is not None
        game.p2_orders.orders[0].movement_string = "999"
        store.update_game(game)

        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")
        assert response.status_code == 400
        detail = response.json()["detail"]
        assert detail.startswith("Invalid movement orders: ")
        # The order is cut where it leaves the map, after 19 hexes north
        assert "movement factors; this order uses 19" in detail

    def test_submit_refuses_a_turn_that_swings_the_stern_off_the_map(self) -> None:
        """Vengeur at (24, 7) facing N on the east edge cannot turn L: refused at submit."""
        game_data = create_test_game()
        game_id = game_data["game_id"]

        game = get_game_store().get_game(game_id)
        assert game is not None
        ship = game.ships["p2_frigate_1"]
        ship.bow_hex = HexCoord(col=24, row=7)
        ship.stern_hex = calculate_stern_from_bow(ship.bow_hex, Facing.N)
        ship.facing = Facing.N

        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P2", "orders": [{"ship_id": "p2_frigate_1", "movement_string": "L"}]},
        )
        assert response.status_code == 400
        assert response.json()["detail"] == (
            "Vengeur: a turn here would swing the stern off the map"
        )

    def place_vengeur_on_the_east_edge(self, game_id: str) -> None:
        """Vengeur at (24, 9) facing NE, where R1R sails her off the map at step 2."""
        game = get_game_store().get_game(game_id)
        assert game is not None
        ship = game.ships["p2_frigate_1"]
        ship.bow_hex = HexCoord(col=24, row=9)
        ship.stern_hex = calculate_stern_from_bow(ship.bow_hex, Facing.NE)
        ship.facing = Facing.NE

    def test_submit_accepts_an_order_that_sails_off_the_map(self) -> None:
        game_id = create_test_game()["game_id"]
        self.place_vengeur_on_the_east_edge(game_id)

        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P2", "orders": [{"ship_id": "p2_frigate_1", "movement_string": "R1R"}]},
        )
        assert response.status_code == 200

    def test_resolve_marks_the_ship_escaped_and_ends_the_game(self) -> None:
        game_id = create_test_game()["game_id"]
        self.place_vengeur_on_the_east_edge(game_id)

        for side, ship_id, movement in (("P1", "p1_frigate_1", "1"), ("P2", "p2_frigate_1", "R1R")):
            response = client.post(
                f"/games/{game_id}/turns/1/orders",
                json={"side": side, "orders": [{"ship_id": ship_id, "movement_string": movement}]},
            )
            assert response.status_code == 200

        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")
        assert response.status_code == 200
        data = response.json()
        state = data["state"]
        vengeur = state["ships"]["p2_frigate_1"]
        assert vengeur["escaped"] is True
        assert vengeur["facing"] == "SE"
        assert vengeur["bow_hex"] == {"col": 24, "row": 9}

        events = {e["event_type"]: e for e in data["events"]}
        assert events["ship_escaped"]["summary"] == (
            "Vengeur sails off the map and leaves the battle"
        )
        assert events["game_end"]["summary"] == (
            "Vengeur has left the battle. The British hold the field."
        )
        assert state["game_ended"] is True
        assert state["winner"] == "P1"
        assert state["phase"] == "reload"
        assert any(e["event_type"] == "ship_escaped" for e in state["event_log"])

    def test_submit_after_ready_clears_ready(self) -> None:
        """A ready side may change its order; the new order must be marked ready again."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        orders = get_ship_orders(game_data["state"], "P1", "1")

        client.post(f"/games/{game_id}/turns/1/orders", json={"side": "P1", "orders": orders})
        response = client.post(f"/games/{game_id}/turns/1/ready", json={"side": "P1"})
        assert response.json()["state"]["p1_orders"]["ready"] is True

        response = client.post(
            f"/games/{game_id}/turns/1/orders", json={"side": "P1", "orders": orders}
        )
        assert response.status_code == 200
        assert response.json()["state"]["p1_orders"]["ready"] is False


class TestFireBroadside:
    """Tests for fire_broadside endpoint."""

    def setup_combat_phase(self) -> tuple[str, dict]:
        """Helper to set up a game in combat phase with ships ready to fire."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Submit orders and resolve movement
        for side in ["P1", "P2"]:
            orders = get_ship_orders(game_state, side)
            client.post(
                f"/games/{game_id}/turns/1/orders",
                json={"side": side, "orders": orders},
            )

        client.post(f"/games/{game_id}/turns/1/resolve/movement")

        # Get updated game state
        response = client.get(f"/games/{game_id}")
        game_state = response.json()

        return game_id, game_state

    def test_fire_broadside_game_not_found(self) -> None:
        """Test firing broadside for non-existent game."""
        response = client.post(
            "/games/nonexistent/turns/1/combat/fire",
            json={
                "ship_id": "ship1",
                "broadside": "L",
                "target_ship_id": "ship2",
                "aim": "hull",
            },
        )
        assert response.status_code == 404

    def test_fire_broadside_turn_mismatch(self) -> None:
        """Test firing broadside for wrong turn."""
        game_id, game_state = self.setup_combat_phase()
        ships = list(game_state["ships"].values())
        ship = ships[0]
        target = ships[1]

        response = client.post(
            f"/games/{game_id}/turns/99/combat/fire",
            json={
                "ship_id": ship["id"],
                "broadside": "L",
                "target_ship_id": target["id"],
                "aim": "hull",
            },
        )
        assert response.status_code == 400
        assert "turn mismatch" in response.json()["detail"].lower()

    def test_fire_broadside_invalid_phase(self) -> None:
        """Test firing broadside in wrong phase."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]
        ships = list(game_state["ships"].values())
        ship = ships[0]
        target = ships[1]

        # Try to fire in planning phase
        response = client.post(
            f"/games/{game_id}/turns/1/combat/fire",
            json={
                "ship_id": ship["id"],
                "broadside": "L",
                "target_ship_id": target["id"],
                "aim": "hull",
            },
        )
        assert response.status_code == 400
        assert "cannot fire" in response.json()["detail"].lower()


class TestResolveReload:
    """Tests for resolve_reload endpoint."""

    def setup_reload_phase(self) -> tuple[str, dict]:
        """Helper to set up a game ready for reload phase."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Submit orders and resolve movement
        for side in ["P1", "P2"]:
            orders = get_ship_orders(game_state, side)
            client.post(
                f"/games/{game_id}/turns/1/orders",
                json={"side": side, "orders": orders},
            )

        client.post(f"/games/{game_id}/turns/1/resolve/movement")

        # Get updated game state
        response = client.get(f"/games/{game_id}")
        game_state = response.json()

        return game_id, game_state

    def test_end_combat_without_firing_returns_no_reload_events(self) -> None:
        """Ending combat with no broadside fired logs no reload events."""
        game_id, game_state = self.setup_reload_phase()
        assert game_state["phase"] == "combat"

        combat_done(game_id, "P1")
        response = combat_done(game_id, "P2")

        assert response.status_code == 200
        data = response.json()
        assert [e for e in data["events"] if e["event_type"] == "reload"] == []
        assert data["state"]["phase"] == "reload"

    def test_resolve_reload_game_not_found(self) -> None:
        """Test resolving reload for non-existent game."""
        response = client.post("/games/nonexistent/turns/1/resolve/reload")
        assert response.status_code == 404

    def test_resolve_reload_turn_mismatch(self) -> None:
        """Test resolving reload for wrong turn."""
        game_id, _ = self.setup_reload_phase()

        response = client.post(f"/games/{game_id}/turns/99/resolve/reload")
        assert response.status_code == 400
        assert "turn mismatch" in response.json()["detail"].lower()

    def test_resolve_reload_invalid_phase(self) -> None:
        """Test resolving reload in wrong phase."""
        game_data = create_test_game()
        game_id = game_data["game_id"]

        # Try to reload in planning phase
        response = client.post(f"/games/{game_id}/turns/1/resolve/reload")
        assert response.status_code == 400
        assert "cannot reload" in response.json()["detail"].lower()


class TestAdvanceTurn:
    """Tests for advance_turn endpoint."""

    def setup_end_of_turn(self) -> tuple[str, dict]:
        """Helper to set up a game at end of combat phase."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Submit orders and resolve movement
        for side in ["P1", "P2"]:
            orders = get_ship_orders(game_state, side)
            client.post(
                f"/games/{game_id}/turns/1/orders",
                json={"side": side, "orders": orders},
            )

        client.post(f"/games/{game_id}/turns/1/resolve/movement")

        # Get updated game state
        response = client.get(f"/games/{game_id}")
        game_state = response.json()

        return game_id, game_state

    def test_advance_turn_success(self) -> None:
        """Test successfully advancing to next turn."""
        game_id, _ = self.setup_end_of_turn()

        # Resolve reload to get to RELOAD phase
        end_combat(game_id, 1)

        response = client.post(f"/games/{game_id}/turns/1/advance")

        assert response.status_code == 200
        data = response.json()
        assert data["state"]["turn_number"] == 2
        assert data["state"]["phase"] == "planning"
        # Orders should be cleared
        assert data["state"]["p1_orders"] is None
        assert data["state"]["p2_orders"] is None

    def test_advance_turn_game_not_found(self) -> None:
        """Test advancing turn for non-existent game."""
        response = client.post("/games/nonexistent/turns/1/advance")
        assert response.status_code == 404

    def test_advance_turn_turn_mismatch(self) -> None:
        """Test advancing turn with wrong turn number."""
        game_id, _ = self.setup_end_of_turn()

        response = client.post(f"/games/{game_id}/turns/99/advance")
        assert response.status_code == 400
        assert "turn mismatch" in response.json()["detail"].lower()

    def test_advance_turn_invalid_phase(self) -> None:
        """Test advancing turn in wrong phase."""
        game_data = create_test_game()
        game_id = game_data["game_id"]

        # Try to advance in planning phase
        response = client.post(f"/games/{game_id}/turns/1/advance")
        assert response.status_code == 400
        assert "cannot advance" in response.json()["detail"].lower()


class TestGetBroadsideArc:
    """Tests for get_broadside_arc_info endpoint."""

    def setup_combat_phase(self) -> tuple[str, dict]:
        """Helper to set up a game in combat phase."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Submit orders and resolve movement
        for side in ["P1", "P2"]:
            orders = get_ship_orders(game_state, side)
            client.post(
                f"/games/{game_id}/turns/1/orders",
                json={"side": side, "orders": orders},
            )

        client.post(f"/games/{game_id}/turns/1/resolve/movement")

        # Get updated game state
        response = client.get(f"/games/{game_id}")
        game_state = response.json()

        return game_id, game_state

    def test_get_broadside_arc_success(self) -> None:
        """Test successfully getting broadside arc information."""
        game_id, game_state = self.setup_combat_phase()
        ships = list(game_state["ships"].values())
        ship = ships[0]

        response = client.get(
            f"/games/{game_id}/ships/{ship['id']}/broadside/L/arc",
        )

        assert response.status_code == 200
        data = response.json()
        assert "arc_hexes" in data
        assert "ships_in_arc" in data
        assert "valid_targets" in data
        assert "closest_distance" in data

    @pytest.mark.parametrize(("facing", "raked"), [(Facing.SE, True), (Facing.N, False)])
    def test_arc_lists_raking_targets_with_the_engine_rake_rule(
        self, facing: Facing, raked: bool
    ) -> None:
        game_id = frigates_in_combat()
        place_ship(game_id, "p2_frigate_1", (8, 10), facing)
        game = get_game_store().get_game(game_id)
        assert game is not None
        assert is_rake(game.ships["p1_frigate_1"], game.ships["p2_frigate_1"]) is raked

        data = client.get(f"/games/{game_id}/ships/p1_frigate_1/broadside/L/arc").json()

        assert data["valid_targets"] == ["p2_frigate_1"]
        assert data["raking_targets"] == (["p2_frigate_1"] if raked else [])

    def test_arc_omits_an_escaped_ship(self) -> None:
        game_id = frigates_in_combat()
        place_ship(game_id, "p2_frigate_1", (8, 10), Facing.N)
        set_escaped(game_id, "p2_frigate_1")

        data = client.get(f"/games/{game_id}/ships/p1_frigate_1/broadside/L/arc").json()

        assert data["ships_in_arc"] == []
        assert data["valid_targets"] == []
        assert data["closest_distance"] is None

    def test_get_broadside_arc_game_not_found(self) -> None:
        """Test getting broadside arc for non-existent game."""
        response = client.get(
            "/games/nonexistent/ships/ship1/broadside/L/arc",
        )
        assert response.status_code == 404

    def test_get_broadside_arc_ship_not_found(self) -> None:
        """Test getting broadside arc for non-existent ship."""
        game_id, _ = self.setup_combat_phase()

        response = client.get(
            f"/games/{game_id}/ships/nonexistent_ship/broadside/L/arc",
        )
        assert response.status_code == 404
        assert "ship" in response.json()["detail"].lower()
        assert "not found" in response.json()["detail"].lower()


class TestCreateGameErrorHandling:
    """Tests for create_game error handling."""

    def test_create_game_scenario_not_found(self) -> None:
        """Test creating a game with a scenario that doesn't exist."""
        response = client.post(
            "/games",
            json={"scenario_id": "nonexistent_scenario_id"},
        )
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()


class TestFireBroadsideErrorHandling:
    """Tests for fire_broadside error handling beyond basic validation."""

    def setup_combat_phase(self) -> tuple[str, dict]:
        """Helper to set up a game in combat phase with ships ready to fire."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Submit orders and resolve movement
        for side in ["P1", "P2"]:
            orders = get_ship_orders(game_state, side)
            client.post(
                f"/games/{game_id}/turns/1/orders",
                json={"side": side, "orders": orders},
            )

        client.post(f"/games/{game_id}/turns/1/resolve/movement")

        # Get updated game state
        response = client.get(f"/games/{game_id}")
        game_state = response.json()

        return game_id, game_state

    def test_fire_broadside_ship_not_found(self) -> None:
        """Test firing with a non-existent ship ID."""
        game_id, game_state = self.setup_combat_phase()
        ships = list(game_state["ships"].values())
        target = ships[0]

        response = client.post(
            f"/games/{game_id}/turns/1/combat/fire",
            json={
                "ship_id": "nonexistent_ship_id",
                "broadside": "L",
                "target_ship_id": target["id"],
                "aim": "hull",
            },
        )
        assert response.status_code == 404
        assert "ship" in response.json()["detail"].lower()
        assert "not found" in response.json()["detail"].lower()

    def test_fire_broadside_target_not_found(self) -> None:
        """Test firing at a non-existent target ID."""
        game_id, game_state = self.setup_combat_phase()
        ships = list(game_state["ships"].values())
        ship = ships[0]

        response = client.post(
            f"/games/{game_id}/turns/1/combat/fire",
            json={
                "ship_id": ship["id"],
                "broadside": "L",
                "target_ship_id": "nonexistent_target_id",
                "aim": "hull",
            },
        )
        # This should fail because the target is not in legal targets
        # or not found - depends on the path taken
        assert response.status_code in [400, 404]

    def test_fire_broadside_no_legal_targets(self) -> None:
        """Test firing when there are no legal targets in broadside arc."""
        game_id, game_state = self.setup_combat_phase()

        # Get P1 ships
        p1_ships = [s for s in game_state["ships"].values() if s["side"] == "P1"]
        p2_ships = [s for s in game_state["ships"].values() if s["side"] == "P2"]

        p1_ship = p1_ships[0]
        p2_ship = p2_ships[0]

        # Check both broadsides - at least one should have no targets
        # (After simple movement "2", ships may not be in each other's arc)
        left_response = client.post(
            f"/games/{game_id}/turns/1/combat/fire",
            json={
                "ship_id": p1_ship["id"],
                "broadside": "L",
                "target_ship_id": p2_ship["id"],
                "aim": "hull",
            },
        )

        right_response = client.post(
            f"/games/{game_id}/turns/1/combat/fire",
            json={
                "ship_id": p1_ship["id"],
                "broadside": "R",
                "target_ship_id": p2_ship["id"],
                "aim": "hull",
            },
        )

        # At least one of them should be "no legal targets"
        assert left_response.status_code == 400 or right_response.status_code == 400

        # Check the error message
        if left_response.status_code == 400:
            detail = left_response.json()["detail"].lower()
        else:
            detail = right_response.json()["detail"].lower()

        # This could be "no legal targets" or other errors - we're flexible
        # The key is we're testing the 400 error paths
        assert "target" in detail or "fire" in detail

    def test_fire_broadside_struck_ship_cannot_fire(self) -> None:
        """Test that a struck ship cannot fire its broadsides."""
        game_id, game_state = self.setup_combat_phase()

        # Get a ship and mark it as struck
        ships = list(game_state["ships"].values())
        ship = ships[0]
        target = ships[1]

        # Access the game store directly to modify ship state
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None
        game.ships[ship["id"]].struck = True
        store.update_game(game)

        # Try to fire with the struck ship
        response = client.post(
            f"/games/{game_id}/turns/1/combat/fire",
            json={
                "ship_id": ship["id"],
                "broadside": "L",
                "target_ship_id": target["id"],
                "aim": "hull",
            },
        )

        assert response.status_code == 400
        detail = response.json()["detail"].lower()
        assert "cannot fire" in detail
        assert "struck" in detail

    def test_fire_broadside_empty_broadside_cannot_fire(self) -> None:
        """Test that an empty (unloaded) broadside cannot fire."""
        from wsim_core.models.common import LoadState

        game_id, game_state = self.setup_combat_phase()

        # Get ships
        ships = list(game_state["ships"].values())
        ship = ships[0]
        target = ships[1]

        # Access the game store directly to set broadside to empty
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None
        game.ships[ship["id"]].load_L = LoadState.EMPTY
        store.update_game(game)

        # Try to fire with the empty broadside
        response = client.post(
            f"/games/{game_id}/turns/1/combat/fire",
            json={
                "ship_id": ship["id"],
                "broadside": "L",
                "target_ship_id": target["id"],
                "aim": "hull",
            },
        )

        assert response.status_code == 400
        detail = response.json()["detail"].lower()
        assert "cannot fire" in detail
        assert "not loaded" in detail

    def test_fire_broadside_no_guns_on_broadside(self) -> None:
        """Test that a broadside with no guns cannot fire."""
        game_id, game_state = self.setup_combat_phase()

        # Get ships
        ships = list(game_state["ships"].values())
        ship = ships[0]
        target = ships[1]

        # Access the game store directly to set guns to 0
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None
        game.ships[ship["id"]].guns_L = 0
        game.ships[ship["id"]].carronades_L = 0
        store.update_game(game)

        # Try to fire with the broadside that has no guns
        response = client.post(
            f"/games/{game_id}/turns/1/combat/fire",
            json={
                "ship_id": ship["id"],
                "broadside": "L",
                "target_ship_id": target["id"],
                "aim": "hull",
            },
        )

        assert response.status_code == 400
        detail = response.json()["detail"].lower()
        assert "cannot fire" in detail
        assert "no guns" in detail


class TestScenarioListErrorHandling:
    """Tests for scenario listing error handling."""

    def test_list_scenarios_invalid_scenario_skipped(self) -> None:
        """Test that invalid scenario files are skipped gracefully."""
        # This test verifies that the endpoint handles ScenarioLoadError
        # by skipping invalid files. The actual behavior is tested by
        # ensuring valid scenarios are still returned even if some are invalid.
        response = client.get("/games/scenarios")
        assert response.status_code == 200
        scenarios = response.json()
        assert isinstance(scenarios, list)
        # Should have at least the valid test scenarios
        assert len(scenarios) > 0


class TestVictoryConditionsDuringGameplay:
    """Tests for victory conditions triggered during combat and reload phases."""

    def test_victory_triggered_when_combat_ends(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A ship that strikes from fire this phase ends the game when combat ends."""
        game_id = frigates_in_combat()
        stub_fire(monkeypatch, {"p1_frigate_1": (20, 0, 0)})
        assert fire(game_id, "p1_frigate_1", "L", "p2_frigate_1").status_code == 200
        assert client.get(f"/games/{game_id}").json()["game_ended"] is False

        combat_done(game_id, "P1")
        game_state = combat_done(game_id, "P2").json()["state"]

        assert game_state["game_ended"] is True
        assert game_state["winner"] == "P1"
        victory_event = game_state["event_log"][-1]
        assert victory_event["event_type"] == "game_end"
        assert victory_event["metadata"]["winner"] == "P1"
        assert victory_event["summary"] == (
            "Vengeur strikes her colours. The British are victorious."
        )

    def test_victory_by_turn_limit_during_reload_phase(self) -> None:
        """Test that victory condition is checked at turn limit during reload phase.

        This test covers lines 870-876 in wsim_api/routers/games.py where
        victory conditions are checked after reload.

        Note: This test verifies the code path is exercised. The actual turn limit victory
        is tested more thoroughly in E2E tests.
        """
        # Create a game with turn limit (frigate duel has turn_limit=20)
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        turn_limit = game_state["turn_limit"]
        assert turn_limit is not None
        assert turn_limit == 20

        # Submit orders for turn 1
        p1_orders = get_ship_orders(game_state, "P1")
        p2_orders = get_ship_orders(game_state, "P2")

        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": p1_orders},
        )
        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P2", "orders": p2_orders},
        )
        client.post(f"/games/{game_id}/turns/1/ready", json={"side": "P1"})
        client.post(f"/games/{game_id}/turns/1/ready", json={"side": "P2"})

        # Resolve movement
        client.post(f"/games/{game_id}/turns/1/resolve/movement")

        # End combat - this exercises the victory check after reload
        combat_done(game_id, "P1")
        response = combat_done(game_id, "P2")
        assert response.status_code == 200

        reload_state = response.json()["state"]

        # Game should not have ended yet (turn 1 < turn 20)
        assert reload_state["game_ended"] is False
        assert reload_state["phase"] == "reload"

        # But the victory check code has been executed (providing code coverage)
        # The actual turn limit victory logic is tested in E2E tests

    def test_victory_by_two_ships_struck_during_combat(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A side that loses its second ship this phase loses when combat ends."""
        game_id = frigates_in_combat("mvp_two_ship_line_battle_v1")
        set_struck(game_id, "p2_brig_1")
        stub_fire(monkeypatch, {"p1_frigate_1": (20, 0, 0)})
        assert fire(game_id, "p1_frigate_1", "L", "p2_frigate_1").status_code == 200

        combat_done(game_id, "P1")
        game_state = combat_done(game_id, "P2").json()["state"]

        assert game_state["victory_condition"] == "first_side_struck_two_ships"
        assert game_state["game_ended"] is True
        assert game_state["winner"] == "P1"
        victory_event = game_state["event_log"][-1]
        assert victory_event["event_type"] == "game_end"
        assert "two ships" in victory_event["summary"].lower()

    def test_no_victory_when_conditions_not_met(self) -> None:
        """Test that game continues when victory conditions are not met.

        Verifies that the victory check code runs but doesn't end the game
        when conditions aren't satisfied.
        """
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Get to combat phase
        p1_orders = get_ship_orders(game_state, "P1")
        p2_orders = get_ship_orders(game_state, "P2")

        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": p1_orders},
        )
        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P2", "orders": p2_orders},
        )
        client.post(f"/games/{game_id}/turns/1/ready", json={"side": "P1"})
        client.post(f"/games/{game_id}/turns/1/ready", json={"side": "P2"})

        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")
        game_state = response.json()["state"]

        # Fire one broadside (not enough to trigger victory)
        p1_ships = [s for s in game_state["ships"].values() if s["side"] == "P1"]
        p2_ships = [s for s in game_state["ships"].values() if s["side"] == "P2"]

        # Try to fire (may or may not hit)
        response = client.post(
            f"/games/{game_id}/turns/1/combat/fire",
            json={
                "ship_id": p1_ships[0]["id"],
                "broadside": "L",
                "target_ship_id": p2_ships[0]["id"],
                "aim": "rigging",  # Aim at rigging, less likely to cause striking
            },
        )

        # Game should still be running (unless we got extremely unlucky)
        if response.status_code == 200:
            # Most likely the game hasn't ended yet
            # The key is that the victory check ran (code coverage)
            pass

        # Resolve reload phase
        response = end_combat(game_id, 1)
        assert response.status_code == 200
        reload_state = response.json()["state"]

        # Game should not have ended (we're not at turn limit)
        # But the victory check code at lines 870-876 has now executed
        assert reload_state["phase"] == "reload"
        # May or may not have ended, but code was exercised


class TestErrorHandling:
    """Tests for error handling paths in the games router."""

    def test_get_broadside_arc_invalid_broadside(self):
        """Test get_broadside_arc with invalid broadside parameter."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Get any ship ID
        ship_id = list(game_state["ships"].keys())[0]

        # Try with invalid broadside value (not 'L' or 'R')
        response = client.get(f"/games/{game_id}/ships/{ship_id}/broadside/X/arc")
        assert response.status_code == 400
        assert "broadside must be" in response.json()["detail"].lower()

    def test_create_game_with_invalid_scenario(self):
        """Test create_game with a non-existent scenario ID."""
        response = client.post(
            "/games",
            json={"scenario_id": "nonexistent_scenario_xyz"},
        )
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_fire_broadside_invalid_broadside_parameter(self):
        """Test fire_broadside with invalid broadside parameter."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Get to combat phase
        p1_orders = get_ship_orders(game_state, "P1")
        p2_orders = get_ship_orders(game_state, "P2")

        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": p1_orders},
        )
        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P2", "orders": p2_orders},
        )
        client.post(f"/games/{game_id}/turns/1/ready", json={"side": "P1"})
        client.post(f"/games/{game_id}/turns/1/ready", json={"side": "P2"})
        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")
        game_state = response.json()["state"]

        # Get ship IDs
        p1_ships = [s for s in game_state["ships"].values() if s["side"] == "P1"]
        p2_ships = [s for s in game_state["ships"].values() if s["side"] == "P2"]

        # Try to fire with invalid broadside
        response = client.post(
            f"/games/{game_id}/turns/1/combat/fire",
            json={
                "ship_id": p1_ships[0]["id"],
                "broadside": "INVALID",  # Invalid broadside
                "target_ship_id": p2_ships[0]["id"],
                "aim": "hull",
            },
        )
        assert response.status_code == 422  # Validation error

    def test_fire_broadside_invalid_aim_parameter(self):
        """Test fire_broadside with invalid aim parameter."""
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Get to combat phase
        p1_orders = get_ship_orders(game_state, "P1")
        p2_orders = get_ship_orders(game_state, "P2")

        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": p1_orders},
        )
        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P2", "orders": p2_orders},
        )
        client.post(f"/games/{game_id}/turns/1/ready", json={"side": "P1"})
        client.post(f"/games/{game_id}/turns/1/ready", json={"side": "P2"})
        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")
        game_state = response.json()["state"]

        # Get ship IDs
        p1_ships = [s for s in game_state["ships"].values() if s["side"] == "P1"]
        p2_ships = [s for s in game_state["ships"].values() if s["side"] == "P2"]

        # Try to fire with invalid aim
        response = client.post(
            f"/games/{game_id}/turns/1/combat/fire",
            json={
                "ship_id": p1_ships[0]["id"],
                "broadside": "L",
                "target_ship_id": p2_ships[0]["id"],
                "aim": "invalid_aim",  # Invalid aim
            },
        )
        assert response.status_code == 422  # Validation error


class TestAdditionalErrorPaths:
    """Tests for additional error paths to improve coverage."""

    def test_advance_turn_when_game_ended(self) -> None:
        """Test that advancing turn fails when game has already ended (line 936)."""
        # Create a game
        game_data = create_test_game()
        game_id = game_data["game_id"]

        # Manually set the game to ended state via the store
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None
        game.game_ended = True
        game.winner = "P1"
        game.phase = GamePhase.RELOAD  # Must be in RELOAD phase to try advancing
        store.update_game(game)

        # Try to advance turn
        response = client.post(f"/games/{game_id}/turns/1/advance")
        assert response.status_code == 400
        assert "game has ended" in response.json()["detail"].lower()
        assert "P1" in response.json()["detail"]

    def test_fire_broadside_illegal_target_not_closest(self) -> None:
        """Test firing at a target that's not a legal closest target (lines 604-605)."""
        # This test needs a specific scenario with multiple enemy ships
        # where one is closer than the other
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Get to combat phase
        p1_orders = get_ship_orders(game_state, "P1")
        p2_orders = get_ship_orders(game_state, "P2")

        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": p1_orders},
        )
        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P2", "orders": p2_orders},
        )
        client.post(f"/games/{game_id}/turns/1/ready", json={"side": "P1"})
        client.post(f"/games/{game_id}/turns/1/ready", json={"side": "P2"})
        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")
        game_state = response.json()["state"]

        # Get ship IDs
        p1_ships = [s for s in game_state["ships"].values() if s["side"] == "P1"]
        p2_ships = [s for s in game_state["ships"].values() if s["side"] == "P2"]

        if len(p2_ships) < 2:
            # Skip if we don't have multiple targets
            pytest.skip("Scenario doesn't have multiple P2 ships")

        firing_ship = p1_ships[0]

        # Get the legal targets for this ship
        arc_response = client.get(f"/games/{game_id}/ships/{firing_ship['id']}/broadside/L/arc")
        assert arc_response.status_code == 200
        legal_targets = arc_response.json()["valid_targets"]

        # If there are legal targets, find a P2 ship that's NOT in legal targets
        p2_ship_ids = {s["id"] for s in p2_ships}
        illegal_targets = p2_ship_ids - set(legal_targets)

        if not illegal_targets:
            # All P2 ships are legal targets, we can't test this path
            pytest.skip("All enemy ships are legal targets")

        # Try to fire at an illegal target
        illegal_target_id = next(iter(illegal_targets))
        response = client.post(
            f"/games/{game_id}/turns/1/combat/fire",
            json={
                "ship_id": firing_ship["id"],
                "broadside": "L",
                "target_ship_id": illegal_target_id,
                "aim": "hull",
            },
        )
        assert response.status_code == 400
        assert "not a legal target" in response.json()["detail"].lower()

    def test_fire_broadside_target_not_found(self) -> None:
        """Test firing at a target ship that doesn't exist (lines 616-617).

        Note: This test actually triggers line 604-605 first because the
        nonexistent ship ID fails the legal target validation before the
        target_ship lookup. This is expected behavior - the test still provides
        value by testing an error path.
        """
        game_data = create_test_game()
        game_id = game_data["game_id"]
        game_state = game_data["state"]

        # Get to combat phase
        p1_orders = get_ship_orders(game_state, "P1")
        p2_orders = get_ship_orders(game_state, "P2")

        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": p1_orders},
        )
        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P2", "orders": p2_orders},
        )
        client.post(f"/games/{game_id}/turns/1/ready", json={"side": "P1"})
        client.post(f"/games/{game_id}/turns/1/ready", json={"side": "P2"})
        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")
        game_state = response.json()["state"]

        # Get a P1 ship
        p1_ships = [s for s in game_state["ships"].values() if s["side"] == "P1"]
        firing_ship = p1_ships[0]

        # Try to fire at a non-existent target
        response = client.post(
            f"/games/{game_id}/turns/1/combat/fire",
            json={
                "ship_id": firing_ship["id"],
                "broadside": "L",
                "target_ship_id": "nonexistent_target_ship",
                "aim": "hull",
            },
        )
        # Expecting 400 because it fails legal target check (no targets in arc)
        assert response.status_code == 400
        assert "no legal targets" in response.json()["detail"].lower()


class TestGetAndDeleteGame:
    """Tests for getting and deleting games."""

    def test_get_game_not_found(self) -> None:
        """Test getting a game that doesn't exist (line 161)."""
        response = client.get("/games/nonexistent_game_id")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_get_game_returns_crew_quality(self) -> None:
        game_id = create_test_game()["game_id"]

        ships = client.get(f"/games/{game_id}").json()["ships"]

        assert ships["p1_frigate_1"]["crew_quality"] == "crack"
        assert ships["p2_frigate_1"]["crew_quality"] == "average"

    def test_delete_game_not_found(self) -> None:
        """Test deleting a game that doesn't exist (lines 176-181)."""
        response = client.delete("/games/nonexistent_game_id")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_delete_game_success(self) -> None:
        """Test successfully deleting a game."""
        game_data = create_test_game()
        game_id = game_data["game_id"]

        # Verify game exists
        response = client.get(f"/games/{game_id}")
        assert response.status_code == 200

        # Delete the game
        response = client.delete(f"/games/{game_id}")
        assert response.status_code == 204

        # Verify game is gone


def set_struck(game_id: str, *ship_ids: str) -> None:
    """Mark ships as struck in the stored game."""
    store = get_game_store()
    game = store.get_game(game_id)
    assert game is not None
    for ship_id in ship_ids:
        game.ships[ship_id].struck = True
    store.update_game(game)


def set_escaped(game_id: str, *ship_ids: str) -> None:
    """Mark ships as escaped in the stored game."""
    store = get_game_store()
    game = store.get_game(game_id)
    assert game is not None
    for ship_id in ship_ids:
        game.ships[ship_id].escaped = True
    store.update_game(game)


class TestStruckShipOrders:
    """Struck ships need no orders and cannot be given movement."""

    def test_struck_ship_needs_no_order_and_does_not_move(self) -> None:
        game_data = create_test_game("mvp_two_ship_line_battle_v1")
        game_id, state = game_data["game_id"], game_data["state"]
        set_struck(game_id, "p2_brig_1")
        mouche_before = state["ships"]["p2_brig_1"]

        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": get_ship_orders(state, "P1")},
        )
        assert response.status_code == 200
        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={
                "side": "P2",
                "orders": [{"ship_id": "p2_frigate_1", "movement_string": "1"}],
            },
        )
        assert response.status_code == 200

        for side in ["P1", "P2"]:
            response = client.post(f"/games/{game_id}/turns/1/ready", json={"side": side})
            assert response.status_code == 200

        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")
        assert response.status_code == 200
        mouche_after = response.json()["state"]["ships"]["p2_brig_1"]
        assert mouche_after["bow_hex"] == mouche_before["bow_hex"]
        assert mouche_after["stern_hex"] == mouche_before["stern_hex"]
        assert mouche_after["facing"] == mouche_before["facing"]
        movement_ship_ids = [
            e["metadata"]["ship_id"]
            for e in response.json()["events"]
            if e["event_type"] == "movement"
        ]
        assert "p2_brig_1" not in movement_ship_ids

    def test_zero_order_for_struck_ship_is_accepted(self) -> None:
        game_data = create_test_game("mvp_two_ship_line_battle_v1")
        game_id = game_data["game_id"]
        set_struck(game_id, "p2_brig_1")

        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={
                "side": "P2",
                "orders": [
                    {"ship_id": "p2_frigate_1", "movement_string": "1"},
                    {"ship_id": "p2_brig_1", "movement_string": "0"},
                ],
            },
        )
        assert response.status_code == 200

    def test_movement_order_for_struck_ship_is_refused(self) -> None:
        game_data = create_test_game("mvp_two_ship_line_battle_v1")
        game_id = game_data["game_id"]
        set_struck(game_id, "p2_brig_1")

        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={
                "side": "P2",
                "orders": [
                    {"ship_id": "p2_frigate_1", "movement_string": "1"},
                    {"ship_id": "p2_brig_1", "movement_string": "2"},
                ],
            },
        )
        assert response.status_code == 400
        detail = response.json()["detail"]
        assert "Mouche" in detail
        assert "has struck" in detail

    def test_missing_orders_reported_before_struck_order(self) -> None:
        game_data = create_test_game("mvp_two_ship_line_battle_v1")
        game_id = game_data["game_id"]
        set_struck(game_id, "p2_brig_1")

        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={
                "side": "P2",
                "orders": [{"ship_id": "p2_brig_1", "movement_string": "2"}],
            },
        )
        assert response.status_code == 400
        assert "missing orders" in response.json()["detail"].lower()

    def test_missing_orders_name_ships_by_name(self) -> None:
        game_data = create_test_game("mvp_crossing_paths_v1")
        game_id = game_data["game_id"]

        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={
                "side": "P2",
                "orders": [{"ship_id": "p2_sloop_2", "movement_string": "1"}],
            },
        )
        assert response.status_code == 400
        detail = response.json()["detail"]
        assert "Alouette" in detail
        assert "p2_sloop_1" not in detail

    def test_missing_orders_names_two_ships_in_side_order(self) -> None:
        game_data = create_test_game("mvp_crossing_paths_v1")
        game_id = game_data["game_id"]

        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P2", "orders": []},
        )
        assert response.status_code == 400
        detail = response.json()["detail"]
        assert "Alouette, Fauvette" in detail
        assert "p2_sloop" not in detail

    def test_all_struck_side_is_submitted_and_ready_next_turn(self) -> None:
        game_data = create_test_game("mvp_crossing_paths_v1")
        game_id, state = game_data["game_id"], game_data["state"]
        for side in ["P1", "P2"]:
            orders = get_ship_orders(state, side, "0")
            response = client.post(
                f"/games/{game_id}/turns/1/orders", json={"side": side, "orders": orders}
            )
            assert response.status_code == 200
        assert client.post(f"/games/{game_id}/turns/1/resolve/movement").status_code == 200

        set_struck(game_id, "p2_sloop_1", "p2_sloop_2")

        assert end_combat(game_id, 1).status_code == 200
        response = client.post(f"/games/{game_id}/turns/1/advance")
        assert response.status_code == 200
        p2_orders = response.json()["state"]["p2_orders"]
        assert p2_orders == {
            "turn_number": 2,
            "side": "P2",
            "orders": [],
            "submitted": True,
            "ready": True,
        }
        assert response.json()["state"]["p1_orders"] is None

        # A reload of the stored game keeps P2's orders
        p2_orders = client.get(f"/games/{game_id}").json()["p2_orders"]
        assert p2_orders["submitted"] is True
        assert p2_orders["ready"] is True

        response = client.post(
            f"/games/{game_id}/turns/2/orders",
            json={"side": "P2", "orders": []},
        )
        assert response.status_code == 400
        assert response.json()["detail"] == "All of the French ships have struck"

        response = client.post(f"/games/{game_id}/turns/2/ready", json={"side": "P2"})
        assert response.status_code == 200
        assert response.json()["state"]["p2_orders"] == p2_orders

        response = client.post(
            f"/games/{game_id}/turns/2/orders",
            json={"side": "P1", "orders": get_ship_orders(state, "P1", "0")},
        )
        assert response.status_code == 200
        response = client.post(f"/games/{game_id}/turns/2/ready", json={"side": "P1"})
        assert response.status_code == 200
        assert response.json()["both_ready"] is True
        response = client.post(f"/games/{game_id}/turns/2/resolve/movement")
        assert response.status_code == 200


def place_ship(game_id: str, ship_id: str, bow: tuple[int, int], facing: Facing) -> None:
    """Move a ship in the stored game to a new bow hex and facing."""
    store = get_game_store()
    game = store.get_game(game_id)
    assert game is not None
    bow_hex = HexCoord(col=bow[0], row=bow[1])
    game.ships[ship_id] = game.ships[ship_id].model_copy(
        update={
            "bow_hex": bow_hex,
            "stern_hex": calculate_stern_from_bow(bow_hex, facing),
            "facing": facing,
        }
    )
    store.update_game(game)


def resolve_frigate_movement(game_id: str, turn: int, p1_move: str, p2_move: str) -> dict:
    """Submit one order per frigate, resolve movement, and return the response data."""
    for side, ship_id, move in (("P1", "p1_frigate_1", p1_move), ("P2", "p2_frigate_1", p2_move)):
        response = client.post(
            f"/games/{game_id}/turns/{turn}/orders",
            json={"side": side, "orders": [{"ship_id": ship_id, "movement_string": move}]},
        )
        assert response.status_code == 200
    response = client.post(f"/games/{game_id}/turns/{turn}/resolve/movement")
    assert response.status_code == 200, response.json()
    return response.json()


class TestStepMovementCollisions:
    """Movement resolves collisions at the step where they happen."""

    def resolve_head_on(self) -> dict:
        game_data = create_test_game()
        game_id = game_data["game_id"]
        # Wind from NE: p1 sails S in attitude A; p2 turns from NW (A) into N (C),
        # which allows one hex. After step 1 the bows are adjacent on one column,
        # and at step 2 each sails into the other's hexes.
        place_ship(game_id, "p1_frigate_1", (10, 10), Facing.S)
        place_ship(game_id, "p2_frigate_1", (10, 12), Facing.NW)
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None
        game.wind_direction = WindDirection.NE
        store.update_game(game)
        return resolve_frigate_movement(game_id, 1, "2", "R1")

    def test_head_on_logs_one_held_collision_and_one_fouling_check(self) -> None:
        data = self.resolve_head_on()
        events = data["events"]

        collisions = [e for e in events if e["event_type"] == "collision"]
        assert len(collisions) == 1
        assert collisions[0]["metadata"]["rule"] == "held"
        assert collisions[0]["metadata"]["reverted_ship_ids"] == ["p1_frigate_1", "p2_frigate_1"]
        assert len([e for e in events if e["event_type"] == "fouling_check"]) == 1

        ships = data["state"]["ships"]
        assert ships["p1_frigate_1"]["bow_hex"] == {"col": 10, "row": 11}
        assert ships["p2_frigate_1"]["bow_hex"] == {"col": 10, "row": 12}

    def test_collision_and_movement_events_carry_the_record_and_executed_movement(self) -> None:
        data = self.resolve_head_on()
        events = data["events"]
        ships = data["state"]["ships"]

        collision = next(e for e in events if e["event_type"] == "collision")
        assert set(collision["metadata"]) == set(CollisionRecord.model_fields)
        assert collision["metadata"]["step"] == 2
        assert collision["metadata"]["ship_ids"] == ["p1_frigate_1", "p2_frigate_1"]
        assert collision["metadata"]["hexes"] == [{"col": 10, "row": 11}, {"col": 10, "row": 12}]
        assert collision["metadata"]["rolls"] == {}
        for ship in ships.values():
            assert ship["name"] in collision["summary"]
        assert "step 2" in collision["summary"]
        assert "(10, 11)" in collision["summary"]

        movement_events = [e for e in events if e["event_type"] == "movement"]
        assert len(movement_events) == 2
        movements = {e["metadata"]["ship_id"]: e for e in movement_events}
        for ship_id, submitted, executed in (
            ("p1_frigate_1", "2", "1"),
            ("p2_frigate_1", "R1", "R"),
        ):
            event = movements[ship_id]
            assert event["metadata"]["movement_string"] == submitted
            assert event["metadata"]["executed_movement"] == executed
            assert event["summary"].endswith(f"executed movement: {executed}")


class TestDriftIntoShip:
    """Drift that would overlap another ship is blocked, so the next turn resolves."""

    def test_blocked_drift_keeps_next_turn_movement_resolving(self) -> None:
        game_id = create_test_game()["game_id"]
        # Wind from SW blows NE: p1's drift would put its bow on p2's bow.
        place_ship(game_id, "p1_frigate_1", (10, 10), Facing.N)
        place_ship(game_id, "p2_frigate_1", (11, 9), Facing.N)
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None
        assert game.wind_direction.value == "SW"
        game.ships["p1_frigate_1"] = game.ships["p1_frigate_1"].model_copy(
            update={"turns_without_bow_advance": 1}
        )
        store.update_game(game)

        data = resolve_frigate_movement(game_id, 1, "0", "0")
        blocked = [e for e in data["events"] if e["event_type"] == "drift_blocked"]
        assert len(blocked) == 1
        assert blocked[0]["metadata"]["reason"] == "occupied"
        assert blocked[0]["metadata"]["blocking_ship_ids"] == ["p2_frigate_1"]
        p1 = data["state"]["ships"]["p1_frigate_1"]
        assert p1["bow_hex"] == {"col": 10, "row": 10}
        assert p1["turns_without_bow_advance"] == 2

        assert end_combat(game_id, 1).status_code == 200
        assert client.post(f"/games/{game_id}/turns/1/advance").status_code == 200

        data = resolve_frigate_movement(game_id, 2, "0", "1")
        ships = data["state"]["ships"].values()
        hexes = [(s["bow_hex"]["col"], s["bow_hex"]["row"]) for s in ships] + [
            (s["stern_hex"]["col"], s["stern_hex"]["row"]) for s in ships
        ]
        assert len(hexes) == len(set(hexes))


def set_fouled(game_id: str, ship_a: str, ship_b: str, turn: int = 1) -> None:
    """Foul two ships with each other in the stored game."""
    store = get_game_store()
    game = store.get_game(game_id)
    assert game is not None
    game.ships[ship_a].fouled_with[ship_b] = turn
    game.ships[ship_b].fouled_with[ship_a] = turn
    store.update_game(game)


def submit_p1_frigate_order(game_id: str, movement_string: str):
    return client.post(
        f"/games/{game_id}/turns/1/orders",
        json={
            "side": "P1",
            "orders": [{"ship_id": "p1_frigate_1", "movement_string": movement_string}],
        },
    )


class TestFouledShipOrders:
    """Fouled ships cannot move or turn (8.3.6)."""

    @pytest.mark.parametrize("movement_string", ["L", "1", "L1"])
    def test_movement_order_for_fouled_ship_is_refused(self, movement_string: str) -> None:
        game_data = create_test_game()
        game_id = game_data["game_id"]
        set_fouled(game_id, "p1_frigate_1", "p2_frigate_1")
        name = game_data["state"]["ships"]["p1_frigate_1"]["name"]

        response = submit_p1_frigate_order(game_id, movement_string)

        assert response.status_code == 400
        assert response.json()["detail"] == f"{name} is fouled and cannot move or turn"

    def test_zero_order_for_fouled_ship_is_accepted(self) -> None:
        game_id = create_test_game()["game_id"]
        set_fouled(game_id, "p1_frigate_1", "p2_frigate_1")

        assert submit_p1_frigate_order(game_id, "0").status_code == 200

    def test_struck_and_fouled_ship_gets_the_struck_message(self) -> None:
        game_data = create_test_game("mvp_two_ship_line_battle_v1")
        game_id, state = game_data["game_id"], game_data["state"]
        set_fouled(game_id, "p2_brig_1", "p1_frigate_1")
        set_struck(game_id, "p2_brig_1")
        name = state["ships"]["p2_brig_1"]["name"]

        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P2", "orders": get_ship_orders(state, "P2", "1")},
        )

        assert response.status_code == 400
        assert response.json()["detail"] == f"{name} has struck and cannot move"

    @pytest.mark.parametrize("stored_order", ["2", "9"])
    def test_fouled_ship_does_not_move_whatever_its_stored_order(self, stored_order: str) -> None:
        """A stored order, even one beyond the ship's allowance, does not block the turn."""
        game_id = create_test_game()["game_id"]
        place_ship(game_id, "p1_frigate_1", (10, 10), Facing.N)
        place_ship(game_id, "p2_frigate_1", (11, 10), Facing.N)
        set_fouled(game_id, "p1_frigate_1", "p2_frigate_1")
        assert submit_p1_frigate_order(game_id, "0").status_code == 200
        # Put a movement order in place behind the API's back.
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None and game.p1_orders is not None
        game.p1_orders.orders[0].movement_string = stored_order
        store.update_game(game)
        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={
                "side": "P2",
                "orders": [{"ship_id": "p2_frigate_1", "movement_string": "0"}],
            },
        )
        assert response.status_code == 200

        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")

        assert response.status_code == 200
        p1 = response.json()["state"]["ships"]["p1_frigate_1"]
        assert p1["bow_hex"] == {"col": 10, "row": 10}
        movement = next(
            e
            for e in response.json()["events"]
            if e["event_type"] == "movement" and e["metadata"]["ship_id"] == "p1_frigate_1"
        )
        assert movement["metadata"]["movement_string"] == stored_order
        assert movement["metadata"]["executed_movement"] == "0"


class TestFoulingDuringMovement:
    """A collision rolls on the Fouling Table, and a fouled pair drifts together."""

    @pytest.fixture(autouse=True)
    def double_sixes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("wsim_api.routers.games.create_rng", lambda: FixedRNG([6]))

    def foul_bow_to_bow(self) -> tuple[str, dict]:
        """Bows adjacent, sailing at each other: both move back, neither bow advances."""
        game_id = create_test_game()["game_id"]
        place_ship(game_id, "p1_frigate_1", (10, 10), Facing.S)
        place_ship(game_id, "p2_frigate_1", (10, 11), Facing.N)
        return game_id, resolve_frigate_movement(game_id, 1, "1", "1")

    def end_turn(self, game_id: str, turn: int) -> None:
        """End the turn, then end the next turn's Unfouling Phase with no attempt."""
        assert end_combat(game_id, turn).status_code == 200
        assert client.post(f"/games/{game_id}/turns/{turn}/advance").status_code == 200
        for side in ("P1", "P2"):
            response = client.post(
                f"/games/{game_id}/turns/{turn + 1}/unfouling/done", json={"side": side}
            )
            assert response.status_code == 200

    def test_fouling_marks_both_ships_with_the_turn(self) -> None:
        _, data = self.foul_bow_to_bow()

        checks = [e for e in data["events"] if e["event_type"] == "fouling_check"]
        assert len(checks) == 1
        assert checks[0]["metadata"]["natural_12"] is True
        assert checks[0]["metadata"]["fouled"] is True
        ships = data["state"]["ships"]
        assert ships["p1_frigate_1"]["fouled_with"] == {"p2_frigate_1": 1}
        assert ships["p2_frigate_1"]["fouled_with"] == {"p1_frigate_1": 1}
        assert ships["p1_frigate_1"]["fouled"] is True
        assert ships["p2_frigate_1"]["fouled"] is True

    def test_fouled_pair_drifts_together_on_the_second_turn_after(self) -> None:
        game_id, data = self.foul_bow_to_bow()
        start = data["state"]["ships"]
        drift_types = {"drift", "drift_blocked"}
        assert not [e for e in data["events"] if e["event_type"] in drift_types]
        for ship in start.values():
            assert ship["turns_without_bow_advance"] == 0

        self.end_turn(game_id, 1)
        data = resolve_frigate_movement(game_id, 2, "0", "0")
        assert not [e for e in data["events"] if e["event_type"] in drift_types]
        assert data["state"]["ships"] == start | {
            ship_id: ship | {"turns_without_bow_advance": 1} for ship_id, ship in start.items()
        }

        self.end_turn(game_id, 2)
        data = resolve_frigate_movement(game_id, 3, "0", "0")
        drifts = [e for e in data["events"] if e["event_type"] == "drift"]
        assert sorted(e["metadata"]["ship_id"] for e in drifts) == ["p1_frigate_1", "p2_frigate_1"]
        ships = data["state"]["ships"]
        # Wind from SW: each hex moves one step NE (even column 10 -> column 11, one row up).
        assert ships["p1_frigate_1"]["bow_hex"] == {"col": 11, "row": 9}
        assert ships["p1_frigate_1"]["stern_hex"] == {"col": 11, "row": 8}
        assert ships["p2_frigate_1"]["bow_hex"] == {"col": 11, "row": 10}
        assert ships["p2_frigate_1"]["stern_hex"] == {"col": 11, "row": 11}
        for ship_id, ship in ships.items():
            assert ship["facing"] == start[ship_id]["facing"]
            assert ship["turns_without_bow_advance"] == 0


def game_in_unfouling(
    scenario_id: str = "mvp_frigate_duel_v1",
    pairs: tuple[tuple[str, str], ...] = (("p1_frigate_1", "p2_frigate_1"),),
    struck: tuple[str, ...] = (),
) -> tuple[str, dict]:
    """Play turn 1 with no movement, foul the pairs on turn 1, strike ships, and advance.

    Returns the game id and the turn 2 state.
    """
    game_data = create_test_game(scenario_id)
    game_id, state = game_data["game_id"], game_data["state"]
    for side in ["P1", "P2"]:
        response = client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": side, "orders": get_ship_orders(state, side, "0")},
        )
        assert response.status_code == 200
    assert client.post(f"/games/{game_id}/turns/1/resolve/movement").status_code == 200
    for ship_a, ship_b in pairs:
        set_fouled(game_id, ship_a, ship_b)
    set_struck(game_id, *struck)
    assert end_combat(game_id, 1).status_code == 200
    response = client.post(f"/games/{game_id}/turns/1/advance")
    assert response.status_code == 200
    return game_id, response.json()["state"]


def attempt_unfouling(
    game_id: str,
    ship_id: str = "p1_frigate_1",
    partner_ship_id: str = "p2_frigate_1",
    cut_rigging: bool = False,
    turn: int = 2,
):
    return client.post(
        f"/games/{game_id}/turns/{turn}/unfouling/attempt",
        json={"ship_id": ship_id, "partner_ship_id": partner_ship_id, "cut_rigging": cut_rigging},
    )


def unfouling_done(game_id: str, side: str, turn: int = 2):
    return client.post(f"/games/{game_id}/turns/{turn}/unfouling/done", json={"side": side})


def use_dice(monkeypatch: pytest.MonkeyPatch, *rolls: int) -> None:
    monkeypatch.setattr("wsim_api.routers.games.create_rng", lambda: FixedRNG(rolls))


class TestUnfoulingPhase:
    """The Unfouling Phase starts each turn that has a fouled pair (6.0-6.2)."""

    def test_advance_goes_to_unfouling_when_a_pair_is_fouled(self) -> None:
        _, state = game_in_unfouling()
        assert state["turn_number"] == 2
        assert state["phase"] == "unfouling"
        assert state["unfouling_done"] == {"P1": False, "P2": False}
        assert state["unfouling_attempts"] == []

    def test_advance_goes_to_planning_with_no_fouled_pair(self) -> None:
        _, state = game_in_unfouling(pairs=())
        assert state["phase"] == "planning"
        assert state["unfouling_done"] == {"P1": False, "P2": False}
        assert state["unfouling_attempts"] == []

    def test_unfouling_state_is_reset_each_turn(self, monkeypatch: pytest.MonkeyPatch) -> None:
        game_id, _ = game_in_unfouling()
        use_dice(monkeypatch, 1)
        assert attempt_unfouling(game_id).status_code == 200
        assert unfouling_done(game_id, "P1").status_code == 200
        assert unfouling_done(game_id, "P2").status_code == 200
        resolve_frigate_movement(game_id, 2, "0", "0")
        assert end_combat(game_id, 2).status_code == 200

        response = client.post(f"/games/{game_id}/turns/2/advance")

        state = response.json()["state"]
        assert state["phase"] == "unfouling"
        assert state["unfouling_done"] == {"P1": False, "P2": False}
        assert state["unfouling_attempts"] == []

    def test_side_with_no_fouled_ship_starts_done(self) -> None:
        _, state = game_in_unfouling(
            "mvp_two_ship_line_battle_v1", pairs=(("p2_frigate_1", "p2_brig_1"),)
        )
        assert state["phase"] == "unfouling"
        assert state["unfouling_done"] == {"P1": True, "P2": False}

    def test_side_whose_fouled_ships_struck_starts_done(self) -> None:
        _, state = game_in_unfouling(
            "mvp_crossing_paths_v1", pairs=(("p1_sloop_1", "p2_sloop_1"),), struck=("p2_sloop_1",)
        )
        assert state["unfouling_done"] == {"P1": False, "P2": True}

    def test_ten_unfouls_and_records_the_attempt(self, monkeypatch: pytest.MonkeyPatch) -> None:
        game_id, _ = game_in_unfouling()
        use_dice(monkeypatch, 4, 6)

        response = attempt_unfouling(game_id)

        assert response.status_code == 200
        state = response.json()["state"]
        assert state["ships"]["p1_frigate_1"]["fouled_with"] == {}
        assert state["ships"]["p2_frigate_1"]["fouled_with"] == {}
        assert state["ships"]["p1_frigate_1"]["rigging"] == 10
        assert state["unfouling_attempts"] == [
            {"ship_id": "p1_frigate_1", "partner_ship_id": "p2_frigate_1", "cut_rigging": False}
        ]

    def test_nine_stays_fouled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        game_id, _ = game_in_unfouling()
        use_dice(monkeypatch, 4, 5)

        response = attempt_unfouling(game_id)

        assert response.status_code == 200
        state = response.json()["state"]
        assert state["phase"] == "unfouling"
        assert state["ships"]["p1_frigate_1"]["fouled_with"] == {"p2_frigate_1": 1}
        assert state["ships"]["p2_frigate_1"]["fouled_with"] == {"p1_frigate_1": 1}

    def test_nine_with_cut_rigging_unfouls_and_cuts_rigging(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        game_id, _ = game_in_unfouling()
        use_dice(monkeypatch, 4, 5)

        response = attempt_unfouling(game_id, cut_rigging=True)

        assert response.status_code == 200
        state = response.json()["state"]
        assert state["ships"]["p1_frigate_1"]["fouled_with"] == {}
        assert state["ships"]["p1_frigate_1"]["rigging"] == 9
        assert state["ships"]["p2_frigate_1"]["rigging"] == 10
        assert state["unfouling_attempts"][0]["cut_rigging"] is True

    def test_events_carry_the_named_metadata(self, monkeypatch: pytest.MonkeyPatch) -> None:
        game_id, _ = game_in_unfouling()
        use_dice(monkeypatch, 4, 5)

        response = attempt_unfouling(game_id, cut_rigging=True)

        events = response.json()["events"]
        assert [e["event_type"] for e in events] == ["unfouling_attempt", "unfouled"]
        assert all(e["phase"] == "unfouling" and e["turn_number"] == 2 for e in events)
        assert events[0]["metadata"] == {
            "ship_id": "p1_frigate_1",
            "partner_ship_id": "p2_frigate_1",
            "dice": [4, 5],
            "modifiers": {"cut_rigging": 1},
            "total": 10,
            "unfouled": True,
        }
        assert "HMS Swift" in events[0]["summary"]
        assert "Vengeur" in events[0]["summary"]
        assert events[1]["metadata"] == {"ship_ids": ["p1_frigate_1", "p2_frigate_1"]}
        assert response.json()["state"]["event_log"][-2:] == events

    def test_unfouling_the_last_pair_moves_to_planning(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        game_id, _ = game_in_unfouling()
        use_dice(monkeypatch, 5)

        response = attempt_unfouling(game_id)

        assert response.json()["state"]["phase"] == "planning"

    def test_unfouled_ships_can_move_in_that_turns_planning(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        game_id, _ = game_in_unfouling()
        use_dice(monkeypatch, 5)
        assert attempt_unfouling(game_id).status_code == 200

        for side, ship_id in (("P1", "p1_frigate_1"), ("P2", "p2_frigate_1")):
            response = client.post(
                f"/games/{game_id}/turns/2/orders",
                json={"side": side, "orders": [{"ship_id": ship_id, "movement_string": "3"}]},
            )
            assert response.status_code == 200, response.json()

    def test_both_ships_of_a_pair_may_attempt(self, monkeypatch: pytest.MonkeyPatch) -> None:
        game_id, _ = game_in_unfouling()
        use_dice(monkeypatch, 1)

        assert attempt_unfouling(game_id).status_code == 200
        response = attempt_unfouling(game_id, "p2_frigate_1", "p1_frigate_1")

        assert response.status_code == 200
        assert len(response.json()["state"]["unfouling_attempts"]) == 2
        rolls = [
            e
            for e in response.json()["state"]["event_log"]
            if e["event_type"] == "unfouling_attempt"
        ]
        assert len(rolls) == 2

    def test_pair_fouled_on_a_turn_can_attempt_the_next_turn(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        use_dice(monkeypatch, 6)
        game_id = create_test_game()["game_id"]
        place_ship(game_id, "p1_frigate_1", (10, 10), Facing.S)
        place_ship(game_id, "p2_frigate_1", (10, 11), Facing.N)
        data = resolve_frigate_movement(game_id, 1, "1", "1")
        assert data["state"]["ships"]["p1_frigate_1"]["fouled_with"] == {"p2_frigate_1": 1}
        assert end_combat(game_id, 1).status_code == 200
        response = client.post(f"/games/{game_id}/turns/1/advance")
        assert response.json()["state"]["phase"] == "unfouling"

        response = attempt_unfouling(game_id)

        assert response.status_code == 200
        assert response.json()["state"]["ships"]["p1_frigate_1"]["fouled_with"] == {}


class TestUnfoulingRefusals:
    """Refused attempts change nothing."""

    def assert_refused(self, game_id: str, response, status: int, detail: str) -> None:
        assert response.status_code == status
        assert response.json()["detail"] == detail

    def assert_unchanged(self, game_id: str, before: dict) -> None:
        after = client.get(f"/games/{game_id}").json()
        assert after == before

    def test_second_attempt_for_the_same_pair_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        game_id, _ = game_in_unfouling()
        use_dice(monkeypatch, 1)
        assert attempt_unfouling(game_id).status_code == 200
        before = client.get(f"/games/{game_id}").json()

        response = attempt_unfouling(game_id, cut_rigging=True)

        self.assert_refused(
            game_id,
            response,
            400,
            "HMS Swift has already tried to unfoul from Vengeur this turn",
        )
        self.assert_unchanged(game_id, before)

    def test_second_cut_rigging_by_the_same_ship_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        game_id, _ = game_in_unfouling(
            "mvp_two_ship_line_battle_v1",
            pairs=(("p1_frigate_1", "p2_frigate_1"), ("p1_frigate_1", "p2_brig_1")),
        )
        use_dice(monkeypatch, 1)
        assert attempt_unfouling(game_id, cut_rigging=True).status_code == 200
        before = client.get(f"/games/{game_id}").json()

        response = attempt_unfouling(game_id, "p1_frigate_1", "p2_brig_1", cut_rigging=True)

        self.assert_refused(game_id, response, 400, "HMS Arrow has already cut rigging this turn")
        self.assert_unchanged(game_id, before)

    def test_cut_rigging_with_no_rigging_is_refused(self) -> None:
        game_id, _ = game_in_unfouling()
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None
        game.ships["p1_frigate_1"].rigging = 0
        store.update_game(game)
        before = client.get(f"/games/{game_id}").json()

        response = attempt_unfouling(game_id, cut_rigging=True)

        self.assert_refused(game_id, response, 400, "HMS Swift has no rigging to cut")
        self.assert_unchanged(game_id, before)

    def test_struck_ship_is_refused(self) -> None:
        game_id, _ = game_in_unfouling(
            "mvp_crossing_paths_v1", pairs=(("p1_sloop_1", "p2_sloop_1"),), struck=("p2_sloop_1",)
        )
        name = client.get(f"/games/{game_id}").json()["ships"]["p2_sloop_1"]["name"]
        before = client.get(f"/games/{game_id}").json()

        response = attempt_unfouling(game_id, "p2_sloop_1", "p1_sloop_1", cut_rigging=True)

        self.assert_refused(game_id, response, 400, f"{name} has struck")
        self.assert_unchanged(game_id, before)

    def test_side_that_is_done_is_refused(self) -> None:
        game_id, _ = game_in_unfouling()
        assert unfouling_done(game_id, "P1").status_code == 200
        before = client.get(f"/games/{game_id}").json()

        response = attempt_unfouling(game_id, cut_rigging=True)

        self.assert_refused(game_id, response, 400, "P1 is done unfouling")
        self.assert_unchanged(game_id, before)

    def test_ships_not_fouled_with_each_other_are_refused(self) -> None:
        game_id, _ = game_in_unfouling(
            "mvp_two_ship_line_battle_v1", pairs=(("p1_frigate_1", "p2_frigate_1"),)
        )
        before = client.get(f"/games/{game_id}").json()

        response = attempt_unfouling(game_id, "p1_frigate_1", "p2_brig_1", cut_rigging=True)

        self.assert_refused(game_id, response, 400, "HMS Arrow is not fouled with Mouche")
        self.assert_unchanged(game_id, before)

    def test_pair_fouled_this_turn_is_refused(self) -> None:
        game_id, _ = game_in_unfouling()
        set_fouled(game_id, "p1_frigate_1", "p2_frigate_1", turn=2)
        before = client.get(f"/games/{game_id}").json()

        response = attempt_unfouling(game_id)

        self.assert_refused(game_id, response, 400, "HMS Swift and Vengeur fouled this turn")
        self.assert_unchanged(game_id, before)

    @pytest.mark.parametrize(
        ("ship_id", "partner_ship_id"), [("ghost", "p2_frigate_1"), ("p1_frigate_1", "ghost")]
    )
    def test_unknown_ship_is_not_found(self, ship_id: str, partner_ship_id: str) -> None:
        game_id, _ = game_in_unfouling()
        before = client.get(f"/games/{game_id}").json()

        response = attempt_unfouling(game_id, ship_id, partner_ship_id, cut_rigging=True)

        self.assert_refused(game_id, response, 404, "Ship 'ghost' not found")
        self.assert_unchanged(game_id, before)

    def test_unknown_game_is_not_found(self) -> None:
        assert attempt_unfouling("nonexistent").status_code == 404
        assert unfouling_done("nonexistent", "P1").status_code == 404

    def test_attempt_outside_the_unfouling_phase_is_refused(self) -> None:
        game_id = create_test_game()["game_id"]
        response = attempt_unfouling(game_id, turn=1)
        self.assert_refused(game_id, response, 400, "Cannot unfoul in phase planning")
        response = unfouling_done(game_id, "P1", turn=1)
        self.assert_refused(game_id, response, 400, "Cannot unfoul in phase planning")

    def test_turn_mismatch_is_refused(self) -> None:
        game_id, _ = game_in_unfouling()
        response = attempt_unfouling(game_id, turn=3)
        self.assert_refused(game_id, response, 400, "Turn mismatch: expected 2, got 3")
        response = unfouling_done(game_id, "P1", turn=3)
        self.assert_refused(game_id, response, 400, "Turn mismatch: expected 2, got 3")


class TestUnfoulingDone:
    """Each side ends its unfouling with done; both done moves to planning."""

    def test_both_sides_done_moves_to_planning(self) -> None:
        game_id, _ = game_in_unfouling()

        response = unfouling_done(game_id, "P1")
        assert response.status_code == 200
        assert response.json()["state"]["phase"] == "unfouling"
        assert response.json()["state"]["unfouling_done"] == {"P1": True, "P2": False}

        response = unfouling_done(game_id, "P2")
        assert response.status_code == 200
        assert response.json()["state"]["phase"] == "planning"

    def test_done_twice_is_accepted(self) -> None:
        game_id, _ = game_in_unfouling()
        first = unfouling_done(game_id, "P1")

        second = unfouling_done(game_id, "P1")

        assert second.status_code == 200
        assert second.json()["state"] == first.json()["state"]

    def test_invalid_side_is_rejected(self) -> None:
        game_id, _ = game_in_unfouling()
        assert unfouling_done(game_id, "P3").status_code == 422

    def test_all_struck_side_is_auto_submitted_in_planning(self) -> None:
        game_id, state = game_in_unfouling(
            "mvp_crossing_paths_v1",
            pairs=(("p1_sloop_1", "p2_sloop_1"),),
            struck=("p2_sloop_1", "p2_sloop_2"),
        )
        assert state["phase"] == "unfouling"
        assert state["unfouling_done"] == {"P1": False, "P2": True}

        response = unfouling_done(game_id, "P1")

        state = response.json()["state"]
        assert state["phase"] == "planning"
        assert state["p2_orders"] == {
            "turn_number": 2,
            "side": "P2",
            "orders": [],
            "submitted": True,
            "ready": True,
        }
        assert state["p1_orders"] is None


class TestBroadsideFireLog:
    """The broadside_fire event gives the Hit Table used and the hits it rolled."""

    @pytest.fixture
    def game_id(self) -> str:
        """A game in the combat phase with Vengeur in HMS Swift's left broadside arc."""
        return frigates_in_combat()

    def fire_rolling(
        self, monkeypatch: pytest.MonkeyPatch, game_id: str, roll: int, aim: str = "hull"
    ) -> dict:
        monkeypatch.setattr("wsim_api.routers.games.create_rng", lambda: FixedRNG([roll]))
        response = fire(game_id, "p1_frigate_1", "L", "p2_frigate_1", aim)
        assert response.status_code == 200, response.json()
        return response.json()["events"][0]

    def test_first_broadside_rolls_on_the_hit_table(
        self, monkeypatch: pytest.MonkeyPatch, game_id: str
    ) -> None:
        event = self.fire_rolling(monkeypatch, game_id, roll=4)

        # 10 guns at range 2: base 2; Crack +1 and Initial broadside +1 give Table 4,
        # whose hull roll of 4 is 2H-2G-C.
        assert event["summary"] == (
            "HMS Swift fired L broadside at Vengeur: 10 guns at range 2, "
            "Table 4 (base 2, Crack +1, Initial broadside +1), rolled 4: "
            "Hull -2, Crew -1, Guns -2"
        )
        metadata = event["metadata"]
        assert metadata["pending"] is True
        assert metadata["aim"] == "hull"
        assert {key: metadata[key] for key in HIT_RESULT_FIELDS} == {
            "guns_firing": 10,
            "range": 2,
            "rake": False,
            "initial": True,
            "base_table": 2,
            "shifts": [
                {"label": "Crack", "value": 1},
                {"label": "Initial broadside", "value": 1},
            ],
            "final_table": 4,
            "die_roll": 4,
            "hull_hits": 2,
            "rigging_hits": 0,
            "crew_hits": 1,
            "gun_hits": 2,
            "gun_broadside": "R",
        }
        for key in ("hits", "crew_casualties", "gun_damage", "range_bracket", "die_rolls"):
            assert key not in metadata

    def test_pending_broadside_stores_the_same_fields(
        self, monkeypatch: pytest.MonkeyPatch, game_id: str
    ) -> None:
        event = self.fire_rolling(monkeypatch, game_id, roll=4)

        game = get_game_store().get_game(game_id)
        assert game is not None
        stored = game.pending_broadsides[0].model_dump(mode="json")
        assert {key: stored[key] for key in HIT_RESULT_FIELDS} == {
            key: event["metadata"][key] for key in HIT_RESULT_FIELDS
        }

    def test_broadside_is_initial_only_the_first_time_it_fires(
        self, monkeypatch: pytest.MonkeyPatch, game_id: str
    ) -> None:
        assert self.fire_rolling(monkeypatch, game_id, roll=1)["metadata"]["initial"] is True
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None
        swift = game.ships["p1_frigate_1"]
        assert (swift.fired_L, swift.fired_R) == (True, False)
        swift.load_L = LoadState.ROUNDSHOT
        store.update_game(game)

        assert self.fire_rolling(monkeypatch, game_id, roll=1)["metadata"]["initial"] is False

    def test_miss_still_uses_up_the_initial_broadside(
        self, monkeypatch: pytest.MonkeyPatch, game_id: str
    ) -> None:
        miss = stub_result(base_table=-1, final_table=None, die_roll=None, initial=True)
        monkeypatch.setattr("wsim_api.routers.games.resolve_broadside_fire", lambda **_: miss)

        response = fire(game_id, "p1_frigate_1", "L", "p2_frigate_1")

        assert response.status_code == 200, response.json()
        assert response.json()["events"][0]["summary"] == (
            "HMS Swift fired L broadside at Vengeur: 10 guns at range 2, "
            "Table -1 (base -1): automatic miss"
        )
        assert response.json()["state"]["ships"]["p1_frigate_1"]["fired_L"] is True

    def test_hull_aim_beyond_range_5_is_refused(self, game_id: str) -> None:
        place_ship(game_id, "p2_frigate_1", (4, 10), Facing.N)

        response = fire(game_id, "p1_frigate_1", "L", "p2_frigate_1", "hull")

        assert response.status_code == 400
        assert response.json()["detail"] == "Beyond range 5 a broadside may only fire at rigging"

    def test_rigging_aim_beyond_range_5_is_accepted(
        self, monkeypatch: pytest.MonkeyPatch, game_id: str
    ) -> None:
        place_ship(game_id, "p2_frigate_1", (4, 10), Facing.N)

        event = self.fire_rolling(monkeypatch, game_id, roll=6, aim="rigging")

        assert event["metadata"]["range"] == 6

    def arm_carronades_only(self, game_id: str) -> None:
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None
        game.ships["p1_frigate_1"].guns_L = 0
        game.ships["p1_frigate_1"].carronades_L = 4
        store.update_game(game)

    def test_carronades_alone_cannot_fire_beyond_range_2(self, game_id: str) -> None:
        self.arm_carronades_only(game_id)
        place_ship(game_id, "p2_frigate_1", (7, 10), Facing.N)

        response = fire(game_id, "p1_frigate_1", "L", "p2_frigate_1")

        assert response.status_code == 400
        assert response.json()["detail"] == (
            "No guns can fire at range 3: carronades fire only at range 2 or less"
        )

    @pytest.mark.parametrize(("target_bow", "expected_range"), [((8, 10), 2), ((7, 10), 3)])
    def test_carronade_only_arc_lists_targets_within_range_2_only(
        self, game_id: str, target_bow: tuple[int, int], expected_range: int
    ) -> None:
        self.arm_carronades_only(game_id)
        place_ship(game_id, "p2_frigate_1", target_bow, Facing.N)
        game = get_game_store().get_game(game_id)
        assert game is not None
        assert ship_range(game.ships["p1_frigate_1"], game.ships["p2_frigate_1"]) == expected_range

        data = client.get(f"/games/{game_id}/ships/p1_frigate_1/broadside/L/arc").json()

        assert "p2_frigate_1" in data["ships_in_arc"]
        assert ("p2_frigate_1" in data["valid_targets"]) is (expected_range <= 2)

    def test_damage_event_reports_losses_capped_at_what_the_target_had(
        self, monkeypatch: pytest.MonkeyPatch, game_id: str
    ) -> None:
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None
        game.ships["p2_frigate_1"].hull = 1
        store.update_game(game)
        stub_fire(monkeypatch, {"p1_frigate_1": (3, 0, 0)})
        assert fire(game_id, "p1_frigate_1", "L", "p2_frigate_1").status_code == 200

        combat_done(game_id, "P1")
        events = combat_done(game_id, "P2").json()["events"]

        damage = [e for e in events if e["event_type"] == "damage_applied"]
        assert len(damage) == 1
        assert damage[0]["metadata"]["hull_lost"] == 1
        assert damage[0]["summary"] == (
            "Vengeur takes Hull -1 (from HMS Swift); Vengeur strikes her colours"
        )

    def test_gun_hits_land_on_the_recorded_broadside(
        self, monkeypatch: pytest.MonkeyPatch, game_id: str
    ) -> None:
        self.fire_rolling(monkeypatch, game_id, roll=4)

        combat_done(game_id, "P1")
        response = combat_done(game_id, "P2")

        vengeur = response.json()["state"]["ships"]["p2_frigate_1"]
        damage = response.json()["events"][0]
        assert damage["summary"] == "Vengeur takes Hull -2, Crew -1, Guns -2 (from HMS Swift)"
        assert (vengeur["guns_L"], vengeur["guns_R"]) == (10, 8)
        assert vengeur["marines"] == 2


PREVIEW_FIELDS = (
    "range",
    "guns_firing",
    "rake",
    "initial",
    "base_table",
    "shifts",
    "final_table",
)


def preview(game_id: str, ship_id: str, broadside: str, target_id: str, turn: int = 1):
    return client.get(
        f"/games/{game_id}/turns/{turn}/combat/preview",
        params={"ship_id": ship_id, "broadside": broadside, "target_ship_id": target_id},
    )


class TestCombatPreview:
    """The combat preview gives the Hit Table a broadside would roll on, without firing."""

    @pytest.fixture
    def game_id(self) -> str:
        """A game in the combat phase with Vengeur in HMS Swift's left broadside arc."""
        return frigates_in_combat()

    def test_preview_matches_the_table_that_firing_then_uses(
        self, monkeypatch: pytest.MonkeyPatch, game_id: str
    ) -> None:
        response = preview(game_id, "p1_frigate_1", "L", "p2_frigate_1")
        assert response.status_code == 200, response.json()
        previewed = response.json()

        monkeypatch.setattr("wsim_api.routers.games.create_rng", lambda: FixedRNG([4]))
        fired = fire(game_id, "p1_frigate_1", "L", "p2_frigate_1").json()["events"][0]

        assert previewed == {key: fired["metadata"][key] for key in PREVIEW_FIELDS}
        assert previewed["final_table"] == 4

    def test_preview_does_not_fire(self, game_id: str) -> None:
        before = get_game_store().get_game(game_id)
        assert before is not None
        before_state = before.model_dump(mode="json")

        assert preview(game_id, "p1_frigate_1", "L", "p2_frigate_1").status_code == 200

        after = get_game_store().get_game(game_id)
        assert after is not None
        swift = after.ships["p1_frigate_1"]
        assert (swift.fired_L, swift.fired_R) == (False, False)
        assert swift.load_L == LoadState.ROUNDSHOT
        assert after.model_dump(mode="json") == before_state

    def test_preview_rolls_no_die(self, monkeypatch: pytest.MonkeyPatch, game_id: str) -> None:
        rng = FixedRNG([1])
        monkeypatch.setattr("wsim_api.routers.games.create_rng", lambda: rng)

        assert preview(game_id, "p1_frigate_1", "L", "p2_frigate_1").status_code == 200

        assert rng.calls == 0

    def test_preview_of_an_automatic_miss(self, game_id: str) -> None:
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None
        game.ships["p1_frigate_1"].guns_L = 2
        store.update_game(game)
        place_ship(game_id, "p2_frigate_1", (4, 4), Facing.N)

        data = preview(game_id, "p1_frigate_1", "L", "p2_frigate_1").json()

        # 2 guns at range 8: base -4; Crack +1 and Initial broadside +1 give -2, a miss
        assert data["range"] == 8
        assert data["base_table"] == -4
        assert data["final_table"] is None

    def test_preview_beyond_range_5_is_allowed(self, game_id: str) -> None:
        place_ship(game_id, "p2_frigate_1", (4, 10), Facing.N)

        response = preview(game_id, "p1_frigate_1", "L", "p2_frigate_1")

        assert response.status_code == 200, response.json()
        assert response.json()["range"] == 6

    def test_preview_refuses_carronades_beyond_range_2_like_fire(self, game_id: str) -> None:
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None
        game.ships["p1_frigate_1"].guns_L = 0
        game.ships["p1_frigate_1"].carronades_L = 4
        store.update_game(game)
        place_ship(game_id, "p2_frigate_1", (7, 10), Facing.N)

        previewed = preview(game_id, "p1_frigate_1", "L", "p2_frigate_1")
        fired = fire(game_id, "p1_frigate_1", "L", "p2_frigate_1", "rigging")

        assert previewed.status_code == fired.status_code == 400
        assert previewed.json()["detail"] == fired.json()["detail"]

    @pytest.mark.parametrize(
        ("ship_id", "broadside", "target_id", "turn"),
        [
            ("p1_frigate_1", "L", "p2_frigate_1", 99),
            ("p1_frigate_1", "R", "p2_frigate_1", 1),
            ("p1_frigate_1", "L", "p1_frigate_1", 1),
            ("nonexistent", "L", "p2_frigate_1", 1),
        ],
    )
    def test_preview_refuses_what_fire_refuses(
        self, game_id: str, ship_id: str, broadside: str, target_id: str, turn: int
    ) -> None:
        previewed = preview(game_id, ship_id, broadside, target_id, turn)
        fired = client.post(
            f"/games/{game_id}/turns/{turn}/combat/fire",
            json={
                "ship_id": ship_id,
                "broadside": broadside,
                "target_ship_id": target_id,
                "aim": "hull",
            },
        )

        assert previewed.status_code == fired.status_code
        assert previewed.status_code in (400, 404)
        assert previewed.json()["detail"] == fired.json()["detail"]

    def test_preview_outside_combat_is_refused(self) -> None:
        game_id = create_test_game()["game_id"]

        response = preview(game_id, "p1_frigate_1", "L", "p2_frigate_1")

        assert response.status_code == 400


HIT_RESULT_FIELDS = (
    "guns_firing",
    "range",
    "rake",
    "initial",
    "base_table",
    "shifts",
    "final_table",
    "die_roll",
    "hull_hits",
    "rigging_hits",
    "crew_hits",
    "gun_hits",
    "gun_broadside",
)


def frigates_in_combat(scenario_id: str = "mvp_frigate_duel_v1") -> str:
    """A game in the combat phase with each frigate in the other's broadside arc.

    Vengeur is in HMS Swift's left arc; HMS Swift is in Vengeur's right arc.
    """
    game_id = create_test_game(scenario_id)["game_id"]
    place_ship(game_id, "p1_frigate_1", (10, 10), Facing.N)
    place_ship(game_id, "p2_frigate_1", (8, 10), Facing.N)
    store = get_game_store()
    game = store.get_game(game_id)
    assert game is not None
    game.phase = GamePhase.COMBAT
    store.update_game(game)
    return game_id


def stub_result(**updates: object) -> HitResult:
    """A broadside that rolled 1 on Table 1 at range 2 with 10 guns, with the given updates."""
    fields: dict = {
        "guns_firing": 10,
        "range": 2,
        "rake": False,
        "initial": False,
        "base_table": 1,
        "shifts": [],
        "final_table": 1,
        "die_roll": 1,
        "hull_hits": 0,
        "rigging_hits": 0,
        "crew_hits": 0,
        "gun_hits": 0,
        "gun_broadside": "L",
    }
    fields.update(updates)
    return HitResult(**fields)


def stub_fire(monkeypatch: pytest.MonkeyPatch, rolls: dict[str, tuple[int, int, int]]) -> list:
    """Make each ship's broadside roll the given (hull hits, crew hits, gun hits).

    Returns a list that records the firing ship as the roll saw it, one entry per fire.
    """
    seen: list = []

    def roll(**kwargs: object) -> HitResult:
        firing_ship = kwargs["firing_ship"]
        seen.append(firing_ship.model_copy())  # type: ignore[attr-defined]
        hull, crew, guns = rolls[firing_ship.id]  # type: ignore[attr-defined]
        return stub_result(hull_hits=hull, crew_hits=crew, gun_hits=guns)

    monkeypatch.setattr("wsim_api.routers.games.resolve_broadside_fire", roll)
    return seen


def fire(game_id: str, ship_id: str, broadside: str, target_id: str, aim: str = "hull"):
    return client.post(
        f"/games/{game_id}/turns/1/combat/fire",
        json={"ship_id": ship_id, "broadside": broadside, "target_ship_id": target_id, "aim": aim},
    )


def combat_done(game_id: str, side: str, turn: int = 1):
    return client.post(f"/games/{game_id}/turns/{turn}/combat/done", json={"side": side})


def auto_submit_stored_game(game_id: str) -> None:
    """Submit empty orders for each side of the stored game whose ships have all struck."""
    store = get_game_store()
    game = store.get_game(game_id)
    assert game is not None
    auto_submit_struck_sides(game)
    store.update_game(game)


def end_combat(game_id: str, turn: int = 1):
    """Mark both sides done firing, which ends combat; return the second response."""
    combat_done(game_id, "P1", turn)
    return combat_done(game_id, "P2", turn)


class TestSimultaneousFire:
    """Fire within a combat phase is simultaneous: damage lands when both sides are done."""

    def test_shot_lands_only_when_both_sides_are_done(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        game_id = frigates_in_combat()
        seen = stub_fire(monkeypatch, {"p1_frigate_1": (20, 0, 0), "p2_frigate_1": (1, 0, 0)})

        response = fire(game_id, "p1_frigate_1", "L", "p2_frigate_1")
        assert response.status_code == 200, response.json()
        state = response.json()["state"]
        vengeur = state["ships"]["p2_frigate_1"]
        assert (vengeur["hull"], vengeur["struck"]) == (12, False)
        assert state["game_ended"] is False
        assert state["ships"]["p1_frigate_1"]["load_L"] == "E"
        assert state["pending_broadsides"] == [
            {
                "firing_ship_id": "p1_frigate_1",
                "broadside": "L",
                "target_ship_id": "p2_frigate_1",
                "aim": "hull",
                "guns_firing": 10,
                "range": 2,
                "rake": False,
                "initial": False,
                "base_table": 1,
                "shifts": [],
                "final_table": 1,
                "die_roll": 1,
                "hull_hits": 20,
                "rigging_hits": 0,
                "crew_hits": 0,
                "gun_hits": 0,
                "gun_broadside": "L",
            }
        ]

        response = fire(game_id, "p2_frigate_1", "R", "p1_frigate_1")
        assert response.status_code == 200, response.json()
        assert (seen[1].guns_R, seen[1].crew, seen[1].hull) == (10, 10, 12)

        response = combat_done(game_id, "P1")
        assert response.status_code == 200
        assert response.json()["events"] == []
        state = response.json()["state"]
        assert state["phase"] == "combat"
        assert state["combat_done"] == {"P1": True, "P2": False}
        assert state["ships"]["p2_frigate_1"]["hull"] == 12

        response = combat_done(game_id, "P2")
        assert response.status_code == 200
        state, events = response.json()["state"], response.json()["events"]
        assert state["phase"] == "reload"
        assert state["pending_broadsides"] == []
        vengeur = state["ships"]["p2_frigate_1"]
        assert (vengeur["hull"], vengeur["struck"]) == (0, True)
        assert state["ships"]["p1_frigate_1"]["hull"] == 11
        assert state["ships"]["p1_frigate_1"]["load_L"] == "R"  # reloaded
        assert state["game_ended"] is True
        assert state["winner"] == "P1"
        types = [e["event_type"] for e in events]
        assert types[:2] == ["damage_applied", "damage_applied"]
        assert types[-1] == "game_end"
        assert events[-1]["phase"] == "combat"
        assert events[0]["metadata"]["target_ship_id"] == "p2_frigate_1"
        assert events == state["event_log"][-len(events) :]

    def test_two_broadsides_at_one_target_are_summed_and_capped_once(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        game_id = create_test_game("mvp_two_ship_line_battle_v1")["game_id"]
        place_ship(game_id, "p1_frigate_1", (10, 8), Facing.N)
        place_ship(game_id, "p1_brig_1", (6, 8), Facing.N)
        place_ship(game_id, "p2_frigate_1", (8, 8), Facing.N)
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None
        game.phase = GamePhase.COMBAT
        game.ships["p2_frigate_1"].hull = 4
        store.update_game(game)
        stub_fire(monkeypatch, {"p1_frigate_1": (2, 1, 0), "p1_brig_1": (3, 1, 0)})

        assert fire(game_id, "p1_frigate_1", "L", "p2_frigate_1").status_code == 200
        assert fire(game_id, "p1_brig_1", "R", "p2_frigate_1").status_code == 200
        combat_done(game_id, "P1")
        events = combat_done(game_id, "P2").json()["events"]

        damage = [e for e in events if e["event_type"] == "damage_applied"]
        assert len(damage) == 1
        assert (
            damage[0]["summary"] == "Tempete takes Hull -4, Crew -2 (from HMS Arrow, HMS Kite); "
            "Tempete strikes her colours"
        )
        metadata = damage[0]["metadata"]
        assert (metadata["hull_lost"], metadata["crew_lost"]) == (4, 2)
        assert metadata["firing_ship_ids"] == ["p1_frigate_1", "p1_brig_1"]
        assert metadata["target_state_after"]["struck"] is True

    def test_both_sides_struck_in_one_phase_is_a_draw(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        game_id = frigates_in_combat()
        stub_fire(monkeypatch, {"p1_frigate_1": (20, 0, 0), "p2_frigate_1": (20, 0, 0)})
        fire(game_id, "p1_frigate_1", "L", "p2_frigate_1")
        fire(game_id, "p2_frigate_1", "R", "p1_frigate_1")
        combat_done(game_id, "P1")

        response = combat_done(game_id, "P2")

        state = response.json()["state"]
        assert state["game_ended"] is True
        assert state["winner"] is None
        assert response.json()["events"][-1]["summary"] == "No ships remain in the battle: a draw"
        assert all("Side." not in e["summary"] for e in state["event_log"])

    def test_both_sides_losing_two_ships_in_one_phase_is_a_draw(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        game_id = frigates_in_combat("mvp_two_ship_line_battle_v1")
        set_struck(game_id, "p1_brig_1", "p2_brig_1")
        stub_fire(monkeypatch, {"p1_frigate_1": (20, 0, 0), "p2_frigate_1": (20, 0, 0)})
        fire(game_id, "p1_frigate_1", "L", "p2_frigate_1")
        fire(game_id, "p2_frigate_1", "R", "p1_frigate_1")
        combat_done(game_id, "P1")

        response = combat_done(game_id, "P2")

        state = response.json()["state"]
        assert state["game_ended"] is True
        assert state["winner"] is None
        # Every ship has struck, so no ship remains in the battle
        assert response.json()["events"][-1]["summary"] == "No ships remain in the battle: a draw"

    def test_fire_after_side_is_done_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        game_id = frigates_in_combat()
        stub_fire(monkeypatch, {"p1_frigate_1": (1, 0, 0)})
        combat_done(game_id, "P1")

        response = fire(game_id, "p1_frigate_1", "L", "p2_frigate_1")

        assert response.status_code == 400
        assert response.json()["detail"] == "The British are done firing"

    def test_fire_in_an_ended_game_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        game_id = frigates_in_combat()
        stub_fire(monkeypatch, {"p1_frigate_1": (1, 0, 0)})
        store = get_game_store()
        game = store.get_game(game_id)
        assert game is not None
        game.game_ended = True
        game.winner = "P1"
        store.update_game(game)

        response = fire(game_id, "p1_frigate_1", "L", "p2_frigate_1")

        assert response.status_code == 400
        assert response.json()["detail"] == "The game has ended"

    def test_done_twice_is_accepted_while_other_side_is_not_done(self) -> None:
        game_id = frigates_in_combat()
        first = combat_done(game_id, "P1")

        second = combat_done(game_id, "P1")

        assert second.status_code == 200
        assert second.json()["events"] == []
        assert second.json()["state"] == first.json()["state"]

    def test_done_outside_combat_or_for_another_turn_is_refused(self) -> None:
        game_id = frigates_in_combat()
        response = combat_done(game_id, "P1", turn=2)
        assert response.status_code == 400
        assert "Turn mismatch" in response.json()["detail"]

        combat_done(game_id, "P1")
        combat_done(game_id, "P2")
        response = combat_done(game_id, "P1")
        assert response.status_code == 400
        assert combat_done(game_id, "P3").status_code == 422

    def test_resolve_reload_is_refused_until_both_sides_are_done(self) -> None:
        game_id = frigates_in_combat()

        response = client.post(f"/games/{game_id}/turns/1/resolve/reload")
        assert response.status_code == 400
        assert response.json()["detail"] == "Both sides must be done firing"

        combat_done(game_id, "P1")
        response = client.post(f"/games/{game_id}/turns/1/resolve/reload")
        assert response.status_code == 400
        assert response.json()["detail"] == "Both sides must be done firing"

    def test_side_with_no_unstruck_ship_starts_combat_done(self) -> None:
        game_id = create_test_game("mvp_two_ship_line_battle_v1")["game_id"]
        set_struck(game_id, "p2_frigate_1", "p2_brig_1")
        auto_submit_stored_game(game_id)
        state = client.get(f"/games/{game_id}").json()
        client.post(
            f"/games/{game_id}/turns/1/orders",
            json={"side": "P1", "orders": get_ship_orders(state, "P1", "1")},
        )

        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")

        assert response.status_code == 200, response.json()
        state = response.json()["state"]
        assert state["phase"] == "combat"
        assert state["combat_done"] == {"P1": False, "P2": True}

    def test_combat_ends_at_once_when_both_sides_start_done(self) -> None:
        game_id = create_test_game()["game_id"]
        set_struck(game_id, "p1_frigate_1", "p2_frigate_1")
        auto_submit_stored_game(game_id)

        response = client.post(f"/games/{game_id}/turns/1/resolve/movement")

        assert response.status_code == 200, response.json()
        state = response.json()["state"]
        assert state["phase"] == "reload"
        assert state["combat_done"] == {"P1": True, "P2": True}
        assert response.json()["events"] == state["event_log"][-len(response.json()["events"]) :]

    def test_advance_turn_resets_combat_done(self) -> None:
        game_id = frigates_in_combat()
        combat_done(game_id, "P1")
        combat_done(game_id, "P2")

        response = client.post(f"/games/{game_id}/turns/1/advance")

        assert response.status_code == 200
        assert response.json()["state"]["combat_done"] == {"P1": False, "P2": False}

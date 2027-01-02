"""A scripted policy plays Two-Ship Line Battle to the end through wsim-play (wsim-5fi)."""

import json
import re
from pathlib import Path

from wsim_core.models.common import GamePhase
from wsim_core.models.game import Game

from .test_wsim_play import run

SCENARIO = "mvp_two_ship_line_battle_v1"
SEED = 1
MAX_TURNS = 60
# A broadside line of the state view whose preview is not refused
FIRE_LINE = re.compile(r"^  (\S+) ([LR]) -> (\S+): range (\d+),", re.MULTILINE)


class Player:
    """Runs wsim-play commands against one games directory; every command must succeed."""

    def __init__(self, capsys, games_dir: Path) -> None:
        self.capsys = capsys
        self.games_dir = games_dir
        self.commands: list[list[str]] = []

    def text(self, *args: str) -> str:
        self.commands.append(list(args))
        code, out, err = run(self.capsys, self.games_dir, *args)
        assert code == 0, f"wsim-play {' '.join(args)} refused: {err}"
        return out

    def json(self, *args: str) -> dict:
        return json.loads(self.text("--json", *args))


def best_order(player: Player, game_id: str, ship_id: str) -> str:
    """The end state with most legal targets, then most arc entries, then first listed,
    skipping orders that collide with a ship holding still unless no other order exists."""
    moves = player.json("moves", game_id, ship_id)["moves"]
    moves = [move for move in moves if move["collides_with"] is None] or moves
    best = max(
        moves,
        key=lambda move: (
            sum(entry["legal_target"] for entry in move["arcs"]),
            len(move["arcs"]),
            -moves.index(move),
        ),
    )
    return best["notation"]


def plan(player: Player, game: Game) -> None:
    """Order and ready each side that has not."""
    for side, orders in (("P1", game.p1_orders), ("P2", game.p2_orders)):
        if orders is None or not orders.submitted:
            tokens = [
                f"{ship.id}={best_order(player, game.id, ship.id)}"
                for ship in game.get_ships_by_side(side)
                if ship.in_battle
            ]
            player.text("orders", game.id, side, *tokens)
            return
        if not orders.ready:
            player.text("ready", game.id, side)
            return


def fight(player: Player, game: Game) -> None:
    """Fire one broadside the state view lists for a side, or mark a side done."""
    view = player.text("state", game.id)
    for side in ("P1", "P2"):
        if game.combat_done[side]:
            continue
        for ship_id, broadside, target_id, distance in FIRE_LINE.findall(view):
            if game.ships[ship_id].side.value == side:
                aim = "hull" if int(distance) <= 5 else "rigging"
                player.text("fire", game.id, ship_id, broadside, target_id, aim)
                return
        player.text("done", game.id, side)
        return


def unfoul(player: Player, game: Game) -> None:
    """Attempt each unfouling once per partner per turn, without cutting rigging, then finish."""
    tried = {(a.ship_id, a.partner_ship_id) for a in game.unfouling_attempts}
    for side in ("P1", "P2"):
        if game.unfouling_done[side]:
            continue
        for ship in game.get_ships_by_side(side):
            if not ship.in_battle:
                continue
            for partner_id, fouled_on in ship.fouled_with.items():
                if fouled_on < game.turn_number and (ship.id, partner_id) not in tried:
                    player.text("unfoul", game.id, ship.id, partner_id)
                    return
        player.text("unfoul-done", game.id, side)
        return


def test_two_ship_line_battle_is_played_to_the_end(capsys, tmp_path):
    player = Player(capsys, tmp_path)
    game_id = player.json("new", SCENARIO, "--seed", str(SEED))["game_id"]
    steps = {GamePhase.PLANNING: plan, GamePhase.COMBAT: fight, GamePhase.UNFOULING: unfoul}

    while True:
        game = Game.model_validate(player.json("state", game_id)["state"])
        if game.game_ended:
            break
        assert game.turn_number <= MAX_TURNS, "the game did not end within the bound"
        steps[game.phase](player, game)

    event_types = [event.event_type for event in game.event_log]
    assert event_types.count("game_end") == 1
    assert "broadside_fire" in event_types

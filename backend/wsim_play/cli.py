"""The wsim-play command line: play a wsim game one action at a time.

Every action that changes a game goes through the FastAPI routes in-process
(TestClient), so the harness runs the same code as the UI. Games persist as
JSON files in a games directory between calls.
"""

import argparse
import json
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn

from fastapi.testclient import TestClient

import wsim_api.store as store_module
from wsim_api.main import app
from wsim_api.persistent_store import PersistentGameStore
from wsim_core.engine.combat import can_fire_broadside, get_legal_targets
from wsim_core.engine.legal_moves import MoveOption, end_state_count, legal_moves
from wsim_core.engine.nations import side_label
from wsim_core.engine.wind import attitude_allowance, wind_attitude
from wsim_core.models.common import Broadside, GamePhase, LoadState, Side
from wsim_core.models.game import Game
from wsim_core.models.ship import Ship
from wsim_core.serialization.game_persistence import GamePersistence

DEFAULT_GAMES_DIR = Path(__file__).parent.parent / ".wsim-play"
SIDES = ("P1", "P2")

EXIT_USAGE = 1
EXIT_REFUSED = 2
EXIT_ERROR = 3

MOVES_NOTE = "Collisions with moving ships are not predicted."


class CliError(Exception):
    """An error that ends the command with an exit code."""

    def __init__(self, exit_code: int, detail: str, status: int | None = None) -> None:
        super().__init__(detail)
        self.exit_code = exit_code
        self.detail = detail
        self.status = status


class _Parser(argparse.ArgumentParser):
    """An argument parser whose errors are usage errors (exit 1), not exit 2."""

    def error(self, message: str) -> NoReturn:
        raise CliError(EXIT_USAGE, f"{message} (see {self.prog} -h)")


@dataclass
class Output:
    """What a command prints: JSON fields and the text lines."""

    command: str
    game_id: str | None = None
    state: dict[str, Any] | None = None
    events: list[dict[str, Any]] = field(default_factory=list)
    auto_steps: list[dict[str, Any]] = field(default_factory=list)
    items: list[dict[str, Any]] | None = None
    lines: list[str] = field(default_factory=list)
    move_counts: dict[str, int] = field(default_factory=dict)
    payload: dict[str, Any] | None = None  # replaces the JSON below when set

    def to_json(self) -> dict[str, Any]:
        if self.payload is not None:
            return self.payload
        data: dict[str, Any] = {
            "command": self.command,
            "game_id": self.game_id,
            "state": self.state,
            "events": self.events,
            "auto_steps": self.auto_steps,
            "view": None,
        }
        if self.items is not None:
            data["items"] = self.items
        return data


class Api:
    """The API routes, called in-process, with the store of the games directory."""

    def __init__(self, client: TestClient, store: PersistentGameStore, games_dir: Path) -> None:
        self.client = client
        self.store = store
        self.games_dir = games_dir

    def call(self, method: str, path: str, **kwargs: Any) -> Any:
        """Call a route; a 4xx is a refusal (exit 2), a 5xx an error (exit 3)."""
        response = self.client.request(method, path, **kwargs)
        if response.status_code >= 400:
            exit_code = EXIT_REFUSED if response.status_code < 500 else EXIT_ERROR
            raise CliError(exit_code, _response_detail(response), response.status_code)
        return response.json() if response.content else None

    def require_game(self, game_id: str) -> None:
        """Refuse an unknown game with a usage error."""
        if self.store.get_game(game_id) is None:
            raise CliError(EXIT_USAGE, f"Game '{game_id}' not found in {self.games_dir}")

    def fetch(self, game_id: str) -> tuple[dict[str, Any], Game]:
        """The game as the API returns it, and as a model."""
        data = self.call("GET", f"/games/{game_id}")
        return data, Game.model_validate(data)

    def post_turn(
        self, game: Game, route: str, body: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any], Game]:
        """POST to a route of the game's current turn; return the state it responds with."""
        response = self.call(
            "POST", f"/games/{game.id}/turns/{game.turn_number}/{route}", json=body
        )
        return response["state"], Game.model_validate(response["state"])


def _response_detail(response: Any) -> str:
    """The refusal's detail as one line of text."""
    try:
        detail = response.json().get("detail", response.text)
    except ValueError:
        return response.text
    if isinstance(detail, list):  # a request validation error
        return "; ".join(
            f"{'.'.join(str(part) for part in item.get('loc', [])[1:])}: {item.get('msg')}"
            for item in detail
        )
    return str(detail)


# Naming


def side_name(game: Game, side: str) -> str:
    """'British (P1)' for a side with a nation, 'P1' without one."""
    if Side(side) not in game.nationalities:
        return side
    return f"{side_label(side, game.nationalities)} ({side})"


def _letter(index: int) -> str:
    return chr(ord("A") + index)


# Combat


def firing_options(game: Game, side: str) -> list[tuple[Ship, Broadside, list[Ship]]]:
    """Each loaded broadside of the side with a legal target, and its legal targets."""
    options = []
    for ship in game.get_ships_by_side(side):
        for broadside in Broadside:
            if not can_fire_broadside(ship, broadside):
                continue
            targets = get_legal_targets(
                ship, game.ships, broadside, map_width=game.map_width, map_height=game.map_height
            )
            if targets:
                options.append((ship, broadside, targets))
    return options


# Phases with no decision


def next_auto_step(game: Game) -> tuple[str, str, dict[str, Any] | None] | None:
    """The step that moves the game on when no decision is pending: name, route, body."""
    if game.game_ended:
        return None
    if game.phase == GamePhase.PLANNING:
        if all(orders is not None and orders.ready for orders in (game.p1_orders, game.p2_orders)):
            return "resolve movement", "resolve/movement", None
    elif game.phase == GamePhase.COMBAT:
        for side in SIDES:
            if not game.combat_done[side] and not firing_options(game, side):
                return f"{side_name(game, side)} done firing", "combat/done", {"side": side}
    elif game.phase == GamePhase.RELOAD:
        return f"advance to turn {game.turn_number + 1}", "advance", None
    return None


def run_auto_steps(
    api: Api, data: dict[str, Any], game: Game
) -> tuple[list[dict[str, Any]], dict[str, Any], Game]:
    """Run the steps with no decision; return them with their events, and the game."""
    steps = []
    while (step := next_auto_step(game)) is not None:
        name, route, body = step
        before = len(game.event_log)
        data, game = api.post_turn(game, route, body)
        steps.append({"step": name, "events": data["event_log"][before:]})
    return steps, data, game


# Movement


def move_counts(game: Game) -> dict[str, int]:
    """In planning, the number of distinct end states of each ship of a side still to order."""
    if game.game_ended or game.phase != GamePhase.PLANNING:
        return {}
    counts = {}
    for side in SIDES:
        orders = game.p1_orders if side == "P1" else game.p2_orders
        if orders is not None and orders.submitted:
            continue
        for ship in game.get_ships_by_side(side):
            if ship.in_battle:
                counts[ship.id] = end_state_count(game, ship.id)
    return counts


def _move_line(option: MoveOption) -> str:
    """One end state: the order, where it leaves the ship and the enemies in its arcs."""
    parts = [
        f"{option.notation:<6} bow ({option.bow.col},{option.bow.row}) "
        f"stern ({option.stern.col},{option.stern.row}) facing {option.facing.value}, "
        f"attitude {option.attitude}"
    ]
    if option.escaped:
        parts.append("sails off the map")
    if option.collides_with:
        parts.append(f"collides with {option.collides_with} if it holds still")
    if option.other_orders:
        parts.append(f"{option.other_orders} other orders end here")
    if not option.escaped and not option.collides_with:
        for broadside in ("L", "R"):
            entries = [
                f"{entry.ship_id} range {entry.range}"
                + (" (legal target)" if entry.legal_target else "")
                for entry in option.arcs
                if entry.broadside.value == broadside
            ]
            parts.append(f"{broadside}: {', '.join(entries) or 'none'}")
    if option.drift_warning:
        parts.append("may drift downwind")
    return "  " + "; ".join(parts)


# The text view


def render_view(api: Api, game: Game, counts: dict[str, int]) -> list[str]:
    """The text view of a game: header, ships, map and, in combat, the broadsides."""
    turn = f"Turn {game.turn_number}"
    if game.turn_limit is not None:
        turn += f" of {game.turn_limit}"
    lines = [
        f"Game {game.id} ({game.scenario_id})",
        f"{turn}  Phase: {game.phase.value}  Wind from {game.wind_direction.value}",
        _pending_line(game),
        "",
        "Ships:",
    ]
    for index, ship in enumerate(game.ships.values()):
        lines.extend(_ship_lines(game, _letter(index), ship))
    if counts:
        lines.extend(["", "Orders to give (distinct end states):"])
        lines.extend(
            f"  {ship_id}: {count} end states (wsim-play moves {game.id} {ship_id})"
            for ship_id, count in counts.items()
        )
    lines.append("")
    lines.extend(_map_lines(game))
    if game.phase == GamePhase.COMBAT and not game.game_ended:
        lines.extend(_combat_lines(api, game))
    return lines


def _pending_line(game: Game) -> str:
    if game.game_ended:
        return f"Game over: {_result(game)}"
    waiting = []
    for side in SIDES:
        name = side_name(game, side)
        if game.phase == GamePhase.PLANNING:
            orders = game.p1_orders if side == "P1" else game.p2_orders
            if orders is None or not orders.submitted:
                waiting.append(f"{name} orders")
            elif not orders.ready:
                waiting.append(f"{name} ready")
        elif game.phase == GamePhase.COMBAT and not game.combat_done[side]:
            waiting.append(f"{name} to fire or finish")
        elif game.phase == GamePhase.UNFOULING and not game.unfouling_done[side]:
            waiting.append(f"{name} to unfoul or finish")
    if game.phase in (GamePhase.MOVEMENT, GamePhase.RELOAD):
        waiting.append(f"the {game.phase.value} phase to resolve")
    return "Waiting for: " + ", ".join(waiting)


def _ship_lines(game: Game, letter: str, ship: Ship) -> list[str]:
    attitude = wind_attitude(ship.facing, game.wind_direction)
    allowance = attitude_allowance(attitude, ship.battle_sail_speed)
    broadsides = []
    for side, guns, carronades, load in (
        ("L", ship.guns_L, ship.carronades_L, ship.load_L),
        ("R", ship.guns_R, ship.carronades_R, ship.load_R),
    ):
        text = f"{side} {guns} guns"
        if carronades:
            text += f" + {carronades} carronades"
        broadsides.append(f"{text} {'empty' if load == LoadState.EMPTY else 'loaded'}")
    lines = [
        f"  {letter} {ship.id} {ship.name} - {side_name(game, ship.side.value)}",
        f"      bow ({ship.bow_hex.col},{ship.bow_hex.row}) "
        f"stern ({ship.stern_hex.col},{ship.stern_hex.row}) facing {ship.facing.value}, "
        f"wind attitude {attitude}, allowance {allowance}",
        f"      hull {ship.hull}/{ship.hull_max}, rigging {ship.rigging}/{ship.rigging_max}, "
        f"crew {ship.crew}/{ship.crew_max}, marines {ship.marines}/{ship.marines_max}, "
        f"crew quality {ship.crew_quality.value}",
        f"      {', '.join(broadsides)}",
    ]
    status = []
    if ship.fouled:
        status.append("fouled with " + ", ".join(sorted(ship.fouled_with)))
    if ship.struck:
        status.append("struck")
    if ship.escaped:
        status.append("escaped")
    if status:
        lines.append(f"      {'; '.join(status)}")
    return lines


def _map_lines(game: Game) -> list[str]:
    """One line per row from row 0, two characters per hex, a column header every 5."""
    cells = [[". "] * game.map_width for _ in range(game.map_height)]
    legend = []
    for index, ship in enumerate(game.ships.values()):
        letter = _letter(index)
        # Movement leaves an escaped ship's last coordinates, which other ships may now hold.
        if not ship.escaped:
            for hex_, mark in ((ship.stern_hex, letter.lower()), (ship.bow_hex, letter)):
                if hex_.row < game.map_height and hex_.col < game.map_width:
                    cells[hex_.row][hex_.col] = f"{mark} "
        suffix = " (escaped, off the map)" if ship.escaped else ""
        legend.append(f"  {letter}/{letter.lower()} {ship.id} {ship.name}{suffix}")
    header = [" "] * (game.map_width * 2)
    for col in range(0, game.map_width, 5):
        for offset, digit in enumerate(str(col)):
            if col * 2 + offset < len(header):
                header[col * 2 + offset] = digit
    lines = ["   " + "".join(header).rstrip()]
    lines.extend(f"{row:>2} " + "".join(cells[row]).rstrip() for row in range(game.map_height))
    lines.append("Bow uppercase, stern lowercase:")
    lines.extend(legend)
    return lines


def _combat_lines(api: Api, game: Game) -> list[str]:
    lines = ["", "Broadsides that can fire:"]
    for side in (side for side in SIDES if not game.combat_done[side]):
        for ship, broadside, targets in firing_options(game, side):
            lines.extend(_preview_line(api, game, ship, broadside, target) for target in targets)
    return lines


def _preview_line(api: Api, game: Game, ship: Ship, broadside: Broadside, target: Ship) -> str:
    """The preview route's range, guns, rake and Hit Table, or its refusal."""
    prefix = f"  {ship.id} {broadside.value} -> {target.id}"
    params = {"ship_id": ship.id, "broadside": broadside.value, "target_ship_id": target.id}
    try:
        table = api.call(
            "GET", f"/games/{game.id}/turns/{game.turn_number}/combat/preview", params=params
        )
    except CliError as e:
        if e.exit_code != EXIT_REFUSED:
            raise
        return f"{prefix}: {e.detail}"
    hit_table = "miss" if table["final_table"] is None else table["final_table"]
    return (
        f"{prefix}: range {table['range']}, guns {table['guns_firing']}, "
        f"rake {'yes' if table['rake'] else 'no'}, hit table {hit_table}"
    )


def _event_lines(events: list[dict[str, Any]]) -> list[str]:
    return [f"  {event['summary']}" for event in events]


# Commands


def _game_output(
    api: Api,
    command: str,
    game_id: str,
    action: tuple[str, dict[str, Any]] | None = None,
    lines: list[str] | None = None,
) -> Output:
    """POST an action (route, body) to a game, then run the auto steps; report the events."""
    api.require_game(game_id)
    data, game = api.fetch(game_id)
    before = len(game.event_log)
    if action is not None:
        data, game = api.post_turn(game, *action)
    events = data["event_log"][before:]
    steps, data, game = run_auto_steps(api, data, game)
    out = Output(command, game_id, data, events, steps, lines=list(lines or []))
    out.lines.extend(_event_lines(events))
    for step in steps:
        out.lines.append(f"== {step['step']} ==")
        out.lines.extend(_event_lines(step["events"]))
    if out.lines:
        out.lines.append("")
    out.move_counts = move_counts(game)
    out.lines.extend(render_view(api, game, out.move_counts))
    return out


def _scenario_names(api: Api) -> dict[str, str]:
    return {item["id"]: item["name"] for item in api.call("GET", "/games/scenarios")}


def cmd_scenarios(api: Api, args: argparse.Namespace) -> Output:
    items = api.call("GET", "/games/scenarios")
    lines = [f"{item['id']}  {item['name']}" for item in items]
    return Output("scenarios", items=items, lines=lines)


def cmd_new(api: Api, args: argparse.Namespace) -> Output:
    names = _scenario_names(api)
    if args.scenario_id not in names:
        raise CliError(
            EXIT_USAGE,
            f"Unknown scenario '{args.scenario_id}'; known: {', '.join(sorted(names))}",
        )
    created = api.call("POST", "/games", json={"scenario_id": args.scenario_id, "seed": args.seed})
    game_id = created["game_id"]
    name = names[args.scenario_id]
    return _game_output(
        api, "new", game_id, lines=[f"Game {game_id} created: {name} ({args.scenario_id})"]
    )


def _result(game: Game) -> str:
    if not game.game_ended:
        return "in progress"
    return "draw" if game.winner is None else f"{side_name(game, game.winner)} wins"


def cmd_games(api: Api, args: argparse.Namespace) -> Output:
    names = _scenario_names(api)
    items = [
        {
            "game_id": game.id,
            "scenario_id": game.scenario_id,
            "scenario_name": names.get(game.scenario_id),
            "turn": game.turn_number,
            "phase": game.phase.value,
            "result": _result(game),
        }
        for game in sorted(api.store.list_games(), key=lambda game: game.id)
    ]
    lines = [
        f"{item['game_id']}  {item['scenario_id']}  {item['scenario_name']}  "
        f"turn {item['turn']}  {item['phase']}  {item['result']}"
        for item in items
    ]
    return Output("games", items=items, lines=lines)


def cmd_state(api: Api, args: argparse.Namespace) -> Output:
    out = _game_output(api, "state", args.game)
    out.payload = {**out.to_json(), "move_counts": out.move_counts}
    return out


def cmd_moves(api: Api, args: argparse.Namespace) -> Output:
    api.require_game(args.game)
    _, game = api.fetch(args.game)
    if args.ship not in game.ships:
        raise CliError(
            EXIT_USAGE,
            f"Ship '{args.ship}' not found in game {args.game}; ships: {', '.join(game.ships)}",
        )
    ship = game.ships[args.ship]
    options = legal_moves(game, args.ship)
    lines = [
        f"Orders for {ship.id} {ship.name} from bow ({ship.bow_hex.col},{ship.bow_hex.row}) "
        f"facing {ship.facing.value}, one line per end state, farthest first:",
        *(_move_line(option) for option in options),
        MOVES_NOTE,
    ]
    payload = {
        "command": "moves",
        "game_id": args.game,
        "ship_id": args.ship,
        "moves": [option.model_dump(mode="json") for option in options],
        "note": MOVES_NOTE,
    }
    return Output("moves", game_id=args.game, lines=lines, payload=payload)


def parse_orders(tokens: list[str]) -> list[dict[str, str]]:
    """Parse ship=notation tokens; a malformed token or a repeated ship is a usage error."""
    orders = []
    seen = set()
    for token in tokens:
        ship_id, sep, notation = token.partition("=")
        if not sep or not ship_id or not notation:
            raise CliError(EXIT_USAGE, f"Order '{token}' is not <ship>=<notation>")
        if ship_id in seen:
            raise CliError(EXIT_USAGE, f"Ship '{ship_id}' is given more than one order")
        seen.add(ship_id)
        orders.append({"ship_id": ship_id, "movement_string": notation})
    return orders


# The commands that POST one action: (route, body from the arguments)
ACTIONS: dict[str, tuple[str, Callable[[argparse.Namespace], dict[str, Any]]]] = {
    "orders": ("orders", lambda a: {"side": a.side, "orders": parse_orders(a.orders)}),
    "ready": ("ready", lambda a: {"side": a.side}),
    "fire": (
        "combat/fire",
        lambda a: {
            "ship_id": a.ship,
            "broadside": a.broadside,
            "target_ship_id": a.target,
            "aim": a.aim,
        },
    ),
    "done": ("combat/done", lambda a: {"side": a.side}),
    "unfoul": (
        "unfouling/attempt",
        lambda a: {"ship_id": a.ship, "partner_ship_id": a.partner, "cut_rigging": a.cut_rigging},
    ),
    "unfoul-done": ("unfouling/done", lambda a: {"side": a.side}),
}


def cmd_action(api: Api, args: argparse.Namespace) -> Output:
    route, body = ACTIONS[args.command]
    return _game_output(api, args.command, args.game, (route, body(args)))


def cmd_log(api: Api, args: argparse.Namespace) -> Output:
    if args.turn is not None and args.turn < 1:
        raise CliError(EXIT_USAGE, "--turn must be 1 or more")
    api.require_game(args.game)
    data, _ = api.fetch(args.game)
    items = [
        event
        for event in data["event_log"]
        if args.turn is None or event["turn_number"] == args.turn
    ]
    lines = [f"T{event['turn_number']} {event['phase']}: {event['summary']}" for event in items]
    return Output("log", game_id=args.game, items=items, lines=lines)


COMMANDS: dict[str, Callable[[Api, argparse.Namespace], Output]] = {
    "scenarios": cmd_scenarios,
    "new": cmd_new,
    "games": cmd_games,
    "state": cmd_state,
    "moves": cmd_moves,
    "log": cmd_log,
    **dict.fromkeys(ACTIONS, cmd_action),
}


def build_parser() -> argparse.ArgumentParser:
    """The parser; --games-dir and --json are accepted before or after the command."""

    def add_common(parser: argparse.ArgumentParser, games_dir: Any, as_json: Any) -> None:
        parser.add_argument(
            "--games-dir",
            default=games_dir,
            help="directory of saved games (default: $WSIM_PLAY_DIR, else backend/.wsim-play)",
        )
        parser.add_argument(
            "--json", action="store_true", default=as_json, help="print one JSON object"
        )

    parser = _Parser(
        prog="wsim-play",
        description="Play a Wooden Ships & Iron Men game from the command line.",
        allow_abbrev=False,
    )
    add_common(parser, None, False)
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    def add(
        name: str, help_text: str, game: bool = True, side: bool = False
    ) -> argparse.ArgumentParser:
        command = sub.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)
        # Given after the command, the option overrides the one before; absent, it keeps it
        add_common(command, argparse.SUPPRESS, argparse.SUPPRESS)
        if game:
            command.add_argument("game", help="game id")
        if side:
            command.add_argument("side", choices=SIDES)
        return command

    add("scenarios", "list scenario ids and names", game=False)
    new = add("new", "create a game from a scenario", game=False)
    new.add_argument("scenario_id")
    new.add_argument("--seed", type=int, help="dice seed: the same play rolls the same dice")
    add("games", "list the games in the games directory", game=False)
    add("state", "show a game")
    moves = add(
        "moves",
        "list a ship's legal orders this turn, where each leaves the ship and the enemies "
        "then in its broadside arcs (other ships hold still)",
    )
    moves.add_argument("ship", help="ship id")
    orders = add("orders", "submit a side's orders, one for each ship in the battle", side=True)
    orders.add_argument("orders", nargs="+", metavar="ship=notation", help="e.g. p1_frigate_1=L1")
    add("ready", "mark a side ready", side=True)
    fire = add("fire", "fire a broadside")
    fire.add_argument("ship", help="id of the ship that fires")
    fire.add_argument("broadside", choices=("L", "R"))
    fire.add_argument("target", help="id of the target ship")
    fire.add_argument("aim", choices=("hull", "rigging"))
    add("done", "mark a side done firing", side=True)
    unfoul = add("unfoul", "attempt to unfoul a ship from its partner")
    unfoul.add_argument("ship", help="id of the ship that attempts")
    unfoul.add_argument("partner", help="id of the ship it is fouled with")
    unfoul.add_argument("--cut-rigging", action="store_true", help="cut a rigging box for +1")
    add("unfoul-done", "mark a side done unfouling", side=True)
    log = add("log", "print the event log")
    log.add_argument("--turn", type=int, help="only this turn's events")
    return parser


def resolve_games_dir(flag: str | None) -> Path:
    """--games-dir, else $WSIM_PLAY_DIR, else backend/.wsim-play."""
    return Path(flag or os.environ.get("WSIM_PLAY_DIR") or DEFAULT_GAMES_DIR)


def _prepare_games_dir(games_dir: Path) -> None:
    try:
        games_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise CliError(EXIT_USAGE, f"Cannot create games directory {games_dir}: {e}") from e
    if not os.access(games_dir, os.W_OK):
        raise CliError(EXIT_USAGE, f"Cannot write to games directory {games_dir}")


def _open_store(games_dir: Path) -> PersistentGameStore:
    """The store of the games directory; exit 3 if a saved game cannot be loaded.

    PersistentGameStore drops every saved game when one fails to load and hides the error,
    so each file is loaded here first.
    """
    persistence = GamePersistence(games_dir)
    for game_id in persistence.list_saved_games():
        try:
            persistence.load_game(game_id)
        except Exception as e:
            path = games_dir / f"{game_id}.json"
            raise CliError(EXIT_ERROR, f"Cannot load saved game {path}: {e}") from e
    return PersistentGameStore(save_directory=games_dir, auto_load=True)


def _run(args: argparse.Namespace) -> Output:
    games_dir = resolve_games_dir(args.games_dir)
    _prepare_games_dir(games_dir)
    previous = store_module._game_store
    store = _open_store(games_dir)
    store_module._game_store = store
    try:
        return COMMANDS[args.command](Api(TestClient(app), store, games_dir), args)
    finally:
        store_module._game_store = previous


def _report_error(error: CliError, as_json: bool) -> int:
    if as_json:
        payload = {
            "error": {
                "exit_code": error.exit_code,
                "status": error.status,
                "detail": error.detail,
            }
        }
        print(json.dumps(payload))
    else:
        print(f"wsim-play: {error.detail}", file=sys.stderr)
    return error.exit_code


def main(argv: list[str] | None = None) -> int:
    """Run one wsim-play command; return its exit code."""
    argv = sys.argv[1:] if argv is None else list(argv)
    as_json = "--json" in argv  # for a usage error, raised before parsing ends
    try:
        args = build_parser().parse_args(argv)
        as_json = args.json
        out = _run(args)
    except SystemExit as e:  # -h
        return e.code if isinstance(e.code, int) else 0
    except CliError as e:
        return _report_error(e, as_json)
    except Exception as e:
        return _report_error(CliError(EXIT_ERROR, f"{type(e).__name__}: {e}"), as_json)
    if as_json:
        print(json.dumps(out.to_json()))
    elif out.lines:
        print("\n".join(out.lines))
    return 0

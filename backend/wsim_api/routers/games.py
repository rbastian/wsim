"""Game management API endpoints."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from wsim_core.engine.arc import get_broadside_arc_hexes
from wsim_core.engine.collision import CollisionRecord
from wsim_core.engine.combat import (
    HitTables,
    apply_pending_broadsides,
    broadside_fire_summary,
    broadside_guns,
    broadside_table,
    can_fire_broadside,
    can_reach,
    fire_refusal,
    get_legal_targets,
    is_rake,
    reach_refusal,
    resolve_broadside_fire,
)
from wsim_core.engine.drift import check_and_apply_drift
from wsim_core.engine.fouling import apply_fouling, apply_unfouling, roll_fouling, roll_unfouling
from wsim_core.engine.movement_executor import (
    MovementExecutionError,
    cut_at_map_exit,
    execute_simultaneous_movement,
)
from wsim_core.engine.movement_parser import (
    MovementParseError,
    is_no_movement,
    parse_movement,
)
from wsim_core.engine.nations import side_label, side_subject
from wsim_core.engine.reload import create_reload_event, reload_all_ships
from wsim_core.engine.rng import RNG, GameDice, create_rng
from wsim_core.engine.targeting import get_all_valid_targets, get_ships_in_arc
from wsim_core.engine.victory import (
    VictoryResult,
    check_left_battle,
    check_victory_condition,
    create_victory_event,
)
from wsim_core.engine.wind import validate_movement_against_wind
from wsim_core.models.common import AimPoint, Broadside, GamePhase, LoadState
from wsim_core.models.events import EventLogEntry
from wsim_core.models.game import (
    MAX_SEED,
    BroadsideTable,
    Game,
    PendingBroadside,
    UnfoulingAttempt,
)
from wsim_core.models.orders import ShipOrders, TurnOrders
from wsim_core.models.ship import Ship
from wsim_core.serialization.scenario_loader import (
    ScenarioLoadError,
    initialize_game_from_scenario,
    load_scenario_from_file,
)

from ..store import get_game_store

router = APIRouter(prefix="/games", tags=["games"])

# Get the scenarios directory (relative to backend/)
SCENARIOS_DIR = Path(__file__).parent.parent.parent / "scenarios"


class CreateGameRequest(BaseModel):
    """Request to create a new game."""

    scenario_id: str = Field(description="Scenario ID to load")
    seed: int | None = Field(
        default=None,
        ge=0,
        le=MAX_SEED,
        strict=True,
        description="Dice seed; a game with a seed rolls the same dice for the same play",
    )


class CreateGameResponse(BaseModel):
    """Response after creating a game."""

    game_id: str = Field(description="Unique game identifier")
    state: Game = Field(description="Initial game state")


class ScenarioInfo(BaseModel):
    """Information about an available scenario."""

    id: str = Field(description="Scenario ID")
    name: str = Field(description="Scenario name")
    description: str = Field(description="Scenario description")


@router.get("/scenarios", response_model=list[ScenarioInfo])
async def list_scenarios() -> list[ScenarioInfo]:
    """List all available scenarios.

    Returns:
        List of available scenarios with basic info

    Raises:
        HTTPException: If scenarios directory is not accessible
    """
    if not SCENARIOS_DIR.exists():
        raise HTTPException(status_code=500, detail="Scenarios directory not found")

    scenarios: list[ScenarioInfo] = []

    for scenario_file in SCENARIOS_DIR.glob("*.json"):
        try:
            scenario = load_scenario_from_file(scenario_file)
            scenarios.append(
                ScenarioInfo(
                    id=scenario.id,
                    name=scenario.name,
                    description=scenario.description,
                )
            )
        except ScenarioLoadError:
            # Skip invalid scenario files
            continue

    return scenarios


@router.post("", response_model=CreateGameResponse, status_code=201)
async def create_game(request: CreateGameRequest) -> CreateGameResponse:
    """Create a new game from a scenario.

    Args:
        request: Game creation request

    Returns:
        Created game with initial state

    Raises:
        HTTPException: If scenario not found or game creation fails
    """
    store = get_game_store()

    # Find scenario file
    scenario_file = SCENARIOS_DIR / f"{request.scenario_id}.json"
    if not scenario_file.exists():
        raise HTTPException(
            status_code=404,
            detail=f"Scenario '{request.scenario_id}' not found",
        )

    # Load scenario
    try:
        scenario = load_scenario_from_file(scenario_file)
    except ScenarioLoadError as e:
        raise HTTPException(
            status_code=400,
            detail=f"Failed to load scenario: {e}",
        ) from e

    # Generate game ID and initialize game
    game_id = store.generate_game_id()
    game = initialize_game_from_scenario(scenario, game_id)
    game.seed = request.seed

    # Store game
    try:
        store.create_game(game)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e

    return CreateGameResponse(game_id=game.id, state=game)


@router.get("/{game_id}", response_model=Game)
async def get_game(game_id: str) -> Game:
    """Get game state by ID.

    Args:
        game_id: The game identifier

    Returns:
        Current game state

    Raises:
        HTTPException: If game not found
    """
    store = get_game_store()
    game = store.get_game(game_id)

    if game is None:
        raise HTTPException(status_code=404, detail=f"Game '{game_id}' not found")

    return game


@router.delete("/{game_id}", status_code=204)
async def delete_game(game_id: str) -> None:
    """Delete a game.

    Args:
        game_id: The game identifier

    Raises:
        HTTPException: If game not found
    """
    store = get_game_store()

    try:
        store.delete_game(game_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


def _dice(game: Game) -> RNG:
    """Return the game's dice: an unseeded RNG, or its seeded sequence resumed."""
    if game.seed is None:
        return create_rng()
    return GameDice(game.seed, game.rolls_used)


def _save_change(game: Game, dice: RNG | None = None) -> None:
    """Record the seeded dice rolled, increment the game's revision once and store it.

    The dice count changes only here, and is put back if the save fails, so a
    request that fails keeps the old count.
    """
    rolls_before = game.rolls_used
    if isinstance(dice, GameDice):
        game.rolls_used = dice.rolls_used
    game.revision += 1
    try:
        get_game_store().update_game(game)
    except BaseException:
        game.rolls_used = rolls_before
        raise


def _is_no_movement(movement_string: str) -> bool:
    """Return True if the order parses to no movement (the '0' order)."""
    try:
        return is_no_movement(parse_movement(movement_string))
    except MovementParseError:
        return False


def _orders_missing(game: Game, side: str) -> str:
    """The refusal for a side that has not submitted orders."""
    return f"{side_label(side, game.nationalities)} orders have not been submitted"


def _side_out_of_battle(game: Game, side: str) -> bool:
    """Return True if no ship of the side is left in the battle (all struck or escaped)."""
    return not any(ship.in_battle for ship in game.get_ships_by_side(side))


def _store_orders(game: Game, turn_orders: TurnOrders) -> None:
    """Store a side's orders on the game."""
    if turn_orders.side == "P1":
        game.p1_orders = turn_orders
    else:
        game.p2_orders = turn_orders


def auto_submit_struck_sides(game: Game) -> None:
    """Store every side with no ship left in the battle as submitted and ready.

    Such a side has nothing to order, so it must not hold up the planning phase.
    """
    for side in ("P1", "P2"):
        if _side_out_of_battle(game, side):
            _store_orders(
                game,
                TurnOrders(
                    turn_number=game.turn_number,
                    side=side,
                    orders=[],
                    submitted=True,
                    ready=True,
                ),
            )


class SubmitOrdersRequest(BaseModel):
    """Request to submit movement orders for a turn."""

    side: str = Field(description="Player side (P1 or P2)", pattern="^(P1|P2)$")
    orders: list[ShipOrders] = Field(description="Orders for each ship")


class SubmitOrdersResponse(BaseModel):
    """Response after submitting orders."""

    state: Game = Field(description="Updated game state")
    orders_submitted: bool = Field(description="Whether orders were successfully submitted")


@router.post("/{game_id}/turns/{turn}/orders", response_model=SubmitOrdersResponse)
async def submit_orders(
    game_id: str, turn: int, request: SubmitOrdersRequest
) -> SubmitOrdersResponse:
    """Submit movement orders for a player's ships.

    Args:
        game_id: The game identifier
        turn: The turn number
        request: Orders submission request

    Returns:
        Updated game state with orders recorded

    Raises:
        HTTPException: If game not found, turn mismatch, or invalid phase
    """
    store = get_game_store()
    game = store.get_game(game_id)

    if game is None:
        raise HTTPException(status_code=404, detail=f"Game '{game_id}' not found")

    # Validate turn number
    if turn != game.turn_number:
        raise HTTPException(
            status_code=400,
            detail=f"Turn mismatch: expected {game.turn_number}, got {turn}",
        )

    # Validate phase
    if game.phase != GamePhase.PLANNING:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot submit orders in phase {game.phase.value}",
        )

    if _side_out_of_battle(game, request.side):
        label = side_label(request.side, game.nationalities)
        if all(ship.struck for ship in game.get_ships_by_side(request.side)):
            detail = f"All of the {label} ships have struck"
        else:
            detail = f"None of the {label} ships is left in the battle"
        raise HTTPException(status_code=400, detail=detail)

    # Validate that all orders are for ships belonging to this player
    side_ships = game.get_ships_by_side(request.side)
    player_ships = {ship.id for ship in side_ships}
    order_ship_ids = {order.ship_id for order in request.orders}

    if not order_ship_ids.issubset(player_ships):
        invalid_ships = order_ship_ids - player_ships
        raise HTTPException(
            status_code=400,
            detail=(
                f"Invalid ship IDs for {side_label(request.side, game.nationalities)}: "
                f"{invalid_ships}"
            ),
        )

    # Validate that every ship still in the battle has orders
    missing_names = [
        ship.name for ship in side_ships if ship.in_battle and ship.id not in order_ship_ids
    ]
    if missing_names:
        raise HTTPException(
            status_code=400,
            detail=f"Missing orders for ships: {', '.join(missing_names)}",
        )

    # A struck, escaped or fouled ship may only be given the no-movement order.
    # Each order is walked against the map edges, then against the wind up to
    # the step where it leaves the map: an order that sails off the map is
    # accepted, a turn that swings the stern off is refused.
    for order in request.orders:
        ship = game.ships[order.ship_id]
        if _is_no_movement(order.movement_string):
            continue
        if ship.struck:
            raise HTTPException(
                status_code=400,
                detail=f"{ship.name} has struck and cannot move",
            )
        if ship.escaped:
            raise HTTPException(
                status_code=400,
                detail=f"{ship.name} has left the battle and cannot move",
            )
        if ship.fouled:
            raise HTTPException(
                status_code=400,
                detail=f"{ship.name} is fouled and cannot move or turn",
            )
        try:
            parsed = parse_movement(order.movement_string)
        except MovementParseError as e:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid movement for {ship.name}: {e}",
            ) from e
        try:
            kept = cut_at_map_exit(parsed, ship, game.map_width, game.map_height)
            validate_movement_against_wind(kept, ship, game.wind_direction)
        except (MovementExecutionError, MovementParseError) as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    # Create TurnOrders
    turn_orders = TurnOrders(
        turn_number=turn,
        side=request.side,
        orders=request.orders,
        submitted=True,
    )

    # Store orders
    _store_orders(game, turn_orders)

    # Update game in store
    _save_change(game)

    return SubmitOrdersResponse(state=game, orders_submitted=True)


class MarkReadyRequest(BaseModel):
    """Request to mark a player as ready."""

    side: str = Field(description="Player side (P1 or P2)", pattern="^(P1|P2)$")


class MarkReadyResponse(BaseModel):
    """Response after marking ready."""

    state: Game = Field(description="Updated game state")
    ready: bool = Field(description="Whether the player is now ready")
    both_ready: bool = Field(description="Whether both players are ready")


@router.post("/{game_id}/turns/{turn}/ready", response_model=MarkReadyResponse)
async def mark_ready(game_id: str, turn: int, request: MarkReadyRequest) -> MarkReadyResponse:
    """Mark a player as ready to proceed.

    When both players are ready, orders are revealed.

    Args:
        game_id: The game identifier
        turn: The turn number
        request: Ready request

    Returns:
        Updated game state with ready status

    Raises:
        HTTPException: If game not found, turn mismatch, invalid phase, or orders not submitted
    """
    store = get_game_store()
    game = store.get_game(game_id)

    if game is None:
        raise HTTPException(status_code=404, detail=f"Game '{game_id}' not found")

    # Validate turn number
    if turn != game.turn_number:
        raise HTTPException(
            status_code=400,
            detail=f"Turn mismatch: expected {game.turn_number}, got {turn}",
        )

    # Validate phase
    if game.phase != GamePhase.PLANNING:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot mark ready in phase {game.phase.value}",
        )

    # Validate that the player has submitted orders
    player_orders = game.p1_orders if request.side == "P1" else game.p2_orders
    if player_orders is None or not player_orders.submitted:
        raise HTTPException(
            status_code=400,
            detail=_orders_missing(game, request.side),
        )

    # Mark the player's orders as ready
    player_orders.ready = True

    # Check if both players are ready
    both_ready = (
        game.p1_orders is not None
        and game.p1_orders.ready
        and game.p2_orders is not None
        and game.p2_orders.ready
    )

    # Update game in store
    _save_change(game)

    return MarkReadyResponse(state=game, ready=True, both_ready=both_ready)


class ResolveMovementResponse(BaseModel):
    """Response after resolving movement."""

    state: Game = Field(description="Updated game state with new ship positions")
    events: list[EventLogEntry] = Field(description="Event log entries for movement phase")


def create_collision_event(
    record: CollisionRecord, ships: dict[str, Ship], turn_number: int
) -> EventLogEntry:
    """Build the event log entry for one collision record."""

    def names(ship_ids: list[str]) -> str:
        return " and ".join(ships[ship_id].name for ship_id in ship_ids)

    where = ", ".join(f"({h.col}, {h.row})" for h in record.hexes)
    outcome = []
    if record.staying_ship_ids:
        outcome.append(f"{names(record.staying_ship_ids)} stays")
    if record.reverted_ship_ids:
        outcome.append(f"{names(record.reverted_ship_ids)} moves back")
    return EventLogEntry(
        turn_number=turn_number,
        phase=GamePhase.MOVEMENT,
        event_type="collision",
        summary=(
            f"Collision at step {record.step} between {names(record.ship_ids)} at {where}: "
            f"{'; '.join(outcome)} ({record.rule.replace('_', ' ')}). "
            f"Voluntary movement ends for both ships."
        ),
        metadata=record.model_dump(mode="json"),
    )


@router.post("/{game_id}/turns/{turn}/resolve/movement", response_model=ResolveMovementResponse)
async def resolve_movement(game_id: str, turn: int) -> ResolveMovementResponse:
    """Resolve simultaneous movement for all ships.

    This endpoint executes the movement phase including:
    1. Parse movement orders for all ships
    2. Execute simultaneous movement step-by-step
    3. Detect and resolve collisions
    4. Roll on the Fouling Table for each collision
    5. Update drift tracking and apply drift; fouled groups drift together
    6. If a ship that sailed or drifted off the map ends the game, move to
       RELOAD with the game ended
    7. Otherwise transition to COMBAT phase; a side with no ship left in the
       battle is done firing, and if both sides are, combat ends at once

    Args:
        game_id: The game identifier
        turn: The turn number

    Returns:
        Updated game state with new ship positions and movement events

    Raises:
        HTTPException: If game not found, turn mismatch, invalid phase, or movement fails
    """
    store = get_game_store()
    game = store.get_game(game_id)

    if game is None:
        raise HTTPException(status_code=404, detail=f"Game '{game_id}' not found")

    # Validate turn number
    if turn != game.turn_number:
        raise HTTPException(
            status_code=400,
            detail=f"Turn mismatch: expected {game.turn_number}, got {turn}",
        )

    # Validate phase
    if game.phase != GamePhase.PLANNING:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot resolve movement in phase {game.phase.value}",
        )

    # Validate that both players have submitted orders
    if game.p1_orders is None or not game.p1_orders.submitted:
        raise HTTPException(status_code=400, detail=_orders_missing(game, "P1"))

    if game.p2_orders is None or not game.p2_orders.submitted:
        raise HTTPException(status_code=400, detail=_orders_missing(game, "P2"))

    # Collect all movement events
    all_events: list[EventLogEntry] = []

    rng = _dice(game)

    # Parse movement orders. A fouled ship cannot move or turn, whatever its
    # stored order, so its order is neither parsed nor checked. An escaped ship
    # takes no part in movement, so its order is dropped.
    submitted_orders: dict[str, str] = {}
    plotted = {}
    no_movement = parse_movement("0")
    try:
        # Combine both players' orders
        all_orders = (game.p1_orders.orders if game.p1_orders else []) + (
            game.p2_orders.orders if game.p2_orders else []
        )

        for order in all_orders:
            ship = game.get_ship(order.ship_id)
            if ship.escaped:
                continue
            if ship.fouled:
                submitted_orders[order.ship_id] = order.movement_string
                plotted[order.ship_id] = no_movement
                continue
            parsed = parse_movement(order.movement_string)
            kept = cut_at_map_exit(parsed, ship, game.map_width, game.map_height)
            validate_movement_against_wind(kept, ship, game.wind_direction)
            submitted_orders[order.ship_id] = parsed.original_notation
            plotted[order.ship_id] = parsed

    except (KeyError, MovementExecutionError, MovementParseError) as e:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid movement orders: {e}",
        ) from e

    # Execute simultaneous movement step by step, resolving collisions as they happen
    try:
        updated_ships, movement_result = execute_simultaneous_movement(
            ships=game.ships,
            movements=plotted,
            map_width=game.map_width,
            map_height=game.map_height,
            rng=rng,
            wind_direction=game.wind_direction,
        )
    except MovementExecutionError as e:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid movement: {e}",
        ) from e
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Movement execution failed: {e}",
        ) from e

    # Create movement events
    for ship_id, bow_advanced in movement_result.ships_moved.items():
        ship = updated_ships[ship_id]
        all_events.append(
            EventLogEntry(
                turn_number=turn,
                phase=GamePhase.MOVEMENT,
                event_type="movement",
                summary=(
                    f"Ship {ship.name} executed movement: "
                    f"{movement_result.executed_movements[ship_id]}"
                ),
                metadata={
                    "ship_id": ship_id,
                    "ship_name": ship.name,
                    "movement_string": submitted_orders[ship_id],
                    "executed_movement": movement_result.executed_movements[ship_id],
                    "bow_advanced": bow_advanced,
                    "final_position": {
                        "bow": {"col": ship.bow_hex.col, "row": ship.bow_hex.row},
                        "stern": {"col": ship.stern_hex.col, "row": ship.stern_hex.row},
                        "facing": ship.facing.value,
                    },
                },
            )
        )

    for ship_id in movement_result.escaped_ship_ids:
        ship = updated_ships[ship_id]
        all_events.append(
            EventLogEntry(
                turn_number=turn,
                phase=GamePhase.MOVEMENT,
                event_type="ship_escaped",
                summary=f"{ship.name} sails off the map and leaves the battle",
                metadata={"ship_id": ship_id, "ship_name": ship.name, "cause": "movement"},
            )
        )

    # Log each collision, then roll on the Fouling Table for the pair
    resolved_ships = updated_ships
    for record in movement_result.collisions:
        all_events.append(create_collision_event(record, resolved_ships, turn))
        fouling_result = roll_fouling(record, resolved_ships, plotted, rng, turn)
        all_events.extend(fouling_result.events)
        resolved_ships = apply_fouling(resolved_ships, fouling_result, turn)

    # Update drift tracking and apply drift; fouled groups drift together, and
    # ships that fouled this turn do not drift until turn + 2
    drifted_ships, drift_result = check_and_apply_drift(
        ships=resolved_ships,
        movement_result=movement_result.ships_moved,
        wind_direction=game.wind_direction,
        map_width=game.map_width,
        map_height=game.map_height,
        turn_number=turn,
    )
    all_events.extend(drift_result.events)

    # Update game state. An escape can end the game here, before combat.
    game.ships = drifted_ships
    victory_result = check_left_battle(game)
    if victory_result.game_ended:
        all_events.append(_end_game(game, victory_result, turn, GamePhase.MOVEMENT))
        game.phase = GamePhase.RELOAD
        game.event_log.extend(all_events)
    else:
        game.event_log.extend(all_events)
        all_events.extend(_start_combat(game, turn))

    # Update game in store
    _save_change(game, rng)

    return ResolveMovementResponse(state=game, events=all_events)


def _start_combat(game: Game, turn: int) -> list[EventLogEntry]:
    """Move to COMBAT with no pending broadsides; return the events if combat ends at once.

    A side with no ship left in the battle is done firing from the start. If both
    sides are, combat ends at once.
    """
    game.phase = GamePhase.COMBAT
    game.pending_broadsides = []
    game.combat_done = {side: _side_out_of_battle(game, side) for side in ("P1", "P2")}
    if all(game.combat_done.values()):
        return _end_combat(game, turn)
    return []


def _end_game(game: Game, result: VictoryResult, turn: int, phase: GamePhase) -> EventLogEntry:
    """Mark the game ended with the result's winner; return the game_end event."""
    game.game_ended = True
    game.winner = result.winner
    return create_victory_event(result, turn, phase)


def _end_combat(game: Game, turn: int) -> list[EventLogEntry]:
    """End the combat phase once both sides are done firing.

    In order: apply the pending broadsides' damage (which strikes ships whose hull
    reaches 0), reload the broadsides of ships that have not struck, check victory,
    and move to RELOAD. The events are added to the log and returned.
    """
    game.ships, events = apply_pending_broadsides(game.ships, game.pending_broadsides, turn)
    game.pending_broadsides = []

    for result in reload_all_ships(list(game.ships.values()), turn):
        event = create_reload_event(result, turn, game.get_ship(result.ship_id).name)
        if event is not None:
            events.append(event)

    victory_result = check_victory_condition(game)
    if victory_result.game_ended:
        events.append(_end_game(game, victory_result, turn, GamePhase.COMBAT))

    game.phase = GamePhase.RELOAD
    game.event_log.extend(events)
    return events


def _check_fire(
    game_id: str, turn: int, ship_id: str, broadside_name: str, target_ship_id: str
) -> tuple[Game, Ship, Broadside, Ship]:
    """The checks of a broadside before it fires, shared by fire and preview.

    Returns the game, the firing ship, the broadside and the target. Raises the
    HTTPException that the fire endpoint gives when a check fails. The checks that
    depend on aim and reach are fire_refusal's.
    """
    store = get_game_store()
    game = store.get_game(game_id)

    if game is None:
        raise HTTPException(status_code=404, detail=f"Game '{game_id}' not found")

    # Validate turn number
    if turn != game.turn_number:
        raise HTTPException(
            status_code=400,
            detail=f"Turn mismatch: expected {game.turn_number}, got {turn}",
        )

    # Validate phase
    if game.phase != GamePhase.COMBAT:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot fire in phase {game.phase.value}",
        )

    if game.game_ended:
        raise HTTPException(status_code=400, detail="The game has ended")

    # Get firing ship
    try:
        firing_ship = game.get_ship(ship_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=f"Ship '{ship_id}' not found") from e

    side = firing_ship.side.value
    if game.combat_done[side]:
        subject = side_subject(side, game.nationalities, "are", "is")
        raise HTTPException(status_code=400, detail=f"{subject} done firing")

    broadside = Broadside.L if broadside_name == "L" else Broadside.R

    # Validate that the broadside can fire
    if not can_fire_broadside(firing_ship, broadside):
        reasons = []
        if firing_ship.struck:
            reasons.append("ship has struck")
        if firing_ship.escaped:
            reasons.append("ship has left the battle")
        load_state = firing_ship.load_L if broadside == Broadside.L else firing_ship.load_R
        if load_state == LoadState.EMPTY:
            reasons.append("broadside is not loaded")
        if broadside_guns(firing_ship, broadside) <= 0:
            reasons.append("no guns on this broadside")

        raise HTTPException(
            status_code=400,
            detail=f"Cannot fire broadside: {', '.join(reasons)}",
        )

    # Get legal targets using closest-target rule
    legal_targets = get_legal_targets(
        firing_ship,
        game.ships,
        broadside,
        map_width=game.map_width,
        map_height=game.map_height,
    )

    if not legal_targets:
        raise HTTPException(
            status_code=400,
            detail="No legal targets in broadside arc",
        )

    # Validate that the requested target is legal
    target_ship_ids = {ship.id for ship in legal_targets}
    if target_ship_id not in target_ship_ids:
        legal_names = [ship.name for ship in legal_targets]
        raise HTTPException(
            status_code=400,
            detail=(
                f"Target '{target_ship_id}' is not a legal target. "
                f"Closest-target rule requires firing at one of: {', '.join(legal_names)}"
            ),
        )

    # Get target ship
    try:
        target_ship = game.get_ship(target_ship_id)
    except KeyError as e:
        raise HTTPException(
            status_code=404, detail=f"Target ship '{target_ship_id}' not found"
        ) from e

    return game, firing_ship, broadside, target_ship


class FireBroadsideRequest(BaseModel):
    """Request to fire a ship's broadside."""

    ship_id: str = Field(description="ID of the ship firing")
    broadside: str = Field(description="Which broadside (L or R)", pattern="^(L|R)$")
    target_ship_id: str = Field(description="ID of the target ship")
    aim: str = Field(description="Aim point (hull or rigging)", pattern="^(hull|rigging)$")


class FireBroadsideResponse(BaseModel):
    """Response after firing a broadside."""

    state: Game = Field(
        description="Updated game state; the broadside's damage is pending until combat ends"
    )
    events: list[EventLogEntry] = Field(description="Combat event log entries")


@router.post("/{game_id}/turns/{turn}/combat/fire", response_model=FireBroadsideResponse)
async def fire_broadside(
    game_id: str, turn: int, request: FireBroadsideRequest
) -> FireBroadsideResponse:
    """Fire a ship's broadside at a target.

    This endpoint implements player-driven combat with the closest-target rule.
    Fire within a combat phase is simultaneous: the dice roll now, and the damage
    lands when both sides are done firing (see combat/done).
    1. Refuses fire once the game has ended or the firing ship's side is done
    2. Validates that the firing ship can fire (not struck, broadside loaded)
    3. Validates that the target is legal (closest enemy in arc)
    4. Refuses hull aim beyond range 5, and a broadside with no gun that can reach
    5. Resolves the broadside on the Hit Determination Table and Hit Tables 0-8
    6. Marks the broadside as empty and fired, and records the pending broadside
    7. Returns updated state and combat events

    Args:
        game_id: The game identifier
        turn: The turn number
        request: Firing request with ship, broadside, target, and aim

    Returns:
        Updated game state with the broadside pending and combat events

    Raises:
        HTTPException: If validation fails or firing is not legal
    """
    game, firing_ship, broadside, target_ship = _check_fire(
        game_id, turn, request.ship_id, request.broadside, request.target_ship_id
    )
    aim = AimPoint.HULL if request.aim == "hull" else AimPoint.RIGGING

    refusal = fire_refusal(firing_ship, target_ship, broadside, aim)
    if refusal is not None:
        raise HTTPException(status_code=400, detail=refusal)

    dice = _dice(game)
    hit_result = resolve_broadside_fire(
        firing_ship=firing_ship,
        target_ship=target_ship,
        broadside=broadside,
        aim=aim,
        rng=dice,
        hit_tables=HitTables(),
    )

    # The damage lands when combat ends; record it as pending
    game.pending_broadsides.append(
        PendingBroadside(
            firing_ship_id=firing_ship.id,
            broadside=broadside,
            target_ship_id=target_ship.id,
            aim=aim,
            **hit_result.model_dump(),
        )
    )

    # Mark broadside as fired (empty), and as no longer the Initial Broadside
    if broadside == Broadside.L:
        firing_ship.load_L = LoadState.EMPTY
        firing_ship.fired_L = True
    else:
        firing_ship.load_R = LoadState.EMPTY
        firing_ship.fired_R = True

    # Create combat event
    event = EventLogEntry(
        turn_number=turn,
        phase=GamePhase.COMBAT,
        event_type="broadside_fire",
        summary=broadside_fire_summary(firing_ship.name, broadside, target_ship.name, hit_result),
        metadata={
            "firing_ship_id": firing_ship.id,
            "firing_ship_name": firing_ship.name,
            "target_ship_id": target_ship.id,
            "target_ship_name": target_ship.name,
            "broadside": request.broadside,
            "aim": aim.value,
            "pending": True,
            **hit_result.model_dump(mode="json"),
        },
    )

    # Update game state
    game.event_log.append(event)

    # Update game in store
    _save_change(game, dice)

    return FireBroadsideResponse(state=game, events=[event])


class CombatPreviewResponse(BroadsideTable):
    """The Hit Table a broadside would roll on, without firing it."""


@router.get("/{game_id}/turns/{turn}/combat/preview", response_model=CombatPreviewResponse)
async def preview_broadside(
    game_id: str,
    turn: int,
    ship_id: str = Query(description="ID of the ship firing"),
    broadside: str = Query(description="Which broadside (L or R)", pattern="^(L|R)$"),
    target_ship_id: str = Query(description="ID of the target ship"),
) -> CombatPreviewResponse:
    """Give the range, guns, rake, Initial Broadside and Hit Table of a broadside.

    Uses the same checks and engine code as fire, but rolls no die and changes
    nothing: the broadside stays loaded and keeps its Initial Broadside. Aim does
    not change the table, so of fire's refusals only the reach refusal applies.

    Raises:
        HTTPException: The 404s and 400s that fire gives for the same broadside
    """
    _, firing_ship, broadside_enum, target_ship = _check_fire(
        game_id, turn, ship_id, broadside, target_ship_id
    )
    refusal = reach_refusal(firing_ship, target_ship, broadside_enum)
    if refusal is not None:
        raise HTTPException(status_code=400, detail=refusal)

    table = broadside_table(firing_ship, target_ship, broadside_enum, HitTables())
    return CombatPreviewResponse(**table.model_dump())


class CombatDoneRequest(BaseModel):
    """Request to end a side's firing for this combat phase."""

    side: str = Field(description="Player side (P1 or P2)", pattern="^(P1|P2)$")


class CombatDoneResponse(BaseModel):
    """Response after a side is done firing."""

    state: Game = Field(description="Updated game state")
    events: list[EventLogEntry] = Field(
        description="End-of-combat events when both sides are done, else empty"
    )


@router.post("/{game_id}/turns/{turn}/combat/done", response_model=CombatDoneResponse)
async def combat_done(game_id: str, turn: int, request: CombatDoneRequest) -> CombatDoneResponse:
    """Mark a side done firing; when both sides are done, end combat.

    Ending combat applies the pending damage, reloads, checks victory and moves to
    RELOAD. Marking a side done twice is accepted and changes nothing.

    Raises:
        HTTPException: 404 for an unknown game; 400 for a turn mismatch or a
            phase other than COMBAT
    """
    store = get_game_store()
    game = store.get_game(game_id)

    if game is None:
        raise HTTPException(status_code=404, detail=f"Game '{game_id}' not found")

    if turn != game.turn_number:
        raise HTTPException(
            status_code=400,
            detail=f"Turn mismatch: expected {game.turn_number}, got {turn}",
        )

    if game.phase != GamePhase.COMBAT:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot finish firing in phase {game.phase.value}",
        )

    if game.combat_done[request.side]:
        return CombatDoneResponse(state=game, events=[])

    game.combat_done[request.side] = True
    events = _end_combat(game, turn) if all(game.combat_done.values()) else []

    _save_change(game)

    return CombatDoneResponse(state=game, events=events)


class BroadsideArcRequest(BaseModel):
    """Request for broadside arc and targeting information."""

    ship_id: str = Field(description="ID of the ship to get arc for")
    broadside: str = Field(description="Which broadside (L or R)", pattern="^(L|R)$")


class BroadsideArcResponse(BaseModel):
    """Response with broadside arc hexes and valid targets."""

    arc_hexes: list[tuple[int, int]] = Field(
        description="List of [col, row] hex coordinates in the broadside arc"
    )
    ships_in_arc: list[str] = Field(description="IDs of all ships with any part in arc")
    valid_targets: list[str] = Field(
        description="IDs of ships that can be legally targeted (closest enemies)"
    )
    raking_targets: list[str] = Field(
        description="IDs of valid targets that this broadside would rake"
    )
    closest_distance: int | None = Field(
        description="Distance to closest enemy, if any (for UI display)"
    )


@router.get(
    "/{game_id}/ships/{ship_id}/broadside/{broadside}/arc",
    response_model=BroadsideArcResponse,
)
async def get_broadside_arc_info(
    game_id: str, ship_id: str, broadside: str
) -> BroadsideArcResponse:
    """Get broadside arc hexes and valid target information.

    This endpoint provides visualization data for the UI to show:
    - Which hexes are in the broadside's firing arc
    - Which ships are in the arc
    - Which ships can be legally targeted (closest-target rule)

    Args:
        game_id: The game identifier
        ship_id: The ship whose broadside arc to calculate
        broadside: Which broadside (L or R)

    Returns:
        Arc hexes, ships in arc, and valid targets

    Raises:
        HTTPException: If game or ship not found, or invalid broadside
    """
    store = get_game_store()
    game = store.get_game(game_id)

    if game is None:
        raise HTTPException(status_code=404, detail=f"Game '{game_id}' not found")

    # Get ship
    try:
        ship = game.get_ship(ship_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=f"Ship '{ship_id}' not found") from e

    # Parse broadside
    if broadside not in ("L", "R"):
        raise HTTPException(status_code=400, detail="Broadside must be 'L' or 'R'")

    broadside_enum = Broadside.L if broadside == "L" else Broadside.R

    # Get arc hexes
    arc_hexes_set = get_broadside_arc_hexes(
        ship, broadside_enum, max_range=10, map_width=game.map_width, map_height=game.map_height
    )
    arc_hexes_list: list[tuple[int, int]] = [
        (hex_coord.col, hex_coord.row) for hex_coord in arc_hexes_set
    ]

    # Get ships in arc; an escaped ship has left the battle and is not in any arc
    all_ships = [other for other in game.ships.values() if not other.escaped]
    ships_in_arc_info = get_ships_in_arc(
        ship,
        all_ships,
        broadside_enum,
        max_range=10,
        map_width=game.map_width,
        map_height=game.map_height,
    )
    ships_in_arc_ids = [target_info.ship.id for target_info in ships_in_arc_info]

    # Get valid targets (enforcing closest-target rule)
    valid_targets_ships = get_all_valid_targets(
        ship,
        all_ships,
        broadside_enum,
        max_range=10,
        map_width=game.map_width,
        map_height=game.map_height,
    )
    # Drop targets that no gun of the broadside can reach (carronades beyond range 2)
    reachable_targets = [
        target for target in valid_targets_ships if can_reach(ship, target, broadside_enum)
    ]
    valid_target_ids = [target.id for target in reachable_targets]
    raking_target_ids = [target.id for target in reachable_targets if is_rake(ship, target)]

    # Calculate closest distance for display
    closest_distance = None
    if ships_in_arc_info:
        # Only consider active enemies for closest distance
        enemy_distances = [
            target_info.distance
            for target_info in ships_in_arc_info
            if target_info.ship.side != ship.side and target_info.ship.in_battle
        ]
        if enemy_distances:
            closest_distance = min(enemy_distances)

    return BroadsideArcResponse(
        arc_hexes=arc_hexes_list,
        ships_in_arc=ships_in_arc_ids,
        valid_targets=valid_target_ids,
        raking_targets=raking_target_ids,
        closest_distance=closest_distance,
    )


class ResolveReloadResponse(BaseModel):
    """Response after resolving reload phase."""

    state: Game = Field(description="Updated game state with reloaded broadsides")
    events: list[EventLogEntry] = Field(description="Reload event log entries")


@router.post("/{game_id}/turns/{turn}/resolve/reload", response_model=ResolveReloadResponse)
async def resolve_reload(game_id: str, turn: int) -> ResolveReloadResponse:
    """End combat; kept for compatibility with combat/done.

    Refused unless both sides are done firing. It then ends combat as combat/done
    does: applies the pending damage, reloads all empty broadsides on ships that
    have not struck (logging an event for each ship that reloaded something),
    checks victory and transitions to RELOAD.

    Args:
        game_id: The game identifier
        turn: The turn number

    Returns:
        Updated game state with reloaded broadsides and reload events

    Raises:
        HTTPException: If game not found, turn mismatch, or invalid phase
    """
    store = get_game_store()
    game = store.get_game(game_id)

    if game is None:
        raise HTTPException(status_code=404, detail=f"Game '{game_id}' not found")

    # Validate turn number
    if turn != game.turn_number:
        raise HTTPException(
            status_code=400,
            detail=f"Turn mismatch: expected {game.turn_number}, got {turn}",
        )

    # Validate phase - reload can be called from COMBAT phase
    if game.phase != GamePhase.COMBAT:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot reload in phase {game.phase.value}",
        )

    if not all(game.combat_done.values()):
        raise HTTPException(status_code=400, detail="Both sides must be done firing")

    reload_events = _end_combat(game, turn)

    # Update game in store
    _save_change(game)

    return ResolveReloadResponse(state=game, events=reload_events)


class AdvanceTurnResponse(BaseModel):
    """Response after advancing to the next turn."""

    state: Game = Field(description="Updated game state in planning phase for new turn")


@router.post("/{game_id}/turns/{turn}/advance", response_model=AdvanceTurnResponse)
async def advance_turn(game_id: str, turn: int) -> AdvanceTurnResponse:
    """Advance to the next turn.

    This endpoint implements turn advancement:
    1. Validates that the current turn is complete (in RELOAD phase)
    2. Increments the turn number
    3. Clears orders and the unfouling and combat state for both players
    4. Transitions to UNFOULING phase when a fouled pair exists, else PLANNING
    5. Returns updated game state ready for next turn

    Args:
        game_id: The game identifier
        turn: The current turn number to advance from

    Returns:
        Updated game state in planning phase for new turn

    Raises:
        HTTPException: If game not found, turn mismatch, or invalid phase
    """
    store = get_game_store()
    game = store.get_game(game_id)

    if game is None:
        raise HTTPException(status_code=404, detail=f"Game '{game_id}' not found")

    # Validate turn number
    if turn != game.turn_number:
        raise HTTPException(
            status_code=400,
            detail=f"Turn mismatch: expected {game.turn_number}, got {turn}",
        )

    # Validate phase - can only advance from RELOAD phase
    if game.phase != GamePhase.RELOAD:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot advance turn from phase {game.phase.value}, must be in RELOAD phase",
        )

    # Check if game has ended
    if game.game_ended:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot advance turn: game has ended (winner: {game.winner or 'draw'})",
        )

    # Increment turn number
    game.turn_number += 1

    # Clear orders and the unfouling state for next turn
    game.p1_orders = None
    game.p2_orders = None
    game.unfouling_done = {"P1": False, "P2": False}
    game.unfouling_attempts = []
    game.combat_done = {"P1": False, "P2": False}
    game.pending_broadsides = []
    auto_submit_struck_sides(game)

    if any(ship.fouled for ship in game.ships.values()):
        game.phase = GamePhase.UNFOULING
        # A side with no fouled ship still in the battle has nothing to unfoul
        for side in ("P1", "P2"):
            game.unfouling_done[side] = not any(
                ship.fouled and ship.in_battle for ship in game.get_ships_by_side(side)
            )
        _end_unfouling_if_finished(game)
    else:
        game.phase = GamePhase.PLANNING

    # Update game in store
    _save_change(game)

    return AdvanceTurnResponse(state=game)


def _end_unfouling_if_finished(game: Game) -> None:
    """Move to PLANNING when no fouled pair is left or both sides are done unfouling."""
    no_pairs = not any(ship.fouled for ship in game.ships.values())
    if no_pairs or all(game.unfouling_done.values()):
        game.phase = GamePhase.PLANNING
        auto_submit_struck_sides(game)


def _get_unfouling_game(game_id: str, turn: int) -> Game:
    """Get a game that is in the UNFOULING phase of the given turn, or raise."""
    game = get_game_store().get_game(game_id)

    if game is None:
        raise HTTPException(status_code=404, detail=f"Game '{game_id}' not found")

    if turn != game.turn_number:
        raise HTTPException(
            status_code=400,
            detail=f"Turn mismatch: expected {game.turn_number}, got {turn}",
        )

    if game.phase != GamePhase.UNFOULING:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot unfoul in phase {game.phase.value}",
        )

    return game


class UnfoulingAttemptRequest(BaseModel):
    """Request for one ship to try to unfoul from a partner."""

    ship_id: str = Field(description="ID of the ship that attempts")
    partner_ship_id: str = Field(description="ID of the ship it is fouled with")
    cut_rigging: bool = Field(default=False, description="Cut a rigging box for +1")


class UnfoulingAttemptResponse(BaseModel):
    """Response after an unfouling attempt."""

    state: Game = Field(description="Updated game state")
    events: list[EventLogEntry] = Field(description="Unfouling event log entries")


@router.post("/{game_id}/turns/{turn}/unfouling/attempt", response_model=UnfoulingAttemptResponse)
async def attempt_unfouling(
    game_id: str, turn: int, request: UnfoulingAttemptRequest
) -> UnfoulingAttemptResponse:
    """Roll on the Unfouling Table for a ship of a fouled pair.

    Each ship may attempt once per partner per turn, and cut at most one rigging
    box per turn for +1. Every check runs before anything changes. When no fouled
    pair is left, the game moves to PLANNING.

    Raises:
        HTTPException: 404 for an unknown game or ship; 400 when the attempt is
            not allowed
    """
    game = _get_unfouling_game(game_id, turn)

    for ship_id in (request.ship_id, request.partner_ship_id):
        if ship_id not in game.ships:
            raise HTTPException(status_code=404, detail=f"Ship '{ship_id}' not found")
    ship = game.ships[request.ship_id]
    partner = game.ships[request.partner_ship_id]

    def refuse(detail: str) -> HTTPException:
        return HTTPException(status_code=400, detail=detail)

    if partner.id not in ship.fouled_with:
        raise refuse(f"{ship.name} is not fouled with {partner.name}")
    if ship.fouled_with[partner.id] >= turn:
        raise refuse(f"{ship.name} and {partner.name} fouled this turn")
    if ship.struck:
        raise refuse(f"{ship.name} has struck")
    if ship.escaped:
        raise refuse(f"{ship.name} has left the battle")
    if game.unfouling_done[ship.side.value]:
        raise refuse(f"{ship.side.value} is done unfouling")
    attempts = game.unfouling_attempts
    if any(a.ship_id == ship.id and a.partner_ship_id == partner.id for a in attempts):
        raise refuse(f"{ship.name} has already tried to unfoul from {partner.name} this turn")
    if request.cut_rigging:
        if any(a.ship_id == ship.id and a.cut_rigging for a in attempts):
            raise refuse(f"{ship.name} has already cut rigging this turn")
        if ship.rigging < 1:
            raise refuse(f"{ship.name} has no rigging to cut")

    if request.cut_rigging:
        ship.rigging -= 1

    dice = _dice(game)
    result = roll_unfouling(ship.id, partner.id, request.cut_rigging, game.ships, dice, turn)
    game.ships = apply_unfouling(game.ships, result)
    game.unfouling_attempts.append(
        UnfoulingAttempt(
            ship_id=ship.id, partner_ship_id=partner.id, cut_rigging=request.cut_rigging
        )
    )
    game.event_log.extend(result.events)
    _end_unfouling_if_finished(game)

    _save_change(game, dice)

    return UnfoulingAttemptResponse(state=game, events=result.events)


class UnfoulingDoneRequest(BaseModel):
    """Request to end a side's unfouling for this turn."""

    side: str = Field(description="Player side (P1 or P2)", pattern="^(P1|P2)$")


class UnfoulingDoneResponse(BaseModel):
    """Response after a side is done unfouling."""

    state: Game = Field(description="Updated game state")


@router.post("/{game_id}/turns/{turn}/unfouling/done", response_model=UnfoulingDoneResponse)
async def unfouling_done(
    game_id: str, turn: int, request: UnfoulingDoneRequest
) -> UnfoulingDoneResponse:
    """Mark a side done unfouling; when both sides are done, move to PLANNING.

    Marking a side done twice is accepted and changes nothing.

    Raises:
        HTTPException: 404 for an unknown game; 400 for a turn mismatch or a
            phase other than UNFOULING
    """
    game = _get_unfouling_game(game_id, turn)

    if game.unfouling_done[request.side]:
        return UnfoulingDoneResponse(state=game)

    game.unfouling_done[request.side] = True
    _end_unfouling_if_finished(game)

    _save_change(game)

    return UnfoulingDoneResponse(state=game)

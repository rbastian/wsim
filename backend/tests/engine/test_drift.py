"""Tests for drift system."""

from wsim_core.engine.arc import offset_to_cube
from wsim_core.engine.drift import (
    apply_drift,
    check_and_apply_drift,
    get_downwind_direction,
    update_drift_tracking,
)
from wsim_core.engine.fouling import fouled_groups
from wsim_core.engine.movement_executor import calculate_stern_from_bow, get_adjacent_hex
from wsim_core.models.common import Facing, LoadState, Side, WindDirection
from wsim_core.models.hex import HexCoord
from wsim_core.models.ship import Ship


def create_test_ship(
    ship_id: str = "test_ship_1",
    name: str = "Test Ship",
    bow: tuple[int, int] = (10, 10),
    facing: Facing = Facing.N,
    turns_without_bow_advance: int = 0,
) -> Ship:
    """Create a test ship with default values."""
    return Ship(
        id=ship_id,
        name=name,
        side=Side.P1,
        bow_hex=HexCoord(col=bow[0], row=bow[1]),
        stern_hex=HexCoord(col=bow[0], row=bow[1] + 1),  # Simplified stern calc
        facing=facing,
        battle_sail_speed=4,
        guns_L=10,
        guns_R=10,
        hull=12,
        rigging=10,
        crew=10,
        marines=2,
        load_L=LoadState.ROUNDSHOT,
        load_R=LoadState.ROUNDSHOT,
        turns_without_bow_advance=turns_without_bow_advance,
    )


# Test downwind direction calculation


def test_get_downwind_direction_north():
    """Wind from North blows South."""
    assert get_downwind_direction(WindDirection.N) == WindDirection.S


def test_get_downwind_direction_south():
    """Wind from South blows North."""
    assert get_downwind_direction(WindDirection.S) == WindDirection.N


def test_get_downwind_direction_all_six_directions():
    """Each of the six winds blows toward its opposite hex direction."""
    expected = {
        WindDirection.N: WindDirection.S,
        WindDirection.NE: WindDirection.SW,
        WindDirection.SE: WindDirection.NW,
        WindDirection.S: WindDirection.N,
        WindDirection.SW: WindDirection.NE,
        WindDirection.NW: WindDirection.SE,
    }

    for wind, expected_downwind in expected.items():
        assert get_downwind_direction(wind) == expected_downwind


# Test drift tracking updates


def test_update_drift_tracking_no_advance_increments():
    """Ship that doesn't advance bow increments counter."""
    ship = create_test_ship(turns_without_bow_advance=0)
    ships = {"ship1": ship}
    movement_result = {"ship1": False}  # Did not advance

    updated_ships = update_drift_tracking(ships, movement_result)

    assert updated_ships["ship1"].turns_without_bow_advance == 1


def test_update_drift_tracking_advance_resets():
    """Ship that advances bow resets counter to 0."""
    ship = create_test_ship(turns_without_bow_advance=2)
    ships = {"ship1": ship}
    movement_result = {"ship1": True}  # Advanced

    updated_ships = update_drift_tracking(ships, movement_result)

    assert updated_ships["ship1"].turns_without_bow_advance == 0


def test_update_drift_tracking_increments_from_previous():
    """Counter increments from previous value."""
    ship = create_test_ship(turns_without_bow_advance=1)
    ships = {"ship1": ship}
    movement_result = {"ship1": False}

    updated_ships = update_drift_tracking(ships, movement_result)

    assert updated_ships["ship1"].turns_without_bow_advance == 2


def test_update_drift_tracking_multiple_ships():
    """Track drift for multiple ships independently."""
    ship1 = create_test_ship(ship_id="ship1", turns_without_bow_advance=0)
    ship2 = create_test_ship(ship_id="ship2", turns_without_bow_advance=1)
    ships = {"ship1": ship1, "ship2": ship2}
    movement_result = {"ship1": True, "ship2": False}  # ship1 advances, ship2 doesn't

    updated_ships = update_drift_tracking(ships, movement_result)

    assert updated_ships["ship1"].turns_without_bow_advance == 0
    assert updated_ships["ship2"].turns_without_bow_advance == 2


def test_update_drift_tracking_missing_ship_treats_as_no_advance():
    """Ship not in movement_result is treated as no advance."""
    ship = create_test_ship(turns_without_bow_advance=0)
    ships = {"ship1": ship}
    movement_result = {}  # Empty

    updated_ships = update_drift_tracking(ships, movement_result)

    assert updated_ships["ship1"].turns_without_bow_advance == 1


# Test drift application


def test_apply_drift_no_drift_needed():
    """Ships with counter < 2 don't drift."""
    ship = create_test_ship(turns_without_bow_advance=1)
    ships = {"ship1": ship}

    updated_ships, result = apply_drift(ships, WindDirection.N, 25, 20, 1)

    assert updated_ships["ship1"].bow_hex == ship.bow_hex
    assert updated_ships["ship1"].stern_hex == ship.stern_hex
    assert len(result.drifted_ships) == 0
    assert len(result.events) == 0


def test_apply_drift_triggers_at_two_turns():
    """Ship drifts when counter >= 2."""
    ship = create_test_ship(bow=(10, 10), facing=Facing.N, turns_without_bow_advance=2)
    ships = {"ship1": ship}

    updated_ships, result = apply_drift(ships, WindDirection.N, 25, 20, 1)

    # Wind from N blows S, so ship drifts south
    assert updated_ships["ship1"].bow_hex.row > ship.bow_hex.row
    assert len(result.drifted_ships) == 1
    assert "ship1" in result.drifted_ships
    assert len(result.events) == 1
    assert result.events[0].event_type == "drift"


def test_apply_drift_resets_counter():
    """Drift resets turns_without_bow_advance to 0."""
    ship = create_test_ship(turns_without_bow_advance=3)
    ships = {"ship1": ship}

    updated_ships, result = apply_drift(ships, WindDirection.N, 25, 20, 1)

    assert updated_ships["ship1"].turns_without_bow_advance == 0


def test_apply_drift_moves_bow_and_stern():
    """Both bow and stern move when drifting."""
    ship = create_test_ship(bow=(10, 10), facing=Facing.SE, turns_without_bow_advance=2)
    # Manually set stern for this test
    ship = ship.model_copy(update={"stern_hex": HexCoord(col=9, row=9)})
    original_bow = ship.bow_hex
    original_stern = ship.stern_hex
    ships = {"ship1": ship}

    updated_ships, result = apply_drift(ships, WindDirection.NE, 25, 20, 1)

    # Wind from NE blows SW
    new_bow = updated_ships["ship1"].bow_hex
    new_stern = updated_ships["ship1"].stern_hex

    # Both should have moved west (col decreased)
    assert new_bow.col < original_bow.col
    assert new_stern.col < original_stern.col
    # Rows should be same (moving purely west in this case depends on col parity)
    # The exact row behavior depends on hex geometry


def test_apply_drift_wind_from_south():
    """Drift north when wind from south."""
    ship = create_test_ship(bow=(10, 10), facing=Facing.N, turns_without_bow_advance=2)
    ships = {"ship1": ship}

    updated_ships, result = apply_drift(ships, WindDirection.S, 25, 20, 1)

    # Wind from S blows N, so ship drifts north
    assert updated_ships["ship1"].bow_hex.row < ship.bow_hex.row


def test_apply_drift_out_of_bounds_north():
    """Ship at north edge drifting north drifts off the map and escapes."""
    ship = create_test_ship(bow=(10, 0), facing=Facing.N, turns_without_bow_advance=2)
    ship = ship.model_copy(update={"stern_hex": HexCoord(col=10, row=1)})
    ships = {"ship1": ship}

    updated_ships, result = apply_drift(ships, WindDirection.S, 25, 20, 1)

    # Drifts off the map: escaped where it was
    assert updated_ships["ship1"].escaped
    assert updated_ships["ship1"].bow_hex == ship.bow_hex
    assert len(result.drifted_ships) == 0
    assert len(result.events) == 1
    assert result.events[0].event_type == "ship_escaped"
    assert result.events[0].summary == "Test Ship drifts off the map and leaves the battle"


def test_apply_drift_out_of_bounds_south():
    """Ship at south edge drifting south drifts off the map and escapes."""
    ship = create_test_ship(bow=(10, 19), facing=Facing.N, turns_without_bow_advance=2)
    ship = ship.model_copy(update={"stern_hex": HexCoord(col=10, row=18)})
    ships = {"ship1": ship}

    updated_ships, result = apply_drift(ships, WindDirection.N, 25, 20, 1)

    # Drifts off the map: escaped where it was
    assert updated_ships["ship1"].escaped
    assert updated_ships["ship1"].bow_hex == ship.bow_hex
    assert len(result.drifted_ships) == 0
    assert len(result.events) == 1
    assert result.events[0].event_type == "ship_escaped"
    assert result.events[0].summary == "Test Ship drifts off the map and leaves the battle"


def test_apply_drift_multiple_ships():
    """Multiple ships can drift simultaneously."""
    ship1 = create_test_ship(ship_id="ship1", bow=(10, 10), turns_without_bow_advance=2)
    ship2 = create_test_ship(ship_id="ship2", bow=(15, 10), turns_without_bow_advance=3)
    ship3 = create_test_ship(ship_id="ship3", bow=(12, 10), turns_without_bow_advance=1)
    ships = {"ship1": ship1, "ship2": ship2, "ship3": ship3}

    updated_ships, result = apply_drift(ships, WindDirection.N, 25, 20, 1)

    # ship1 and ship2 should drift, ship3 should not
    assert len(result.drifted_ships) == 2
    assert "ship1" in result.drifted_ships
    assert "ship2" in result.drifted_ships
    assert "ship3" not in result.drifted_ships
    assert len(result.events) == 2


def test_apply_drift_event_includes_metadata():
    """Drift event includes full metadata."""
    ship = create_test_ship(
        ship_id="ship1", name="HMS Test", bow=(10, 10), turns_without_bow_advance=2
    )
    ships = {"ship1": ship}

    updated_ships, result = apply_drift(ships, WindDirection.N, 25, 20, 5)

    event = result.events[0]
    assert event.turn_number == 5
    assert event.phase == "movement"
    assert event.event_type == "drift"
    assert "ship1" in event.metadata["ship_id"]
    assert "HMS Test" in event.metadata["ship_name"]
    assert event.metadata["wind_direction"] == "N"
    assert event.metadata["drift_direction"] == "S"
    assert event.metadata["turns_without_advance"] == 2


# Test combined check_and_apply_drift function


def test_check_and_apply_drift_integration():
    """Full integration: update tracking and apply drift."""
    ship = create_test_ship(turns_without_bow_advance=1)
    ships = {"ship1": ship}
    movement_result = {"ship1": False}  # No advance

    # After this call, counter should be 2 and drift should apply
    updated_ships, result = check_and_apply_drift(
        ships, movement_result, WindDirection.N, 25, 20, 1
    )

    # Ship should have drifted (counter went 1->2 and triggered drift)
    assert len(result.drifted_ships) == 1
    assert updated_ships["ship1"].turns_without_bow_advance == 0  # Reset after drift
    assert len(result.events) == 1


def test_check_and_apply_drift_no_drift_after_reset():
    """Ship that advances doesn't drift even if counter was high."""
    ship = create_test_ship(turns_without_bow_advance=2)
    ships = {"ship1": ship}
    movement_result = {"ship1": True}  # Advanced

    updated_ships, result = check_and_apply_drift(
        ships, movement_result, WindDirection.N, 25, 20, 1
    )

    # Counter resets, no drift
    assert updated_ships["ship1"].turns_without_bow_advance == 0
    assert len(result.drifted_ships) == 0
    assert len(result.events) == 0


def test_check_and_apply_drift_sequence():
    """Simulate multiple turns of drift tracking."""
    ship = create_test_ship(turns_without_bow_advance=0)
    ships = {"ship1": ship}

    # Turn 1: no advance
    ships, result = check_and_apply_drift(ships, {"ship1": False}, WindDirection.N, 25, 20, 1)
    assert ships["ship1"].turns_without_bow_advance == 1
    assert len(result.drifted_ships) == 0

    # Turn 2: no advance (should drift now)
    ships, result = check_and_apply_drift(ships, {"ship1": False}, WindDirection.N, 25, 20, 2)
    assert ships["ship1"].turns_without_bow_advance == 0  # Reset
    assert len(result.drifted_ships) == 1

    # Turn 3: no advance again (counter at 1)
    ships, result = check_and_apply_drift(ships, {"ship1": False}, WindDirection.N, 25, 20, 3)
    assert ships["ship1"].turns_without_bow_advance == 1
    assert len(result.drifted_ships) == 0

    # Turn 4: no advance (should drift again)
    ships, result = check_and_apply_drift(ships, {"ship1": False}, WindDirection.N, 25, 20, 4)
    assert ships["ship1"].turns_without_bow_advance == 0
    assert len(result.drifted_ships) == 1


def test_check_and_apply_drift_preserves_other_ship_attributes():
    """Drift operations don't modify other ship attributes."""
    ship = create_test_ship(turns_without_bow_advance=1)
    original_hull = ship.hull
    original_crew = ship.crew
    original_facing = ship.facing
    ships = {"ship1": ship}

    updated_ships, result = check_and_apply_drift(
        ships, {"ship1": False}, WindDirection.N, 25, 20, 1
    )

    assert updated_ships["ship1"].hull == original_hull
    assert updated_ships["ship1"].crew == original_crew
    assert updated_ships["ship1"].facing == original_facing


# Drift into another ship (wsim-pgv.1)


def ship_at(ship_id: str, bow: HexCoord, facing: Facing, turns: int = 0) -> Ship:
    """Create a ship with its stern placed behind the bow on the ship's axis."""
    ship = create_test_ship(ship_id=ship_id, name=f"HMS {ship_id}", turns_without_bow_advance=turns)
    return ship.model_copy(
        update={
            "bow_hex": bow,
            "stern_hex": calculate_stern_from_bow(bow, facing),
            "facing": facing,
        }
    )


def test_apply_drift_blocked_by_ship_in_downwind_hex():
    """A ship whose drift would enter another ship's hex stays and keeps its counter."""
    drifter = ship_at("drifter", HexCoord(col=10, row=10), Facing.N, turns=2)
    # Wind from SW blows NE: the drifter's bow would enter the blocker's bow hex.
    blocker_bow = get_adjacent_hex(drifter.bow_hex, Facing.NE)
    blocker = ship_at("blocker", blocker_bow, Facing.N)
    ships = {"drifter": drifter, "blocker": blocker}

    updated_ships, result = apply_drift(ships, WindDirection.SW, 25, 20, 3)

    assert updated_ships["drifter"] == drifter
    assert updated_ships["blocker"] == blocker
    assert result.drifted_ships == {}
    assert len(result.events) == 1
    event = result.events[0]
    assert event.event_type == "drift_blocked"
    assert event.metadata["reason"] == "occupied"
    assert event.metadata["ship_id"] == "drifter"
    assert event.metadata["blocking_ship_ids"] == ["blocker"]
    assert "HMS drifter" in event.summary
    assert "HMS blocker" in event.summary


def test_apply_drift_blocked_ship_tries_again_next_turn():
    """The counter is not reset, so the ship drifts once the hex is clear."""
    drifter = ship_at("drifter", HexCoord(col=10, row=10), Facing.N, turns=2)
    blocker = ship_at("blocker", get_adjacent_hex(drifter.bow_hex, Facing.NE), Facing.N)

    ships, _ = check_and_apply_drift(
        {"drifter": drifter, "blocker": blocker},
        {"drifter": False, "blocker": False},
        WindDirection.SW,
        25,
        20,
        3,
    )
    assert ships["drifter"].bow_hex == drifter.bow_hex
    assert ships["drifter"].turns_without_bow_advance == 3

    # The blocker sails away; the drifter drifts on the next turn.
    ships["blocker"] = ship_at("blocker", HexCoord(col=20, row=5), Facing.N)
    ships, result = check_and_apply_drift(ships, {"blocker": True}, WindDirection.SW, 25, 20, 4)
    assert "drifter" in result.drifted_ships
    assert ships["drifter"].bow_hex == get_adjacent_hex(drifter.bow_hex, Facing.NE)
    assert ships["drifter"].turns_without_bow_advance == 0


def test_apply_drift_blocked_by_hex_a_drifting_ship_leaves():
    """A hex another ship holds after movement blocks drift, even if that ship drifts out."""
    trailer = ship_at("trailer", HexCoord(col=10, row=10), Facing.N, turns=2)
    leader = ship_at("leader", get_adjacent_hex(trailer.bow_hex, Facing.NE), Facing.N, turns=2)
    ships = {"leader": leader, "trailer": trailer}

    updated_ships, result = apply_drift(ships, WindDirection.SW, 25, 20, 3)

    assert set(result.drifted_ships) == {"leader"}
    assert updated_ships["trailer"] == trailer
    blocked = next(e for e in result.events if e.event_type == "drift_blocked")
    assert blocked.metadata["ship_id"] == "trailer"
    assert blocked.metadata["reason"] == "occupied"


def test_apply_drift_blocked_when_two_drifting_ships_enter_one_hex():
    """Two drifting ships whose drift enters the same hex both stay."""
    # Drift moves every ship by the same vector, so two ships on their own axes
    # cannot enter one hex. A ship with its stern off its axis can, and shows
    # that the check covers hexes that other drifting ships enter.
    a = ship_at("a", HexCoord(col=10, row=10), Facing.N, turns=2)
    b = ship_at("b", HexCoord(col=10, row=12), Facing.S, turns=2).model_copy(
        update={"stern_hex": HexCoord(col=20, row=15)}
    )
    a_new_bow = get_adjacent_hex(a.bow_hex, Facing.NE)
    b_new_bow = get_adjacent_hex(b.bow_hex, Facing.NE)
    shared = {a_new_bow, calculate_stern_from_bow(a_new_bow, Facing.N)} & {
        b_new_bow,
        calculate_stern_from_bow(b_new_bow, Facing.S),
    }
    assert shared == {HexCoord(col=11, row=10)}

    updated_ships, result = apply_drift({"a": a, "b": b}, WindDirection.SW, 25, 20, 3)

    assert result.drifted_ships == {}
    assert updated_ships == {"a": a, "b": b}
    assert [e.metadata["reason"] for e in result.events] == ["occupied", "occupied"]


# Fouled groups drift together


def fouled_ship(
    ship_id: str, bow: tuple[int, int], fouled_with: dict[str, int], counter: int = 2
) -> Ship:
    """A ship facing N with its stern on the axis, fouled with the given ships."""
    bow_hex = HexCoord(col=bow[0], row=bow[1])
    return create_test_ship(
        ship_id=ship_id, name=ship_id.upper(), bow=bow, turns_without_bow_advance=counter
    ).model_copy(
        update={
            "stern_hex": calculate_stern_from_bow(bow_hex, Facing.N),
            "fouled_with": fouled_with,
        }
    )


def fouled_pair(counter_a: int = 2, counter_b: int = 2) -> dict[str, Ship]:
    """A fouled pair; with wind from SW, b lies directly downwind (NE) of a."""
    return {
        "a": fouled_ship("a", (10, 10), {"b": 1}, counter_a),
        "b": fouled_ship("b", (11, 9), {"a": 1}, counter_b),
    }


def cube_offset(before: Ship, after: Ship) -> tuple[int, ...]:
    old, new = offset_to_cube(before.bow_hex), offset_to_cube(after.bow_hex)
    return tuple(n - o for o, n in zip(old, new, strict=True))


def test_fouled_pair_drifts_together_through_its_own_hexes():
    """A partner downwind does not block its group; both move by one offset."""
    ships = fouled_pair()

    updated, result = apply_drift(ships, WindDirection.SW, 30, 20, 3)

    assert [e.event_type for e in result.events] == ["drift", "drift"]
    assert updated["a"].bow_hex == ships["b"].bow_hex
    assert updated["a"].stern_hex == ships["b"].stern_hex
    assert updated["b"].bow_hex == HexCoord(col=12, row=9)
    assert updated["b"].stern_hex == HexCoord(col=12, row=10)
    assert cube_offset(ships["a"], updated["a"]) == cube_offset(ships["b"], updated["b"])
    for ship_id in ("a", "b"):
        assert updated[ship_id].facing == ships[ship_id].facing
        assert updated[ship_id].turns_without_bow_advance == 0


def test_whole_group_drifts_when_one_ship_is_due():
    ships = fouled_pair(counter_a=2, counter_b=1)

    updated, result = apply_drift(ships, WindDirection.SW, 30, 20, 3)

    assert sorted(result.drifted_ships) == ["a", "b"]
    assert updated["b"].bow_hex == HexCoord(col=12, row=9)
    assert updated["a"].turns_without_bow_advance == 0
    assert updated["b"].turns_without_bow_advance == 0


def test_group_blocked_by_other_ship_keeps_counters():
    ships = fouled_pair(counter_a=2, counter_b=1)
    ships["c"] = create_test_ship(ship_id="c", name="C", bow=(12, 8)).model_copy(
        update={"stern_hex": HexCoord(col=12, row=9)}
    )

    updated, result = apply_drift(ships, WindDirection.SW, 30, 20, 3)

    blocked = [e for e in result.events if e.event_type == "drift_blocked"]
    assert [e.metadata["ship_id"] for e in blocked] == ["a", "b"]
    for event in blocked:
        assert event.metadata["reason"] == "occupied"
        assert event.metadata["blocking_ship_ids"] == ["c"]
    assert result.drifted_ships == {}
    assert updated["a"] == ships["a"]
    assert updated["b"] == ships["b"]
    assert updated["a"].turns_without_bow_advance == 2
    assert updated["b"].turns_without_bow_advance == 1


def test_fouled_group_drifting_off_the_map_escapes_together():
    ships = fouled_pair()

    # b's drift would put it in column 12, off a 12-column map; a stays on it.
    updated, result = apply_drift(ships, WindDirection.SW, 12, 20, 3)

    assert [e.event_type for e in result.events] == ["ship_escaped", "ship_escaped"]
    assert [e.summary for e in result.events] == [
        "A drifts off the map and leaves the battle",
        "B drifts off the map and leaves the battle",
    ]
    assert result.drifted_ships == {}
    for ship_id in ("a", "b"):
        assert updated[ship_id].escaped
        assert updated[ship_id].bow_hex == ships[ship_id].bow_hex


def test_escaped_group_drops_its_fouling_and_a_pair_left_on_the_map_keeps_it():
    # a and b drift off a 12-column map; c and d stay fouled on it and do not drift yet.
    ships = fouled_pair() | {
        "c": fouled_ship("c", (3, 10), {"d": 1}, counter=0),
        "d": fouled_ship("d", (5, 10), {"c": 1}, counter=0),
    }

    updated, _ = apply_drift(ships, WindDirection.SW, 12, 20, 3)

    for ship_id in ("a", "b"):
        assert updated[ship_id].escaped
        assert updated[ship_id].fouled_with == {}
        assert not updated[ship_id].fouled
    assert updated["c"].fouled_with == {"d": 1}
    assert updated["d"].fouled_with == {"c": 1}
    assert fouled_groups(updated) == [{"c", "d"}]


def test_escaped_ship_does_not_drift_and_frees_its_hexes():
    # "gone" escaped earlier where "c" would drift to; "c" drifts in, "gone" does not move.
    c = create_test_ship("c", "C", bow=(10, 10), turns_without_bow_advance=2)
    gone = create_test_ship("gone", "Gone", bow=(10, 8), turns_without_bow_advance=5)
    gone = gone.model_copy(update={"escaped": True})

    updated, result = apply_drift({"c": c, "gone": gone}, WindDirection.S, 25, 20, 4)

    assert [e.event_type for e in result.events] == ["drift"]
    assert updated["c"].bow_hex == HexCoord(col=10, row=9)
    assert updated["gone"] == gone


def test_newly_fouled_group_does_not_drift_and_restarts_its_counters():
    """A pair that fouled this turn skips drift, and its counters restart at 0."""
    ships = fouled_pair()
    ships["b"] = ships["b"].model_copy(update={"fouled_with": {"a": 1, "c": 3}})
    ships["c"] = fouled_ship("c", (20, 10), {"b": 3}, counter=1)

    updated, result = apply_drift(ships, WindDirection.SW, 30, 20, 3)

    assert result.events == []
    for ship_id in ("a", "b", "c"):
        assert updated[ship_id].bow_hex == ships[ship_id].bow_hex
    assert updated["a"].turns_without_bow_advance == 2
    assert updated["b"].turns_without_bow_advance == 0
    assert updated["c"].turns_without_bow_advance == 0


def test_check_and_apply_drift_restarts_newly_fouled_counter():
    ships = fouled_pair(counter_a=1, counter_b=1)
    for ship_id, other_id in (("a", "b"), ("b", "a")):
        ships[ship_id] = ships[ship_id].model_copy(update={"fouled_with": {other_id: 2}})

    updated, result = check_and_apply_drift(
        ships, {"a": False, "b": False}, WindDirection.SW, 30, 20, 2
    )

    assert result.events == []
    assert updated["a"].turns_without_bow_advance == 0
    assert updated["b"].turns_without_bow_advance == 0

"""Tests for combat resolution and hit tables."""

import pytest

from wsim_core.engine.arc import hex_distance, ship_range
from wsim_core.engine.combat import (
    HitTables,
    apply_pending_broadsides,
    apply_summed_damage,
    broadside_fire_summary,
    can_fire_broadside,
    get_legal_targets,
    gun_hit_broadside,
    guns_firing,
    resolve_broadside_fire,
)
from wsim_core.models.common import (
    AimPoint,
    Broadside,
    CrewQuality,
    Facing,
    GamePhase,
    LoadState,
    Side,
)
from wsim_core.models.game import HitResult, HitTableShift, PendingBroadside
from wsim_core.models.hex import HexCoord
from wsim_core.models.ship import Ship
from wsim_core.serialization.scenario_loader import calculate_stern_from_bow

from .fixed_rng import FixedRNG


@pytest.fixture
def firing_ship():
    """Create a test firing ship."""
    return Ship(
        id="test_firing",
        name="HMS Test",
        side=Side.P1,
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


@pytest.fixture
def target_ship():
    """Create a test target ship."""
    return Ship(
        id="test_target",
        name="FS Target",
        side=Side.P2,
        bow_hex=HexCoord(col=8, row=5),  # 3 hexes away
        stern_hex=HexCoord(col=8, row=6),
        facing=Facing.NW,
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


def enemy(bow: tuple[int, int], facing: Facing, **updates: object) -> Ship:
    """A P2 ship with its bow at the given hex and its stern behind it."""
    bow_hex = HexCoord(col=bow[0], row=bow[1])
    fields: dict = {
        "id": "enemy",
        "name": "Vengeur",
        "side": Side.P2,
        "bow_hex": bow_hex,
        "stern_hex": calculate_stern_from_bow(bow_hex, facing),
        "facing": facing,
        "battle_sail_speed": 4,
        "guns_L": 10,
        "guns_R": 10,
        "hull": 12,
        "rigging": 10,
        "crew": 10,
        "marines": 2,
        "load_L": LoadState.ROUNDSHOT,
        "load_R": LoadState.ROUNDSHOT,
    }
    fields.update(updates)
    return Ship(**fields)


# Targets in the firing ship's right arc (the firing ship's bow is at (5, 5), facing N).
# Facing N, the firing ship lies in the target's left arc: no rake.
AT_RANGE = {1: (6, 5), 2: (7, 5), 3: (8, 5)}
# Facing SW from (8, 5), the target points at the firing ship: a rake at range 3.
RAKED = ((8, 5), Facing.SW)


def fire(
    firing_ship: Ship, target: Ship, roll: int = 1, aim: AimPoint = AimPoint.HULL, rng=None
) -> HitResult:
    """Fire the right broadside at target, rolling the given die."""
    return resolve_broadside_fire(
        firing_ship=firing_ship,
        target_ship=target,
        broadside=Broadside.R,
        aim=aim,
        rng=rng or FixedRNG([roll]),
        hit_tables=HitTables(),
    )


class TestGunsFiring:
    """Guns firing: undamaged long guns, plus carronades at range 1 or 2."""

    def test_carronades_count_at_range_1_and_2_only(self, firing_ship):
        firing_ship.carronades_R = 4

        assert guns_firing(firing_ship, Broadside.R, 1) == 14
        assert guns_firing(firing_ship, Broadside.R, 2) == 14
        assert guns_firing(firing_ship, Broadside.R, 3) == 10
        assert guns_firing(firing_ship, Broadside.L, 1) == 10

    def test_guns_firing_picks_the_row(self, firing_ship):
        firing_ship.guns_R = 4
        assert fire(firing_ship, enemy(AT_RANGE[3], Facing.N)).base_table == 0
        firing_ship.guns_R = 3
        assert fire(firing_ship, enemy(AT_RANGE[3], Facing.N)).base_table == -1

    def test_carronades_move_the_row_at_range_2_but_not_3(self, firing_ship):
        firing_ship.guns_R = 9
        firing_ship.carronades_R = 4

        close = fire(firing_ship, enemy(AT_RANGE[2], Facing.N))
        far = fire(firing_ship, enemy(AT_RANGE[3], Facing.N))

        assert (close.range, close.guns_firing, close.base_table) == (2, 13, 2)
        assert (far.range, far.guns_firing, far.base_table) == (3, 9, 0)

    def test_carronade_only_broadside_fires_at_range_2(self, firing_ship):
        firing_ship.guns_R = 0
        firing_ship.carronades_R = 4

        result = fire(firing_ship, enemy(AT_RANGE[2], Facing.N), 2)

        assert (result.guns_firing, result.base_table, result.final_table) == (4, 1, 1)


class TestResolveBroadsideFire:
    """One die on the Hit Table from the HDT, crew quality and the Initial Broadside."""

    def test_hull_shot_rolls_one_die_on_the_hit_table(self, firing_ship):
        result = fire(firing_ship, enemy(AT_RANGE[3], Facing.N), 4)

        assert result.range == 3
        assert (result.guns_firing, result.rake, result.initial) == (10, False, False)
        assert (result.base_table, result.shifts, result.final_table) == (1, [], 1)
        assert result.die_roll == 4
        # Table 1, roll 4, hull: H-G
        hits = (result.hull_hits, result.rigging_hits, result.crew_hits, result.gun_hits)
        assert hits == (1, 0, 0, 1)

    def test_rigging_shot_reads_the_rigging_column(self, firing_ship):
        result = fire(firing_ship, enemy(AT_RANGE[3], Facing.N), 5, aim=AimPoint.RIGGING)

        # Table 1, roll 5, rigging: R-H
        assert (result.hull_hits, result.rigging_hits) == (1, 1)

    def test_rake_uses_the_raking_number(self, firing_ship):
        result = fire(firing_ship, enemy(*RAKED))

        assert (result.range, result.rake, result.base_table) == (3, True, 2)

    def test_target_broadside_on_is_not_a_rake(self, firing_ship):
        result = fire(firing_ship, enemy(AT_RANGE[3], Facing.N))

        assert (result.rake, result.base_table) == (False, 1)

    def test_initial_broadside_shift_on_the_first_firing_only(self, firing_ship):
        firing_ship.fired_R = False
        first = fire(firing_ship, enemy(AT_RANGE[3], Facing.N))
        firing_ship.fired_R = True
        later = fire(firing_ship, enemy(AT_RANGE[3], Facing.N))

        assert first.initial is True
        assert first.shifts == [HitTableShift(label="Initial broadside", value=1)]
        assert first.final_table == 2
        assert (later.initial, later.shifts, later.final_table) == (False, [], 1)

    def test_loaded_saved_ship_gets_no_initial_broadside(self, firing_ship):
        saved = firing_ship.model_dump(exclude={"fired_L", "fired_R"})
        loaded = Ship.model_validate(saved)

        assert (loaded.fired_L, loaded.fired_R) == (True, True)
        assert fire(loaded, enemy(AT_RANGE[3], Facing.N)).initial is False

    def test_initial_broadside_that_rakes_uses_the_plain_number(self, firing_ship):
        firing_ship.fired_R = False

        result = fire(firing_ship, enemy(*RAKED))

        assert (result.rake, result.initial, result.base_table) == (True, True, 1)
        assert result.final_table == 2

    def test_below_table_0_misses_without_a_roll(self, firing_ship):
        firing_ship.guns_R = 1

        rng = FixedRNG([6])

        result = fire(firing_ship, enemy(AT_RANGE[3], Facing.N), rng=rng)

        assert rng.calls == 0
        assert (result.base_table, result.final_table, result.die_roll) == (-1, None, None)
        hits = (result.hull_hits, result.rigging_hits, result.crew_hits, result.gun_hits)
        assert hits == (0, 0, 0, 0)

    def test_above_table_8_uses_table_8(self, firing_ship):
        firing_ship.guns_R = 25
        firing_ship.crew_quality = CrewQuality.ELITE
        firing_ship.fired_R = False

        result = fire(firing_ship, enemy(AT_RANGE[1], Facing.N), 2)

        assert result.base_table == 5
        assert result.shifts == [
            HitTableShift(label="Elite", value=3),
            HitTableShift(label="Initial broadside", value=2),
        ]
        assert result.final_table == 8
        # Table 8, roll 2, hull: 3H-G-C-R
        hits = (result.hull_hits, result.rigging_hits, result.crew_hits, result.gun_hits)
        assert hits == (3, 1, 1, 1)

    @pytest.mark.parametrize(
        ("quality", "shifts", "final_table"),
        [
            (CrewQuality.ELITE, [("Elite", 2)], 3),
            (CrewQuality.CRACK, [("Crack", 1)], 2),
            (CrewQuality.AVERAGE, [], 1),
            (CrewQuality.GREEN, [], 1),
            (CrewQuality.POOR, [("Poor", -1)], 0),
        ],
    )
    def test_crew_quality_shift_at_10_guns(self, firing_ship, quality, shifts, final_table):
        firing_ship.crew_quality = quality

        result = fire(firing_ship, enemy(AT_RANGE[3], Facing.N))

        assert result.shifts == [HitTableShift(label=label, value=v) for label, v in shifts]
        assert (result.base_table, result.final_table) == (1, final_table)

    def test_range_is_measured_ship_to_ship(self, firing_ship):
        # Bow to bow is 3 hexes; the target's stern is 2 hexes from the firing bow.
        target = enemy((7, 3), Facing.N)

        assert ship_range(firing_ship, target) == 2
        assert fire(firing_ship, target).range == 2


class TestGunHitBroadside:
    """Gun hits land on the target broadside facing the firing ship."""

    def test_broadside_whose_arc_holds_the_firing_ship(self, firing_ship):
        assert gun_hit_broadside(enemy(AT_RANGE[3], Facing.N), firing_ship) == Broadside.L
        assert gun_hit_broadside(enemy(AT_RANGE[3], Facing.S), firing_ship) == Broadside.R

    def test_outside_both_arcs_the_side_the_firing_ship_lies_on(self, firing_ship):
        assert gun_hit_broadside(enemy(*RAKED), firing_ship) == Broadside.R

    def test_dead_ahead_the_broadside_with_more_guns_left(self, firing_ship):
        # Facing S from (5, 2), the target points straight at the firing ship.
        assert gun_hit_broadside(enemy((5, 2), Facing.S), firing_ship) == Broadside.L
        more_right = enemy((5, 2), Facing.S, guns_L=4, guns_R=4, carronades_R=1)
        assert gun_hit_broadside(more_right, firing_ship) == Broadside.R

    def test_resolution_records_the_gun_broadside(self, firing_ship):
        assert fire(firing_ship, enemy(AT_RANGE[3], Facing.N), 4).gun_broadside == Broadside.L


def hit_result(**updates: object) -> HitResult:
    """A 10-gun broadside at range 3 that rolled 4 on Table 1: Hull -1, Guns -1."""
    fields: dict = {
        "guns_firing": 10,
        "range": 3,
        "rake": False,
        "initial": False,
        "base_table": 1,
        "shifts": [],
        "final_table": 1,
        "die_roll": 4,
        "hull_hits": 1,
        "rigging_hits": 0,
        "crew_hits": 0,
        "gun_hits": 1,
        "gun_broadside": Broadside.L,
    }
    fields.update(updates)
    return HitResult(**fields)


def summary(result: HitResult) -> str:
    return broadside_fire_summary("HMS Swift", Broadside.R, "Vengeur", result)


class TestBroadsideFireSummary:
    """The broadside_fire summary names the guns, range, Hit Table and what was rolled."""

    def test_hit(self):
        result = hit_result(
            shifts=[HitTableShift(label="Crack", value=1)],
            final_table=2,
            die_roll=5,
            hull_hits=1,
            rigging_hits=1,
            crew_hits=1,
            gun_hits=0,
        )
        assert summary(result) == (
            "HMS Swift fired R broadside at Vengeur: 10 guns at range 3, "
            "Table 2 (base 1, Crack +1), rolled 5: Hull -1, Rigging -1, Crew -1"
        )

    def test_rake(self):
        result = hit_result(rake=True, base_table=2, final_table=2, die_roll=4, crew_hits=1)
        assert summary(result) == (
            "HMS Swift fired R broadside at Vengeur: 10 guns at range 3, raking, "
            "Table 2 (base 2), rolled 4: Hull -1, Crew -1, Guns -1"
        )

    def test_initial_broadside(self):
        result = hit_result(
            initial=True,
            shifts=[
                HitTableShift(label="Crack", value=1),
                HitTableShift(label="Initial broadside", value=1),
            ],
            final_table=3,
        )
        assert summary(result) == (
            "HMS Swift fired R broadside at Vengeur: 10 guns at range 3, "
            "Table 3 (base 1, Crack +1, Initial broadside +1), rolled 4: Hull -1, Guns -1"
        )

    def test_capped_at_8(self):
        result = hit_result(
            guns_firing=25,
            range=1,
            initial=True,
            base_table=5,
            shifts=[
                HitTableShift(label="Elite", value=3),
                HitTableShift(label="Initial broadside", value=2),
            ],
            final_table=8,
            die_roll=2,
            hull_hits=3,
            rigging_hits=1,
            crew_hits=1,
            gun_hits=1,
        )
        assert summary(result) == (
            "HMS Swift fired R broadside at Vengeur: 25 guns at range 1, "
            "Table 8 (base 5, Elite +3, Initial broadside +2, capped at 8), "
            "rolled 2: Hull -3, Rigging -1, Crew -1, Guns -1"
        )

    def test_no_effect(self):
        result = hit_result(die_roll=1, hull_hits=0, gun_hits=0)
        assert summary(result) == (
            "HMS Swift fired R broadside at Vengeur: 10 guns at range 3, "
            "Table 1 (base 1), rolled 1: no effect"
        )

    def test_miss(self):
        result = hit_result(
            base_table=-1,
            shifts=[HitTableShift(label="Poor", value=-1)],
            final_table=None,
            die_roll=None,
            hull_hits=0,
            gun_hits=0,
        )
        assert summary(result) == (
            "HMS Swift fired R broadside at Vengeur: 10 guns at range 3, "
            "Table -2 (base -1, Poor -1): automatic miss"
        )


class TestCanFireBroadside:
    """Test broadside firing ability checks."""

    def test_can_fire_loaded_broadside(self, firing_ship):
        """Test that loaded broadside can fire."""
        assert can_fire_broadside(firing_ship, Broadside.L) is True
        assert can_fire_broadside(firing_ship, Broadside.R) is True

    def test_cannot_fire_unloaded_broadside(self, firing_ship):
        """Test that unloaded broadside cannot fire."""
        firing_ship.load_L = LoadState.EMPTY
        assert can_fire_broadside(firing_ship, Broadside.L) is False
        assert can_fire_broadside(firing_ship, Broadside.R) is True

    def test_cannot_fire_struck_ship(self, firing_ship):
        """Test that struck ship cannot fire."""
        firing_ship.struck = True
        assert can_fire_broadside(firing_ship, Broadside.L) is False
        assert can_fire_broadside(firing_ship, Broadside.R) is False

    def test_cannot_fire_no_guns(self, firing_ship):
        """Test that ship with no guns cannot fire."""
        firing_ship.guns_L = 0
        assert can_fire_broadside(firing_ship, Broadside.L) is False
        assert can_fire_broadside(firing_ship, Broadside.R) is True

    def test_carronade_only_broadside_can_fire(self, firing_ship):
        firing_ship.guns_L = 0
        firing_ship.carronades_L = 4
        assert can_fire_broadside(firing_ship, Broadside.L) is True


class TestGetLegalTargets:
    """Test closest-target rule and legal target selection."""

    def test_no_enemies_no_targets(self, firing_ship):
        """Test that no enemies means no legal targets."""
        # Only friendly ships
        all_ships = {
            "firing": firing_ship,
            "friendly": Ship(
                id="friendly",
                name="HMS Friendly",
                side=Side.P1,
                bow_hex=HexCoord(col=8, row=5),
                stern_hex=HexCoord(col=8, row=6),
                facing=Facing.NW,
                battle_sail_speed=4,
                guns_L=10,
                guns_R=10,
                hull=12,
                rigging=10,
                crew=10,
                marines=2,
                load_L=LoadState.ROUNDSHOT,
                load_R=LoadState.ROUNDSHOT,
            ),
        }

        targets = get_legal_targets(firing_ship, all_ships, Broadside.R)
        assert len(targets) == 0

    def test_enemy_out_of_arc_no_targets(self, firing_ship):
        """Test that enemy out of broadside arc is not a legal target."""
        # Enemy ahead/north (out of right broadside arc)
        # Right broadside for ship facing N fires to starboard (east)
        all_ships = {
            "firing": firing_ship,
            "enemy": Ship(
                id="enemy",
                name="FS Enemy",
                side=Side.P2,
                bow_hex=HexCoord(col=5, row=1),  # North/ahead (out of starboard arc)
                stern_hex=HexCoord(col=5, row=2),
                facing=Facing.NW,
                battle_sail_speed=4,
                guns_L=10,
                guns_R=10,
                hull=12,
                rigging=10,
                crew=10,
                marines=2,
                load_L=LoadState.ROUNDSHOT,
                load_R=LoadState.ROUNDSHOT,
            ),
        }

        # Right broadside fires east, enemy is dead ahead
        targets = get_legal_targets(firing_ship, all_ships, Broadside.R)
        assert len(targets) == 0

    def test_single_enemy_in_arc(self, firing_ship, target_ship):
        """Test that single enemy in arc is a legal target."""
        all_ships = {"firing": firing_ship, "target": target_ship}

        # Right broadside fires east, target is to the east
        targets = get_legal_targets(firing_ship, all_ships, Broadside.R)
        assert len(targets) == 1
        assert targets[0].id == "test_target"

    def test_closest_target_rule_single_closest(self, firing_ship):
        """Test that only closest enemy is legal target."""
        # Two enemies at different ranges
        close_enemy = Ship(
            id="close",
            name="FS Close",
            side=Side.P2,
            bow_hex=HexCoord(col=7, row=5),  # 2 hexes away
            stern_hex=HexCoord(col=7, row=6),
            facing=Facing.NW,
            battle_sail_speed=4,
            guns_L=10,
            guns_R=10,
            hull=12,
            rigging=10,
            crew=10,
            marines=2,
            load_L=LoadState.ROUNDSHOT,
            load_R=LoadState.ROUNDSHOT,
        )

        far_enemy = Ship(
            id="far",
            name="FS Far",
            side=Side.P2,
            bow_hex=HexCoord(col=10, row=5),  # 5 hexes away
            stern_hex=HexCoord(col=10, row=6),
            facing=Facing.NW,
            battle_sail_speed=4,
            guns_L=10,
            guns_R=10,
            hull=12,
            rigging=10,
            crew=10,
            marines=2,
            load_L=LoadState.ROUNDSHOT,
            load_R=LoadState.ROUNDSHOT,
        )

        all_ships = {"firing": firing_ship, "close": close_enemy, "far": far_enemy}

        # Right broadside fires east
        targets = get_legal_targets(firing_ship, all_ships, Broadside.R)
        assert len(targets) == 1
        assert targets[0].id == "close"

    def test_tied_for_closest_both_legal(self, firing_ship):
        """Test that when two enemies are tied for closest, both are legal targets."""
        enemy1 = Ship(
            id="enemy1",
            name="FS Enemy 1",
            side=Side.P2,
            bow_hex=HexCoord(col=8, row=5),  # 3 hexes away
            stern_hex=HexCoord(col=8, row=6),
            facing=Facing.NW,
            battle_sail_speed=4,
            guns_L=10,
            guns_R=10,
            hull=12,
            rigging=10,
            crew=10,
            marines=2,
            load_L=LoadState.ROUNDSHOT,
            load_R=LoadState.ROUNDSHOT,
        )

        enemy2 = Ship(
            id="enemy2",
            name="FS Enemy 2",
            side=Side.P2,
            bow_hex=HexCoord(col=8, row=7),  # Also 3 hexes away
            stern_hex=HexCoord(col=8, row=8),
            facing=Facing.NW,
            battle_sail_speed=4,
            guns_L=10,
            guns_R=10,
            hull=12,
            rigging=10,
            crew=10,
            marines=2,
            load_L=LoadState.ROUNDSHOT,
            load_R=LoadState.ROUNDSHOT,
        )

        all_ships = {"firing": firing_ship, "enemy1": enemy1, "enemy2": enemy2}

        targets = get_legal_targets(firing_ship, all_ships, Broadside.R)
        assert len(targets) == 2
        target_ids = {t.id for t in targets}
        assert target_ids == {"enemy1", "enemy2"}

    def test_closest_target_ranks_by_ship_to_ship_range(self, firing_ship):
        """Both enemies are at range 2 although their bows are 3 and 2 hexes away."""
        north = enemy((7, 3), Facing.N, id="north")
        abeam = enemy((7, 5), Facing.N, id="abeam")
        assert hex_distance(firing_ship.bow_hex, north.bow_hex) == 3
        assert hex_distance(firing_ship.bow_hex, abeam.bow_hex) == 2

        all_ships = {"firing": firing_ship, "north": north, "abeam": abeam}
        targets = get_legal_targets(firing_ship, all_ships, Broadside.R)

        assert {t.id for t in targets} == {"north", "abeam"}

    def test_struck_ship_not_targetable(self, firing_ship):
        """Test that struck ships cannot be targeted."""
        # Both ships in right broadside arc (starboard/east for ship facing N)
        struck_enemy = Ship(
            id="struck",
            name="FS Struck",
            side=Side.P2,
            bow_hex=HexCoord(col=7, row=6),
            stern_hex=HexCoord(col=7, row=7),
            facing=Facing.NW,
            battle_sail_speed=4,
            guns_L=10,
            guns_R=10,
            hull=0,
            rigging=10,
            crew=10,
            marines=2,
            load_L=LoadState.ROUNDSHOT,
            load_R=LoadState.ROUNDSHOT,
            struck=True,
        )

        unstruck_enemy = Ship(
            id="unstruck",
            name="FS Active",
            side=Side.P2,
            bow_hex=HexCoord(col=9, row=7),
            stern_hex=HexCoord(col=9, row=8),
            facing=Facing.NW,
            battle_sail_speed=4,
            guns_L=10,
            guns_R=10,
            hull=12,
            rigging=10,
            crew=10,
            marines=2,
            load_L=LoadState.ROUNDSHOT,
            load_R=LoadState.ROUNDSHOT,
        )

        all_ships = {"firing": firing_ship, "struck": struck_enemy, "unstruck": unstruck_enemy}

        targets = get_legal_targets(firing_ship, all_ships, Broadside.R)
        # Should only target the unstruck ship, even though struck is closer
        assert len(targets) == 1
        assert targets[0].id == "unstruck"


def pending(
    target_id: str,
    hull: int = 0,
    rigging: int = 0,
    crew: int = 0,
    guns: int = 0,
    gun_broadside: Broadside = Broadside.L,
    firing_ship_id: str = "test_firing",
    broadside: Broadside = Broadside.L,
) -> PendingBroadside:
    """A pending broadside at target_id with the given rolled hits."""
    return PendingBroadside(
        firing_ship_id=firing_ship_id,
        broadside=broadside,
        target_ship_id=target_id,
        aim=AimPoint.HULL,
        **hit_result(
            hull_hits=hull,
            rigging_hits=rigging,
            crew_hits=crew,
            gun_hits=guns,
            gun_broadside=gun_broadside,
        ).model_dump(),
    )


class TestApplySummedDamage:
    """apply_summed_damage applies summed hits once, each track capped at 0."""

    def test_applies_each_loss_and_gun_hits_to_their_broadside(self, target_ship):
        apply_summed_damage(
            target_ship,
            hull_hits=3,
            rigging_hits=2,
            crew_hits=1,
            gun_hits={Broadside.L: 2, Broadside.R: 1},
        )

        assert (target_ship.hull, target_ship.rigging, target_ship.crew) == (9, 8, 9)
        assert (target_ship.guns_L, target_ship.guns_R) == (8, 9)
        assert target_ship.marines == 2
        assert target_ship.struck is False

    def test_gun_hits_take_long_guns_then_carronades_then_spill(self, target_ship):
        target_ship.guns_L, target_ship.carronades_L = 1, 1
        target_ship.guns_R, target_ship.carronades_R = 2, 2

        apply_summed_damage(
            target_ship, hull_hits=0, rigging_hits=0, crew_hits=0, gun_hits={Broadside.L: 4}
        )

        assert (target_ship.guns_L, target_ship.carronades_L) == (0, 0)
        assert (target_ship.guns_R, target_ship.carronades_R) == (0, 2)

    def test_caps_at_zero_and_strikes_when_hull_reaches_zero(self, target_ship):
        apply_summed_damage(
            target_ship,
            hull_hits=20,
            rigging_hits=20,
            crew_hits=20,
            gun_hits={Broadside.R: 50},
        )

        assert (target_ship.hull, target_ship.rigging, target_ship.crew) == (0, 0, 0)
        assert (target_ship.guns_L, target_ship.guns_R) == (0, 0)
        assert target_ship.marines == 2
        assert target_ship.struck is True

    def test_damage_leaves_track_maxima_unchanged(self, target_ship):
        maxima = (
            target_ship.hull_max,
            target_ship.rigging_max,
            target_ship.crew_max,
            target_ship.marines_max,
        )

        apply_summed_damage(
            target_ship, hull_hits=3, rigging_hits=2, crew_hits=1, gun_hits={Broadside.L: 5}
        )

        assert (
            target_ship.hull_max,
            target_ship.rigging_max,
            target_ship.crew_max,
            target_ship.marines_max,
        ) == maxima


class TestApplyPendingBroadsides:
    """apply_pending_broadsides sums the broadsides on each target and applies them once."""

    def test_two_broadsides_on_one_target_are_summed_and_capped_once(
        self, firing_ship, target_ship
    ):
        target_ship.hull = 5
        ships = {firing_ship.id: firing_ship, target_ship.id: target_ship}
        shots = [
            pending(target_ship.id, hull=4, crew=2),
            pending(target_ship.id, hull=3, crew=1),
            pending(target_ship.id, rigging=2, broadside=Broadside.R),
        ]

        updated, events = apply_pending_broadsides(ships, shots, turn=4)

        target = updated[target_ship.id]
        assert (target.hull, target.rigging, target.crew) == (0, 8, 7)
        assert target.struck is True
        assert target_ship.hull == 5  # the input ships are not changed
        assert len(events) == 1
        event = events[0]
        assert event.event_type == "damage_applied"
        assert event.phase == GamePhase.COMBAT
        assert event.turn_number == 4
        assert event.summary == (
            "FS Target takes Hull -5, Rigging -2, Crew -3 (from HMS Test); "
            "FS Target strikes her colours"
        )
        metadata = event.metadata
        assert (metadata["hull_lost"], metadata["rigging_lost"]) == (5, 2)
        assert (metadata["crew_lost"], metadata["guns_lost"]) == (3, 0)
        assert metadata["firing_ship_ids"] == ["test_firing"]
        assert metadata["target_state_after"] == {
            "hull": 0,
            "rigging": 8,
            "crew": 7,
            "guns_L": 10,
            "guns_R": 10,
            "struck": True,
        }

    def test_each_target_gets_its_own_event_naming_its_firers_in_order(
        self, firing_ship, target_ship
    ):
        other = firing_ship.model_copy(update={"id": "other", "name": "HMS Other"})
        ships = {s.id: s for s in (firing_ship, other, target_ship)}
        shots = [
            pending(target_ship.id, hull=1, firing_ship_id="other"),
            pending(target_ship.id, hull=2),
            pending(firing_ship.id, hull=1, firing_ship_id=target_ship.id),
        ]

        updated, events = apply_pending_broadsides(ships, shots, turn=1)

        assert [e.metadata["target_ship_id"] for e in events] == [target_ship.id, firing_ship.id]
        assert events[0].metadata["firing_ship_ids"] == ["other", "test_firing"]
        assert events[0].summary == "FS Target takes Hull -3 (from HMS Other, HMS Test)"
        assert updated[firing_ship.id].hull == 11

    def test_target_that_loses_nothing_logs_no_event(self, firing_ship, target_ship):
        ships = {firing_ship.id: firing_ship, target_ship.id: target_ship}

        updated, events = apply_pending_broadsides(ships, [pending(target_ship.id)], turn=1)

        assert events == []
        assert updated[target_ship.id] == target_ship

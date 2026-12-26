"""Tests for broadside arcs as solid wedges from the ship's axis (wsim-8nb.2).

The geometry helpers here are written independently of arc.py, so that the
tests check the implementation against the design rather than against itself.
"""

import math

import pytest

from wsim_core.engine.arc import get_broadside_arc_hexes, is_hex_in_broadside_arc
from wsim_core.engine.combat import get_legal_targets
from wsim_core.engine.movement_executor import (
    calculate_stern_from_bow,
    get_adjacent_hex,
    opposite_facing,
    turn_right,
)
from wsim_core.engine.targeting import get_all_valid_targets
from wsim_core.models.common import Broadside, Facing, LoadState, Side
from wsim_core.models.hex import HexCoord
from wsim_core.models.ship import Ship

MAP_W = 25
MAP_H = 20
SQRT3 = math.sqrt(3)


def make_ship(
    bow: tuple[int, int], facing: Facing, ship_id: str = "firer", side: Side = Side.P1
) -> Ship:
    bow_hex = HexCoord(col=bow[0], row=bow[1])
    return Ship(
        id=ship_id,
        name=ship_id,
        side=side,
        bow_hex=bow_hex,
        stern_hex=calculate_stern_from_bow(bow_hex, facing),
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
    )


def to_cube(col: int, row: int) -> tuple[int, int, int]:
    q = col
    r = row - (col - (col & 1)) // 2
    return (q, r, -q - r)


def from_cube(q: int, r: int) -> tuple[int, int]:
    return (q, r + (q - (q & 1)) // 2)


def dist(a: tuple[int, int], b: tuple[int, int]) -> int:
    qa, ra, sa = to_cube(*a)
    qb, rb, sb = to_cube(*b)
    return (abs(qa - qb) + abs(ra - rb) + abs(sa - sb)) // 2


def ship_dist(ship: Ship, h: tuple[int, int]) -> int:
    return min(
        dist((ship.bow_hex.col, ship.bow_hex.row), h),
        dist((ship.stern_hex.col, ship.stern_hex.row), h),
    )


def centre(col: int, row: int) -> tuple[float, float]:
    """Flat-top, odd-q pixel centre; screen y points down."""
    return (1.5 * col, SQRT3 * (row + 0.5 * (col & 1)))


def bearing(ship: Ship, h: tuple[int, int]) -> tuple[float, int]:
    """Return (angle from bow in degrees, side) with side -1 for port, +1 for starboard."""
    bx, by = centre(ship.bow_hex.col, ship.bow_hex.row)
    sx, sy = centre(ship.stern_hex.col, ship.stern_hex.row)
    mx, my = (bx + sx) / 2, (by + sy) / 2
    dx, dy = bx - sx, by - sy
    hx, hy = centre(*h)
    vx, vy = hx - mx, hy - my
    cross = dx * vy - dy * vx
    dot = dx * vx + dy * vy
    return math.degrees(math.atan2(abs(cross), dot)), (1 if cross > 0 else -1)


def rotate_cw(h: tuple[int, int], about: tuple[int, int]) -> tuple[int, int]:
    """Rotate 60 degrees clockwise about a hex: (dq, dr, ds) -> (-dr, -ds, -dq)."""
    _, r, s = to_cube(*h)
    cq, cr, cs = to_cube(*about)
    return from_cube(cq - (r - cr), cr - (s - cs))


def neighbours(h: tuple[int, int]) -> list[tuple[int, int]]:
    q, r, _ = to_cube(*h)
    steps = [(0, -1), (1, -1), (1, 0), (0, 1), (-1, 1), (-1, 0)]
    return [from_cube(q + dq, r + dr) for dq, dr in steps]


def coords(hexes: set[HexCoord]) -> set[tuple[int, int]]:
    return {(h.col, h.row) for h in hexes}


def straight_line(start: HexCoord, direction: Facing, n: int) -> list[HexCoord]:
    line = []
    current = start
    for _ in range(n):
        current = get_adjacent_hex(current, direction)
        line.append(current)
    return line


SIDE_OF = {Broadside.L: -1, Broadside.R: 1}
BOWS_BY_PARITY = [(20, 20), (21, 20)]


class TestRotationalSymmetry:
    """AC1."""

    @pytest.mark.parametrize("facing", list(Facing))
    def test_rotating_arc_matches_next_facing(self, facing: Facing) -> None:
        bow = (20, 20)
        ship = make_ship(bow, facing)
        turned = make_ship(bow, turn_right(facing))
        stern = (ship.stern_hex.col, ship.stern_hex.row)
        assert rotate_cw(stern, bow) == (turned.stern_hex.col, turned.stern_hex.row)

        for broadside in Broadside:
            arc = coords(get_broadside_arc_hexes(ship, broadside))
            turned_arc = coords(get_broadside_arc_hexes(turned, broadside))
            assert {rotate_cw(h, bow) for h in arc} == turned_arc


class TestNoGaps:
    """AC2."""

    @pytest.mark.parametrize("facing", list(Facing))
    @pytest.mark.parametrize("bow", BOWS_BY_PARITY)
    @pytest.mark.parametrize("broadside", list(Broadside))
    def test_every_arc_hex_connects_inward(
        self, facing: Facing, bow: tuple[int, int], broadside: Broadside
    ) -> None:
        ship = make_ship(bow, facing)
        arc = coords(get_broadside_arc_hexes(ship, broadside))
        assert arc
        for h in arc:
            d = ship_dist(ship, h)
            assert 1 <= d <= 10
            if d >= 2:
                assert any(n in arc and ship_dist(ship, n) == d - 1 for n in neighbours(h)), (
                    f"{h} at distance {d} has no inward neighbour in the arc"
                )


class TestWedgeShape:
    """AC3."""

    @pytest.mark.parametrize("facing", list(Facing))
    @pytest.mark.parametrize("bow", BOWS_BY_PARITY)
    def test_ahead_and_astern_in_neither_arc(self, facing: Facing, bow: tuple[int, int]) -> None:
        ship = make_ship(bow, facing)
        both = get_broadside_arc_hexes(ship, Broadside.L) | get_broadside_arc_hexes(
            ship, Broadside.R
        )
        ahead = straight_line(ship.bow_hex, facing, 10)
        astern = straight_line(ship.stern_hex, opposite_facing(facing), 10)
        for h in ahead + astern:
            assert h not in both

    @pytest.mark.parametrize("facing", list(Facing))
    @pytest.mark.parametrize("bow", BOWS_BY_PARITY)
    @pytest.mark.parametrize("broadside", list(Broadside))
    def test_abeam_hexes_in_own_side_only(
        self, facing: Facing, bow: tuple[int, int], broadside: Broadside
    ) -> None:
        ship = make_ship(bow, facing)
        own = coords(get_broadside_arc_hexes(ship, broadside))
        other_side = Broadside.R if broadside == Broadside.L else Broadside.L
        other = coords(get_broadside_arc_hexes(ship, other_side))
        side = SIDE_OF[broadside]

        candidates = [(c, r) for c in range(bow[0] - 12, bow[0] + 13) for r in range(4, 37)]
        by_distance: dict[int, list[tuple[float, tuple[int, int]]]] = {}
        for h in candidates:
            d = ship_dist(ship, h)
            if not 1 <= d <= 10 or h in (bow, (ship.stern_hex.col, ship.stern_hex.row)):
                continue
            angle, h_side = bearing(ship, h)
            if h_side == side:
                by_distance.setdefault(d, []).append((angle, h))

        for d in range(1, 11):
            near_abeam = [h for angle, h in by_distance[d] if abs(angle - 90) <= 20]
            assert any(h in own for h in near_abeam), f"distance {d}: nothing near abeam"
            if d % 2 == 1:
                exact = [h for angle, h in by_distance[d] if abs(angle - 90) <= 1e-6]
                assert exact, f"distance {d}: no hex centre exactly abeam"
                for h in exact:
                    assert h in own
                    assert h not in other


class TestPredicateAgreesWithArc:
    """AC4."""

    @pytest.mark.parametrize("facing", list(Facing))
    def test_agreement_over_whole_map(self, facing: Facing) -> None:
        ship = make_ship((12, 10), facing)
        for broadside in Broadside:
            arc = get_broadside_arc_hexes(ship, broadside, map_width=MAP_W, map_height=MAP_H)
            for col in range(MAP_W):
                for row in range(MAP_H):
                    h = HexCoord(col=col, row=row)
                    assert is_hex_in_broadside_arc(ship, h, broadside) == (h in arc), h


class TestMapClipping:
    """AC5."""

    @pytest.mark.parametrize("facing", list(Facing))
    @pytest.mark.parametrize("bow", [(1, 10), (23, 10), (12, 1), (12, 18)])
    def test_no_arc_hex_off_the_map(self, facing: Facing, bow: tuple[int, int]) -> None:
        ship = make_ship(bow, facing)
        assert 0 <= ship.stern_hex.col < MAP_W and 0 <= ship.stern_hex.row < MAP_H
        for broadside in Broadside:
            arc = get_broadside_arc_hexes(ship, broadside, map_width=MAP_W, map_height=MAP_H)
            assert arc
            for h in arc:
                assert 0 <= h.col < MAP_W and 0 <= h.row < MAP_H

    def test_regression_top_edge_starboard(self) -> None:
        ship = make_ship((4, 0), Facing.N)
        assert ship.stern_hex == HexCoord(col=4, row=1)
        arc = get_broadside_arc_hexes(ship, Broadside.R, map_width=MAP_W, map_height=MAP_H)
        assert HexCoord(col=6, row=0) in arc

    def test_zero_range_gives_empty_arc(self) -> None:
        ship = make_ship((12, 10), Facing.N)
        assert get_broadside_arc_hexes(ship, Broadside.L, max_range=0) == set()
        assert not is_hex_in_broadside_arc(ship, HexCoord(col=11, row=10), Broadside.L, 0)


class TestTargetsMatchHighlight:
    """AC6."""

    def test_target_ten_from_stern_eleven_from_bow_is_legal(self) -> None:
        firer = make_ship((20, 20), Facing.N)
        arc = get_broadside_arc_hexes(firer, Broadside.R)
        far = [
            h
            for h in arc
            if dist((firer.stern_hex.col, firer.stern_hex.row), (h.col, h.row)) == 10
            and dist((firer.bow_hex.col, firer.bow_hex.row), (h.col, h.row)) == 11
        ]
        assert far
        target = make_ship((far[0].col, far[0].row), Facing.N, "enemy", Side.P2)
        assert [s.id for s in get_legal_targets(firer, {"enemy": target}, Broadside.R)] == ["enemy"]
        assert [s.id for s in get_all_valid_targets(firer, [target], Broadside.R)] == ["enemy"]

    @pytest.mark.parametrize("broadside", list(Broadside))
    def test_legal_iff_in_highlight(self, broadside: Broadside) -> None:
        firer = make_ship((20, 20), Facing.NE)
        arc = get_broadside_arc_hexes(firer, broadside)
        for col in range(6, 35):
            for row in range(6, 35):
                target = make_ship((col, row), Facing.N, "enemy", Side.P2)
                if firer.bow_hex in (target.bow_hex, target.stern_hex) or firer.stern_hex in (
                    target.bow_hex,
                    target.stern_hex,
                ):
                    continue
                highlighted = target.bow_hex in arc or target.stern_hex in arc
                legal = get_legal_targets(firer, {"enemy": target}, broadside)
                valid = get_all_valid_targets(firer, [target], broadside)
                assert bool(legal) == highlighted, (col, row)
                assert bool(valid) == highlighted, (col, row)

    def test_two_enemies_offered_equals_fire_accepts(self) -> None:
        """Review round 1 regression: the arc endpoint and fire rank alike."""
        firer = make_ship((10, 6), Facing.N)
        a = make_ship((19, 13), Facing.SE, "A", Side.P2)
        b = make_ship((16, 14), Facing.N, "B", Side.P2)
        size = {"map_width": MAP_W, "map_height": MAP_H}
        offered = get_all_valid_targets(firer, [firer, a, b], Broadside.R, **size)
        legal = get_legal_targets(firer, {"firer": firer, "A": a, "B": b}, Broadside.R, **size)
        assert offered
        assert [s.id for s in offered] == [s.id for s in legal]

"""Broadside arc calculation for combat targeting.

This module determines which hexes are within a ship's broadside firing arcs.
A broadside arc is a solid wedge measured from the ship's axis: every hex
whose bearing from the ship's midpoint lies between 30 and 150 degrees off the
bow on that side, within range of the nearer of the bow and stern hexes.
"""

import math

from ..models.common import Broadside
from ..models.hex import HexCoord
from ..models.ship import Ship

_ARC_MIN_DEGREES = 30.0
_ARC_MAX_DEGREES = 150.0
_BEARING_TOLERANCE_DEGREES = 1e-6
_CROSS_TOLERANCE = 1e-9
_SQRT3 = math.sqrt(3)


def offset_to_cube(hex_coord: HexCoord) -> tuple[int, int, int]:
    """Convert odd-q offset coordinates (col, row) to cube coordinates (q, r, s)."""
    q = hex_coord.col
    r = hex_coord.row - (hex_coord.col - (hex_coord.col & 1)) // 2
    return (q, r, -q - r)


def _cube_to_offset(q: int, r: int) -> tuple[int, int]:
    """Convert cube coordinates (q, r) to odd-q offset coordinates (col, row)."""
    return (q, r + (q - (q & 1)) // 2)


def _pixel_centre(col: int, row: int) -> tuple[float, float]:
    """Centre of a flat-top, odd-q hex in pixel space (unit size, screen y down)."""
    return (1.5 * col, _SQRT3 * (row + 0.5 * (col & 1)))


def _ship_distance(bow: HexCoord, stern: HexCoord, hex_coord: HexCoord) -> int:
    """Distance from a ship to a hex: to the nearer of its bow and stern."""
    return min(hex_distance(bow, hex_coord), hex_distance(stern, hex_coord))


def _in_broadside_arc(
    bow: HexCoord,
    stern: HexCoord,
    broadside: Broadside,
    hex_coord: HexCoord,
    max_range: int,
    map_width: int | None,
    map_height: int | None,
) -> bool:
    """Decide whether a hex is in the arc of a ship with the given bow and stern."""
    if hex_coord in (bow, stern):
        return False
    if map_width is not None and hex_coord.col >= map_width:
        return False
    if map_height is not None and hex_coord.row >= map_height:
        return False
    if not 1 <= _ship_distance(bow, stern, hex_coord) <= max_range:
        return False

    bow_x, bow_y = _pixel_centre(bow.col, bow.row)
    stern_x, stern_y = _pixel_centre(stern.col, stern.row)
    axis_x, axis_y = bow_x - stern_x, bow_y - stern_y
    hex_x, hex_y = _pixel_centre(hex_coord.col, hex_coord.row)
    to_x, to_y = hex_x - (bow_x + stern_x) / 2, hex_y - (bow_y + stern_y) / 2

    # With screen y pointing down, a negative cross product is to port (left).
    cross = axis_x * to_y - axis_y * to_x
    dot = axis_x * to_x + axis_y * to_y
    if (cross < 0) != (broadside == Broadside.L):
        return False
    angle = math.degrees(math.atan2(abs(cross), dot))
    return (
        _ARC_MIN_DEGREES - _BEARING_TOLERANCE_DEGREES
        <= angle
        <= _ARC_MAX_DEGREES + _BEARING_TOLERANCE_DEGREES
    )


def get_broadside_arc_hexes(
    ship: Ship,
    broadside: Broadside,
    max_range: int = 10,
    *,
    map_width: int | None = None,
    map_height: int | None = None,
) -> set[HexCoord]:
    """Calculate which hexes are in a ship's broadside firing arc.

    Left broadside fires to port (left), right broadside fires to starboard (right).

    Args:
        ship: The ship whose broadside arc to calculate
        broadside: Which broadside (L or R) to calculate arc for
        max_range: Maximum range in hexes from the nearer of bow and stern
        map_width: If given, hexes at or beyond this column are left out
        map_height: If given, hexes at or beyond this row are left out

    Returns:
        Set of hex coordinates that are within the broadside arc
    """
    candidates: set[tuple[int, int]] = set()
    for origin in (ship.bow_hex, ship.stern_hex):
        q0, r0, _ = offset_to_cube(origin)
        for dq in range(-max_range, max_range + 1):
            for dr in range(max(-max_range, -dq - max_range), min(max_range, -dq + max_range) + 1):
                candidates.add(_cube_to_offset(q0 + dq, r0 + dr))

    arc_hexes: set[HexCoord] = set()
    for col, row in candidates:
        if col < 0 or row < 0:
            continue
        hex_coord = HexCoord(col=col, row=row)
        if _in_broadside_arc(
            ship.bow_hex, ship.stern_hex, broadside, hex_coord, max_range, map_width, map_height
        ):
            arc_hexes.add(hex_coord)
    return arc_hexes


def hex_distance(hex1: HexCoord, hex2: HexCoord) -> int:
    """Calculate the distance between two hexes in hex grid.

    Uses cube coordinates internally for accurate hex distance calculation.

    Args:
        hex1: First hex coordinate
        hex2: Second hex coordinate

    Returns:
        Distance in hexes
    """
    q1, r1, s1 = offset_to_cube(hex1)
    q2, r2, s2 = offset_to_cube(hex2)

    # Distance in cube coordinates is (|q1-q2| + |r1-r2| + |s1-s2|) / 2
    return (abs(q1 - q2) + abs(r1 - r2) + abs(s1 - s2)) // 2


def ship_range(ship: Ship, other: Ship) -> int:
    """Range between two ships: the shortest distance between a hex of each."""
    return min(
        hex_distance(own, theirs)
        for own in (ship.bow_hex, ship.stern_hex)
        for theirs in (other.bow_hex, other.stern_hex)
    )


def side_facing(ship: Ship, other: Ship) -> Broadside | None:
    """The side of ship that other's midpoint lies on; None if dead ahead or astern."""
    bow_x, bow_y = _pixel_centre(ship.bow_hex.col, ship.bow_hex.row)
    stern_x, stern_y = _pixel_centre(ship.stern_hex.col, ship.stern_hex.row)
    other_bow_x, other_bow_y = _pixel_centre(other.bow_hex.col, other.bow_hex.row)
    other_stern_x, other_stern_y = _pixel_centre(other.stern_hex.col, other.stern_hex.row)
    axis_x, axis_y = bow_x - stern_x, bow_y - stern_y
    to_x = (other_bow_x + other_stern_x - bow_x - stern_x) / 2
    to_y = (other_bow_y + other_stern_y - bow_y - stern_y) / 2
    cross = axis_x * to_y - axis_y * to_x
    if abs(cross) < _CROSS_TOLERANCE:
        return None
    # With screen y pointing down, a negative cross product is to port (left).
    return Broadside.L if cross < 0 else Broadside.R


def is_hex_in_broadside_arc(
    ship: Ship,
    target_hex: HexCoord,
    broadside: Broadside,
    max_range: int = 10,
    *,
    map_width: int | None = None,
    map_height: int | None = None,
) -> bool:
    """Check if a specific hex is within a ship's broadside arc.

    Args:
        ship: The firing ship
        target_hex: The hex to check
        broadside: Which broadside (L or R) to check
        max_range: Maximum range in hexes from the nearer of bow and stern
        map_width: If given, hexes at or beyond this column are out of the arc
        map_height: If given, hexes at or beyond this row are out of the arc

    Returns:
        True if target_hex is in the broadside arc, False otherwise
    """
    return _in_broadside_arc(
        ship.bow_hex, ship.stern_hex, broadside, target_hex, max_range, map_width, map_height
    )

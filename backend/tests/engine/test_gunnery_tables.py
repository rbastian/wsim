"""Every cell of the Basic Game gunnery tables matches the rulebook copy in wsim-5sh.2.

The expected tables below are copied from the bead's notes in the rulebook's own
notation and parsed here, independently of the JSON file the engine loads.
"""

import re

import pytest

from wsim_core.engine.combat import HitTables
from wsim_core.models.common import AimPoint, CrewQuality

GUN_ROWS = [(1, 3), (4, 6), (7, 9), (10, 12), (13, 15), (16, 18), (19, 21), (22, 24), (25, 40)]
RANGE_COLUMNS = [(1, 1), (2, 2), (3, 3), (4, 4), (5, 6), (7, 10)]

# Guns firing | R1 | R2 | R3 | R4 | R5-6 | R7-10; plain (raking)
HDT = """
1-3   | 1 (2) | 0 (1) | -1 (0) | -2 (-1) | -3 (-2) | -4 (-3)
4-6   | 1 (2) | 1 (2) | 0 (1) | -1 (0) | -2 (-1) | -3 (-2)
7-9   | 2 (3) | 1 (2) | 0 (1) | -1 (0) | -2 (-1) | -3 (-2)
10-12 | 2 (4) | 2 (3) | 1 (2) | 0 (1) | -1 (0) | -2 (-1)
13-15 | 3 (5) | 2 (4) | 1 (3) | 0 (2) | -1 (1) | -2 (0)
16-18 | 3 (6) | 3 (5) | 2 (4) | 1 (3) | 0 (2) | -1 (1)
19-21 | 4 (7) | 3 (6) | 2 (5) | 1 (4) | 0 (3) | -1 (2)
22-24 | 4 (8) | 4 (7) | 3 (6) | 2 (5) | 1 (4) | 0 (3)
25+   | 5 (9) | 4 (8) | 3 (7) | 2 (6) | 1 (5) | 0 (4)
"""

# Guns firing | EL | CR | AV | GR | PR | Initial Broadside
MODIFIERS = """
1-3   | +1 | +1 | 0 | 0  | -1 | +1
4-6   | +1 | +1 | 0 | 0  | -1 | +1
7-9   | +2 | +1 | 0 | 0  | -1 | +1
10-12 | +2 | +1 | 0 | 0  | -1 | +1
13-15 | +2 | +2 | 0 | 0  | -1 | +2
16-18 | +2 | +2 | 0 | -1 | -1 | +2
19-21 | +2 | +2 | 0 | -1 | -2 | +2
22-24 | +2 | +2 | 0 | -1 | -2 | +2
25+   | +3 | +2 | 0 | -1 | -2 | +2
"""
QUALITY_COLUMNS = [
    CrewQuality.ELITE,
    CrewQuality.CRACK,
    CrewQuality.AVERAGE,
    CrewQuality.GREEN,
    CrewQuality.POOR,
]

# Each cell is 'hull shot / rigging shot'; * (critical hit) is ignored
HIT_TABLES = """
Table 0: 1 0/0 | 2 0/0 | 3 0/0 | 4 C/0 | 5 H/R | 6 G*/C*
Table 1: 1 0/0 | 2 0/0 | 3 G/R | 4 H-G/C | 5 H-C/R-H | 6 H-R-C*/R-C-G*
Table 2: 1 G/0 | 2 H/R | 3 H-G/R-C | 4 H-C/R-G | 5 H-R-C/R-G | 6 2H-G*/2R-H-C*
Table 3: 1 G-C/0 | 2 H/R-C | 3 H-G-C/R-G | 4 2H-R/2R | 5 2H-C/2R-G | 6 2H-2G*/2R-H-C*
Table 4: 1 G-C/R-G | 2 H-R/R-H | 3 2H-G-R/2R-C-G | 4 2H-2G-C/2R-G | 5 3H-C/3R-C | 6 3H-G*/4R-H-C*
Table 5: 1 H-G-C/R-C | 2 2H-2C-R/2R-G | 3 2H-G-C/3R-H | 4 2H-2G/3R-G-C | 5 3H-G-R/4R-H \
| 6 3H-G-C*/4R-H-G-C*
Table 6: 1 H-2G-2C/2R-C | 2 2H-2C-R/2R-G-C | 3 2H-G-R/3R-H-G | 4 2H-2G/4R-G | 5 3H-G-C/4R-H \
| 6 4H-2G-C*/5R-H-C*
Table 7: 1 2H-G-C/2R-C | 2 2H-C-R/3R-G | 3 3H-2G-2C/3R-H-G | 4 3H-2G/4R-H-2C | 5 4H-2G-C/5R-2G-C \
| 6 4H-2G-C-R*/5R-2H-G*
Table 8: 1 2H-G-2C/3R-2G-C | 2 3H-G-C-R/3R-H | 3 3H-2G-2C/4R-2H-G | 4 4H-2G-C/4R-G-C \
| 5 4H-G-2R/5R-G | 6 4H-2G-2C*/6R-H-2C*
"""


def rows(text: str) -> list[list[str]]:
    return [[cell.strip() for cell in line.split("|")[1:]] for line in text.strip().splitlines()]


def counts(notation: str) -> dict[str, int]:
    """'2H-G-C*' -> {'hull': 2, 'rigging': 0, 'crew': 1, 'guns': 1}."""
    result = {"hull": 0, "rigging": 0, "crew": 0, "guns": 0}
    notation = notation.rstrip("*")
    if notation == "0":
        return result
    names = {"H": "hull", "R": "rigging", "C": "crew", "G": "guns"}
    for part in notation.split("-"):
        match = re.fullmatch(r"(\d*)([HRCG])", part)
        assert match, part
        result[names[match[2]]] += int(match[1] or 1)
    return result


def hit_table_cells() -> list[tuple[int, int, str, str]]:
    """(table, die, hull notation, rigging notation) for every cell."""
    cells = []
    for line in HIT_TABLES.strip().replace("\\\n", "").splitlines():
        name, results = line.split(":")
        table = int(name.split()[1])
        for cell in results.split("|"):
            die, result = cell.split()
            hull, rigging = result.split("/")
            cells.append((table, int(die), hull, rigging))
    return cells


@pytest.fixture(scope="module")
def tables() -> HitTables:
    return HitTables()


def test_every_hit_determination_cell(tables: HitTables) -> None:
    for (low, high), cells in zip(GUN_ROWS, rows(HDT), strict=True):
        for (near, far), cell in zip(RANGE_COLUMNS, cells, strict=True):
            plain, raking = (int(n.strip("()")) for n in cell.split())
            for guns in (low, high):
                for distance in (near, far):
                    assert tables.base_table(guns, distance, rake=False) == plain, (guns, distance)
                    assert tables.base_table(guns, distance, rake=True) == raking, (guns, distance)


def test_every_modifier_cell(tables: HitTables) -> None:
    for (low, high), cells in zip(GUN_ROWS, rows(MODIFIERS), strict=True):
        values = [int(cell) for cell in cells]
        for guns in (low, high):
            for quality, value in zip(QUALITY_COLUMNS, values, strict=False):
                assert tables.crew_quality_shift(guns, quality) == value, (guns, quality)
            assert tables.initial_broadside_shift(guns) == values[5], guns


def test_every_hit_table_cell(tables: HitTables) -> None:
    cells = hit_table_cells()
    assert len(cells) == 9 * 6
    for table, die, hull, rigging in cells:
        assert tables.hits(table, AimPoint.HULL, die) == counts(hull), (table, die, "hull")
        assert tables.hits(table, AimPoint.RIGGING, die) == counts(rigging), (table, die, "rig")

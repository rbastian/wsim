"""Common types and enums used across models."""

from enum import Enum


class Side(str, Enum):
    """Player side identifier."""

    P1 = "P1"
    P2 = "P2"


class Nationality(str, Enum):
    """The nation whose colours a side flies."""

    BRITISH = "british"
    FRENCH = "french"


class CrewQuality(str, Enum):
    """How well a ship's crew fights, from best to worst."""

    ELITE = "elite"
    CRACK = "crack"
    AVERAGE = "average"
    GREEN = "green"
    POOR = "poor"


class Facing(str, Enum):
    """Ship facing direction: one of the six neighbours of a flat-top hex."""

    N = "N"
    NE = "NE"
    SE = "SE"
    S = "S"
    SW = "SW"
    NW = "NW"


class WindDirection(str, Enum):
    """Wind direction (where the wind comes from): one of the six hex directions."""

    N = "N"
    NE = "NE"
    SE = "SE"
    S = "S"
    SW = "SW"
    NW = "NW"


class LoadState(str, Enum):
    """Broadside load state."""

    EMPTY = "E"  # Unloaded
    ROUNDSHOT = "R"  # Loaded with roundshot (beginner only ammo type)


class GamePhase(str, Enum):
    """Game phase within a turn."""

    UNFOULING = "unfouling"
    PLANNING = "planning"
    MOVEMENT = "movement"
    COMBAT = "combat"
    RELOAD = "reload"


class Broadside(str, Enum):
    """Broadside identifier."""

    L = "L"  # Left
    R = "R"  # Right


class AimPoint(str, Enum):
    """Combat aim point."""

    HULL = "hull"
    RIGGING = "rigging"

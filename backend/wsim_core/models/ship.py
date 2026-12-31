"""Ship model and related types."""

from typing import Annotated, Any

from pydantic import BaseModel, Field, computed_field, model_validator

from .common import CrewQuality, Facing, LoadState, Side
from .hex import HexCoord


class Ship(BaseModel):
    """Ship state model.

    Represents a single ship with all its attributes, position, and status.
    """

    # Identity
    id: str = Field(description="Unique ship identifier")
    name: str = Field(description="Ship name")
    side: Side = Field(description="Player side (P1 or P2)")

    # Position
    bow_hex: HexCoord = Field(description="Bow hex position")
    stern_hex: HexCoord = Field(description="Stern hex position")
    facing: Facing = Field(description="Ship facing direction")

    # Movement stats
    battle_sail_speed: int = Field(ge=1, description="Movement allowance at battle sails")

    # Combat stats - guns
    guns_L: int = Field(ge=0, description="Long guns on left broadside")
    guns_R: int = Field(ge=0, description="Long guns on right broadside")
    carronades_L: int = Field(ge=0, default=0, description="Carronades on left broadside")
    carronades_R: int = Field(ge=0, default=0, description="Carronades on right broadside")

    # Tracks
    hull: int = Field(ge=0, description="Current hull points")
    rigging: int = Field(ge=0, description="Current rigging points")
    crew: int = Field(ge=0, description="Current crew points")
    marines: int = Field(ge=0, description="Current marine points")

    # Track maxima: the starting values, which damage never changes
    hull_max: int = Field(ge=0, description="Starting hull points")
    rigging_max: int = Field(ge=0, description="Starting rigging points")
    crew_max: int = Field(ge=0, description="Starting crew points")
    marines_max: int = Field(ge=0, description="Starting marine points")

    # Crew quality (a save from before it existed loads as average)
    crew_quality: CrewQuality = Field(default=CrewQuality.AVERAGE, description="Crew quality")

    # Load state
    load_L: LoadState = Field(description="Left broadside load state")
    load_R: LoadState = Field(description="Right broadside load state")

    # Whether each broadside has fired this game (a save from before they existed
    # loads as fired, so it gets no Initial Broadside bonus)
    fired_L: bool = Field(default=True, description="Left broadside has fired this game")
    fired_R: bool = Field(default=True, description="Right broadside has fired this game")

    # Status flags
    fouled_with: dict[str, Annotated[int, Field(ge=1)]] = Field(
        default_factory=dict,
        description="Ships this ship is fouled with: other ship id -> turn the pair fouled",
    )
    struck: bool = Field(default=False, description="Ship has struck (surrendered)")
    # A save from before it existed loads as not escaped
    escaped: bool = Field(
        default=False,
        description="Ship has sailed or drifted off the map and left the battle",
    )

    # Movement tracking for drift rule
    turns_without_bow_advance: int = Field(
        ge=0, default=0, description="Consecutive turns without bow hex advancement"
    )

    @model_validator(mode="before")
    @classmethod
    def _default_maxima_to_current(cls, data: Any) -> Any:
        """Fill a missing track max with the current value (older saves, tests)."""
        if isinstance(data, dict):
            data = dict(data)
            for track in ("hull", "rigging", "crew", "marines"):
                if track in data:
                    data.setdefault(f"{track}_max", data[track])
        return data

    @property
    def in_battle(self) -> bool:
        """Ship takes part in the battle: it has neither struck nor escaped."""
        return not (self.struck or self.escaped)

    @computed_field
    @property
    def fouled(self) -> bool:
        """Ship is fouled with at least one other ship."""
        return bool(self.fouled_with)

"""How a side is named to the players: by its nation, or as P1 and P2 without one."""

from collections.abc import Mapping

from wsim_core.models.common import Nationality, Side

_LABELS = {Nationality.BRITISH: "British", Nationality.FRENCH: "French"}


def side_label(
    side: Side | str, nationalities: Mapping[Side, Nationality], *, sentence: bool = False
) -> str:
    """Name a side: 'British' as a label, 'The British' in a sentence, 'P1' with no nation.

    Args:
        side: The side (P1 or P2)
        nationalities: Each side's nation, as on the game
        sentence: Whether the name stands as a noun in a sentence

    Returns:
        The side's display name
    """
    side = Side(side)
    nationality = nationalities.get(side)
    if nationality is None:
        return side.value
    label = _LABELS[nationality]
    return f"The {label}" if sentence else label


def side_verb(
    side: Side | str, nationalities: Mapping[Side, Nationality], plural: str, singular: str
) -> str:
    """Pick the verb that agrees with side_label: a nation ('The British') takes the plural."""
    return plural if Side(side) in nationalities else singular

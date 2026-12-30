"""How a side is named to the players: by its nation, or as P1 and P2 without one."""

from collections.abc import Mapping

from wsim_core.models.common import CrewQuality, Nationality, Side

_LABELS = {Nationality.BRITISH: "British", Nationality.FRENCH: "French"}

_CREW_QUALITY = {Nationality.BRITISH: CrewQuality.CRACK, Nationality.FRENCH: CrewQuality.AVERAGE}


def nation_crew_quality(nationality: Nationality | None) -> CrewQuality:
    """The crew quality a nation's ships have unless the scenario says otherwise.

    A side without a nation has average crews.
    """
    if nationality is None:
        return CrewQuality.AVERAGE
    return _CREW_QUALITY[nationality]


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


def side_subject(
    side: Side | str, nationalities: Mapping[Side, Nationality], plural: str, singular: str
) -> str:
    """Start a sentence with the side and its verb: 'The British are', or 'P1 is' with no nation.

    A nation takes the plural verb, a bare side the singular one.
    """
    verb = plural if Side(side) in nationalities else singular
    return f"{side_label(side, nationalities, sentence=True)} {verb}"

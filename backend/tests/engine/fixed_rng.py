"""A fixed-sequence RNG for engine tests."""

from collections.abc import Iterable
from itertools import cycle

from wsim_core.engine.rng import RNG


class FixedRNG(RNG):
    """RNG that returns d6 values from a fixed sequence, repeating it when it runs out."""

    def __init__(self, rolls: Iterable[int]):
        values = list(rolls)
        if not values:
            raise ValueError("FixedRNG needs at least one roll")
        self._rolls = cycle(values)
        self.calls = 0

    def roll_d6(self) -> int:
        self.calls += 1
        return next(self._rolls)

    def roll_2d6(self) -> tuple[int, int]:
        return (self.roll_d6(), self.roll_d6())

    def roll_dice(self, n: int, sides: int = 6) -> list[int]:
        return [self.roll_d6() for _ in range(n)]

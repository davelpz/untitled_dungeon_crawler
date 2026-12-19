"""Dice for the game server. Every roll comes from here.

Untitled Dungeon Crawler uses strictly polyhedral d20 and d6 dice:
* :func:`roll_d20`: hit check roll (1..20; natural 20 always hits and ignores Armor).
* :func:`roll_d6`: damage dice (Power), trap jump/disarm checks, and general d6 rolls.

Legacy HeroQuest helpers (:func:`roll_combat`, :func:`roll_red`, :func:`tally`) remain temporarily during
Phases 1-3 of the migration (docs/MIGRATION_PLAN.md) and will be removed once combat/traps finish migrating.
"""

from __future__ import annotations

import random
from collections.abc import Sequence

COMBAT_FACES = ("skull", "skull", "skull", "white", "white", "black")

# SystemRandom draws from the OS entropy pool, so nobody can predict or replay a roll from a seed.
_rng = random.SystemRandom()


def set_rng(rng):
    """Swap the random source and return the previous one. FOR TESTS ONLY (replays feed a fixed stream
    of dice). Anything with ``choice(seq)`` and ``randint(a, b)`` works. The game server never calls this."""
    global _rng
    previous, _rng = _rng, rng
    return previous


def roll_d20() -> int:
    """Roll one twenty-sided die (1..20)."""
    return int(_rng.randint(1, 20))


def roll_d6(n: int = 1) -> list[int]:
    """Roll ``n`` six-sided dice and return each face (1..6) in roll order."""
    return [int(_rng.randint(1, 6)) for _ in range(max(0, n))]


def format_roll(rolls: Sequence[int]) -> str:
    """Format a dice roll total with its individual dice: ``[3, 2]`` -> ``"5(3+2)"``, ``[4]`` -> ``"4"``."""
    total = sum(rolls)
    if len(rolls) > 1:
        return f"{total}({'+'.join(str(r) for r in rolls)})"
    return str(total)


def roll_combat(n: int) -> list[str]:
    """Legacy HeroQuest combat dice (to be removed in Phase 3)."""
    return [_rng.choice(COMBAT_FACES) for _ in range(max(0, n))]


def roll_red(n: int) -> list[int]:
    """Legacy alias for :func:`roll_d6`."""
    return roll_d6(n)


def tally(faces: list[str]) -> dict[str, int]:
    """Legacy HeroQuest combat tally (to be removed in Phase 3)."""
    return {f: faces.count(f) for f in ("skull", "white", "black")}


def choice(items: list):
    """Pick one item uniformly at random (used for treasure draws)."""
    return _rng.choice(items)

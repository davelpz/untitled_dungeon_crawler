"""Game sets: the base game and the expansions, from data/sets.json (issue #66).

A set brings heroes, monster types, card printings and a quest book. A campaign plays one quest book
(``campaign.questBook``, a set id) and may take its party from every set it turns on (``campaign.heroSets``).

What it owns: reading data/sets.json and the lookups on it: which set a hero, monster type or card belongs to,
the sets a campaign has turned on, and where a quest book's files are (data/quests/<folder>/questN.json).

What it does not own: the heroes, monsters and cards themselves (hqgm.roster, hqgm.cards, which ask this module
what is in play) and the campaign document (hqgm.rules.campaign). Lookups by id (a hero's card, a monster's
stats, a card's text) never depend on the sets: a save always finds what it names. Only what is *offered* (the
default party, the armory, the card pictures the board loads) is filtered by a campaign's sets.

It sits at the bottom with hqgm.board: it imports nothing from the package.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parent.parent / "data"
QUESTS = DATA / "quests"
BASE = "base"          # the set every campaign from before sets existed plays


@lru_cache(maxsize=1)
def _sets() -> dict[str, dict[str, Any]]:
    raw = json.loads((DATA / "sets.json").read_text(encoding="utf-8"))
    return {s["id"]: s for s in raw["sets"]}


def ids() -> list[str]:
    """Every set, in the order of data/sets.json (the base game first)."""
    return list(_sets())


def get(set_id: str) -> dict[str, Any]:
    """One set. Raises KeyError for an unknown id."""
    return _sets()[set_id]


def is_set(set_id: Any) -> bool:
    return isinstance(set_id, str) and set_id in _sets()


def quest_books() -> list[str]:
    """The sets that have a quest book."""
    return [sid for sid, s in _sets().items() if s.get("questBook")]


def heroes(set_ids: Iterable[str]) -> list[str]:
    """The heroes of these sets, set by set, in data order (unknown ids are skipped)."""
    out: list[str] = []
    for sid in set_ids:
        out += [h for h in (_sets().get(sid) or {}).get("heroes", []) if h not in out]
    return out


def set_of_card(card: Mapping[str, Any]) -> str | None:
    """The set a card printing belongs to, by its year (a card without one is a 2021 base card)."""
    year = int(card.get("year") or 2021)
    return next((sid for sid, s in _sets().items() if year in s.get("cardYears", [])), None)


def enabled(campaign: Mapping[str, Any] | None) -> list[str]:
    """The sets a campaign has turned on: its quest book's set, then its hero sets. No campaign (or one from
    before sets) plays the base game."""
    c = campaign or {}
    out = [c.get("questBook") or BASE]
    for sid in c.get("heroSets") or [BASE]:
        if sid not in out:
            out.append(sid)
    return out


def quest_file(book: str | None, n: int) -> Path:
    """Where quest ``n`` of a quest book is: data/quests/<folder>/quest<n>.json (it may not exist yet)."""
    qb = (_sets().get(book or BASE) or {}).get("questBook") or {}
    return QUESTS / str(qb.get("folder") or book or BASE) / f"quest{int(n)}.json"


def quest_count(book: str | None) -> int:
    """How many quests of a quest book are transcribed (quest1.json, quest2.json, ... in its folder)."""
    folder = quest_file(book, 1).parent
    return len(list(folder.glob("quest*.json"))) if folder.is_dir() else 0


def quest_book_size(book: str | None) -> int:
    """How many quests the printed quest book has (data/sets.json questBook.quests; else the ones transcribed)."""
    qb = (_sets().get(book or BASE) or {}).get("questBook") or {}
    return int(qb.get("quests") or quest_count(book))


def quests_ready(book: str | None) -> list[int]:
    """The quests of a book that are transcribed and can be played, in order."""
    return [n for n in range(1, quest_book_size(book) + 1) if quest_file(book, n).exists()]


def quest_book_title(book: str | None) -> str:
    s = _sets().get(book or BASE) or {}
    return str((s.get("questBook") or {}).get("title") or s.get("title") or book)


def public() -> list[dict[str, Any]]:
    """The sets for the board's screens: titles, heroes, whether it has a quest book (nothing secret)."""
    return [{"id": sid, "title": s["title"], "heroes": list(s.get("heroes", [])),
             "questBook": (s.get("questBook") or {}).get("title")} for sid, s in _sets().items()]

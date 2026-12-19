"""Card data from data/cards.json, loaded once. Card text and the few fields the rules need.

What it owns: reading the file and simple lookups (by name, by deck, a spell's school, a treasure card's
type), card properties the rules ask for (:func:`flag`: ``passive`` artifacts that work while carried,
``rusts`` for the metal swords the Rust spell destroys, ``atDeath`` for the healing spells a fallen hero may
cast), the board's animation for a spell (``fx``: "fireball", "fireWrath", "heal"; :func:`fx_of`, sent as a
"spell" fx event by hqgm.rules.spells), and one name normalisation (:func:`norm`). What it does not own: what a
card does (the handler registries in hqgm.rules.spells and items, and hqgm.rules.search), and which set a card
belongs to (hqgm.sets: :func:`in_play` asks it).

Card names in game/state are the display names exactly as in cards.json, curly apostrophes included
("Wizard’s Cloak"). Lookups accept either apostrophe, so a name typed by Claude or a player still matches.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import sets

CARDS_FILE = Path(__file__).resolve().parent.parent / "data" / "cards.json"
DECKS = ("treasure", "spells", "abilities", "dreadSpells", "armory", "artifacts")


def in_play(card: dict[str, Any], set_ids: Iterable[str] | None = None) -> bool:
    """Is this printing part of a set being played: one of ``set_ids`` (a campaign's sets, hqgm.sets.enabled),
    or with None any set in data/sets.json? Expansion cards already in cards.json that belong to no set yet
    (2022 and later, Dave, 24 Nov 2026) are never in play."""
    sid = sets.set_of_card(card)
    return sid is not None and (set_ids is None or sid in set_ids)


@lru_cache(maxsize=1)
def all_cards() -> dict[str, Any]:
    return json.loads(CARDS_FILE.read_text(encoding="utf-8"))


def fx_of(name: str, deck: str | None = None) -> str | None:
    """The board's animation for this card (its ``fx`` in cards.json), or None."""
    c = find(name, deck)
    fx = c.get("fx") if c else None
    return fx if isinstance(fx, str) else None


def norm(name: str) -> str:
    """A card name for comparing: curly apostrophes and quotes made straight ("Wizard’s Cloak" and
    "Wizard's Cloak" are the same card)."""
    return name.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"').strip()


def find(name: str, deck: str | None = None) -> dict[str, Any] | None:
    """First card with this name (in ``deck`` if given), apostrophes either way.
    Also matches variant deck names like ``"Gold Coins (15)"`` or ``"Hazard! (pit)"``."""
    key = norm(name)
    for d in ([deck] if deck else DECKS):
        for c in all_cards().get(d, []):
            cname = norm(c.get("name", ""))
            variant = c.get("variant")
            if variant and norm(f"{cname} ({variant})") == key:
                return dict(c, deck=d)
            if cname == key:
                return dict(c, deck=d)
    return None


def flag(name: str | None, prop: str, deck: str | None = None) -> bool:
    """Is this card's ``prop`` set in cards.json (``passive``, ``rusts``, ``atDeath``)? False for no card."""
    c = find(name, deck) if name else None
    return bool(c and c.get(prop))


def names(deck: str) -> list[str]:
    seen: list[str] = []
    for c in all_cards().get(deck, []):
        if c["name"] not in seen:
            seen.append(c["name"])
    return seen


def treasure_type(card_name: str) -> str | None:
    """gold, potion, hazard or wandering_monster. Accepts variant deck names like "Hazard! (pit)"."""
    c = find(card_name, "treasure") or find(card_name.split(" (")[0], "treasure")
    return c.get("type") if c else None


def treasure_gold(card_name: str) -> int:
    c = find(card_name, "treasure") or find(card_name.split(" (")[0], "treasure")
    return int((c or {}).get("gold") or 0)


def abilities_for(hid: str) -> list[dict[str, Any]]:
    """All starter ability cards belonging to hero ``hid``."""
    return [dict(c, deck="abilities") for c in all_cards().get("abilities", []) if c.get("hero") == hid]

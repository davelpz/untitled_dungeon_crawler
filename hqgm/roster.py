"""Heroes and monsters as data: data/heroes.json and data/monsters.json, loaded once.

What it owns: reading the two files and simple lookups. A hero's character card (label, token, base
HP/Movement/Accuracy/Power/Evasion/Armor, starting gear, spell school count, abilities) and the default
party; a monster type's stat card, display name, token letters and tags (``undead``). Adding a hero or a
monster type is a data change: no rules code names one.

What it does not own: what the numbers mean in play (hqgm.rules), the printed board (hqgm.board), cards
(hqgm.cards), which set a hero or monster type comes from (hqgm.sets), and who is in the current party (the
campaign's ``party``, hqgm.rules.campaign).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import sets
from .rules.schema import Monster

DATA = Path(__file__).resolve().parent.parent / "data"
# The core numeric attributes of every hero and monster (docs/GDD.md sections 2, 7, 8).
STAT_KEYS = ("hp", "movement", "accuracy", "power", "evasion", "armor")


@lru_cache(maxsize=1)
def _heroes() -> dict[str, dict[str, Any]]:
    data = json.loads((DATA / "heroes.json").read_text(encoding="utf-8"))
    return {h["id"]: h for h in data["heroes"]}


@lru_cache(maxsize=1)
def _monsters() -> dict[str, dict[str, Any]]:
    data = json.loads((DATA / "monsters.json").read_text(encoding="utf-8"))
    return {m["id"]: m for m in data["monsters"]}


# ----- heroes -----

def default_party(set_ids: list[str] | None = None) -> list[str]:
    """The heroes a new campaign starts with, in turn order: the first four heroes of ``set_ids``."""
    return [h for h in sets.heroes(set_ids or [sets.BASE]) if h in _heroes()][:4]


def hero(hid: str) -> dict[str, Any]:
    """A hero's character card. Raises KeyError for an unknown id."""
    return _heroes()[hid]


def hero_base_stats(hid: str) -> dict[str, int]:
    """Base (unequipped) hp, movement, accuracy, power, evasion, armor for hero ``hid``."""
    h = _heroes()[hid]
    return {k: int(h[k]) for k in STAT_KEYS}


def hero_starting_gear(hid: str) -> dict[str, str]:
    """Quest 1 starting equipped gear by slot (e.g. ``{"mainHand": "Shortsword"}``)."""
    h = _heroes()[hid]
    return dict(h.get("startingGear") or {})


def hero_label(hid: str | None) -> str:
    """"Barbarian" for "barbarian"; an unknown id (an ally such as "ragnar") comes back as is."""
    h = _heroes().get(hid or "")
    return h["label"] if h else (hid or "")


def hero_ids() -> list[str]:
    """Every hero id of every set, in file order."""
    return list(_heroes())


def spell_school_count(hid: str) -> int:
    """How many elemental spell schools this hero selects at quest start (Wizard: 3, Elf: 1, others: 0)."""
    h = _heroes().get(hid)
    return int(h.get("spellSchoolCount") or 0) if h else 0


def spell_schools(hid: str) -> list[str]:
    """Default elemental spell schools for a hero; empty for non-casters."""
    h = _heroes().get(hid)
    return list(h.get("spellSchools") or []) if h else []


def hero_abilities(hid: str) -> list[str]:
    """Starter hero ability names for hero ``hid``."""
    h = _heroes().get(hid)
    return list(h.get("abilities") or []) if h else []


def has_ability(hid: str, ability: str) -> bool:
    """Does the hero's card give them ``ability`` (case-insensitive; also maps legacy ``"disarm"`` to
    ``"Dungeon Delver"`` during migration)?"""
    h = _heroes().get(hid)
    if h is None:
        return False
    abilities = [a.lower() for a in (h.get("abilities") or [])]
    key = ability.lower()
    if key == "disarm":
        return "dungeon delver" in abilities or "disarm" in abilities
    return key in abilities


# ----- monsters -----

def monster_types() -> list[str]:
    return list(_monsters())


def is_monster_type(kind: str | None) -> bool:
    return (kind or "") in _monsters()


def monster_stats(kind: str) -> dict[str, int]:
    """Base hp, movement, accuracy, power, evasion, armor from the monster's stat card.
    Raises KeyError for an unknown type."""
    m = _monsters()[kind]
    return {k: int(m[k]) for k in STAT_KEYS}


def monster_type_name(kind: str) -> str:
    """"Dread Warrior" for "dread_warrior"; an unknown type comes back as is."""
    m = _monsters().get(kind)
    return m["name"] if m else kind


def monster_name(m: Mapping[str, Any]) -> str:
    """A monster on the board: its own name if the quest gave it one (Verag), else its type's name."""
    return m.get("name") or monster_type_name(m.get("t") or "monster")


def the_monster(m: Mapping[str, Any]) -> str:
    """A monster in the middle of a sentence: "Balur" for one with a name of its own, "the Orc" for one without,
    and "the Witch Lord" for one whose name is a title (``titled`` in the quest file)."""
    name = monster_name(m)
    return name if m.get("name") and not m.get("titled") else f"the {name}"


def The_monster(m: Mapping[str, Any]) -> str:  # noqa: N802 (reads as the sentence it starts, like figures.The)
    """A monster at the start of a sentence: "Balur", "The Orc", "The Witch Lord"."""
    text = the_monster(m)
    return text[0].upper() + text[1:]


def new_monster(
    kind: str,
    mid: str,
    x: int,
    y: int,
    name: str | None = None,
    overrides: Mapping[str, Any] | None = None,
) -> Monster:
    """Build a game/state monster record from its stat card, applying any quest-specific stat overrides.
    Raises KeyError for an unknown type."""
    st = monster_stats(kind)
    if overrides:
        for k in STAT_KEYS:
            if isinstance(overrides.get(k), int):
                st[k] = int(overrides[k])
    max_hp = int(overrides["maxHp"]) if overrides and isinstance(overrides.get("maxHp"), int) else st["hp"]
    return {
        "id": mid,
        "t": kind,
        "x": x,
        "y": y,
        "name": name,
        "hp": st["hp"],
        "maxHp": max_hp,
        "movement": st["movement"],
        "accuracy": st["accuracy"],
        "power": st["power"],
        "evasion": st["evasion"],
        "armor": st["armor"],
    }


def has_tag(kind: str | None, tag: str) -> bool:
    """Is this monster type tagged ``tag`` (``undead``)?"""
    m = _monsters().get(kind or "")
    return m is not None and tag in (m.get("tags") or [])


# ----- for the board -----

def public_catalog() -> dict[str, Any]:
    """What the board needs to draw and label figures (/api/roster): no secrets."""
    return {
        "heroes": {
            hid: {
                k: h.get(k)
                for k in ("label", "init", "color", "role", "spellSchoolCount", "spellSchools", "abilities", *STAT_KEYS)
            }
            for hid, h in _heroes().items()
        },
        "monsters": {
            mid: {"name": m["name"], "abbr": m["abbr"], **{k: m[k] for k in STAT_KEYS}}
            for mid, m in _monsters().items()
        },
    }

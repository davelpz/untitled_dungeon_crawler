"""Card behaviour as handlers plus data (issue #3): name lookups, card properties, and every card in play has
a handler, so a new card shows up here until it gets one."""

from __future__ import annotations

import pytest
from rigs import QUEST, turn_of

from hqgm import cards
from hqgm.rules import Illegal
from hqgm.rules.items import ITEMS, WORN_SLOTS, use_item
from hqgm.rules.spells import DREAD_SPELLS, HERO_SPELLS


def test_names_match_with_either_apostrophe():
    assert cards.norm("Wizard’s Cloak") == cards.norm("Wizard's Cloak") == "Wizard's Cloak"
    assert cards.find("Wizard's Cloak")["name"] == "Wizard’s Cloak"      # the display name stays as printed
    assert cards.find("Orc's Bane", "artifacts")


def test_card_properties_come_from_cards_json():
    assert all(cards.flag(s, "rusts", "armory") for s in ("Broadsword", "Shortsword"))
    assert not cards.flag("Dagger", "rusts") and not cards.flag("Spirit Blade", "rusts")
    assert cards.find("Wizard's Cloak", "artifacts")["slot"] == "body"
    assert not cards.flag("Ring of Return", "passive")
    assert cards.flag("Potion of Healing", "atDeath", "treasure")
    assert not cards.flag(None, "passive") and not cards.flag("No Such Card", "passive")


def _in_play(deck: str) -> set[str]:
    return {c["name"] for c in cards.all_cards()[deck] if cards.in_play(c)}


def test_every_spell_card_in_play_has_a_handler():
    assert {cards.norm(n) for n in _in_play("spells")} <= set(HERO_SPELLS)
    assert {cards.norm(n) for n in _in_play("dreadSpells")} <= set(DREAD_SPELLS)


def test_every_usable_item_in_play_has_a_handler():
    """Potions, Holy Water and the artifacts that are invoked. Passive and worn cards are never used; the
    Tool Kit works through disarm (hqgm.rules.traps)."""
    usable = set()
    for deck in ("treasure", "armory", "artifacts"):
        for c in cards.all_cards()[deck]:
            if not cards.in_play(c) or c.get("passive") or c.get("slot") in WORN_SLOTS or c["name"] == "Tool Kit":
                continue
            if deck == "treasure" and c.get("type") != "potion":
                continue
            usable.add(cards.norm(c["name"]))
    assert usable <= set(ITEMS), usable - set(ITEMS)


def test_a_passive_card_is_refused_whatever_the_apostrophe():
    s = turn_of("wizard")
    s["items"] = {"wizard": ["Wizard’s Cloak"]}
    with pytest.raises(Illegal, match="equip it into an active slot"):
        use_item(s, QUEST, "wizard", "Wizard’s Cloak", None, 1, 0)


def test_an_unknown_card_needs_a_ruling_and_changes_nothing():
    s = turn_of("barbarian")
    s["items"] = {"barbarian": ["Mystery Brew"]}
    assert "needs_ruling" in use_item(s, QUEST, "barbarian", "Mystery Brew", None, 1, 0)
    assert s["items"]["barbarian"] == ["Mystery Brew"]

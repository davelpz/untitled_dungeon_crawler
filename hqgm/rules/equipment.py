"""Equipment slots, additive stat modifiers, backpack swaps, and Quest 6's taken equipment (docs/GDD.md section 5).

4 Active Equipment Slots:
* ``mainHand``: Primary weapons (swords, axes, bows, staves, daggers).
* ``offHand``: Shields or parrying weapons (automatically vacated when wielding a 2-Hand weapon).
* ``body``: Armor or robes.
* ``accessory``: Rings, amulets, talismans, or relics (e.g. Ring of Protection, Arcane Talisman).

Additive stats: Total Stat = Hero Base (data/heroes.json) + Active Slot Modifiers + Active Effects.
Unequipped gear, consumables, and Toolkit live in the hero's uncapped Backpack (``state["items"][hid]``).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast

from .. import cards, roster
from ..board import layout_for
from . import Illegal
from . import effects as fx_
from .figures import The
from .reveal import log
from .schema import EquipmentSlots, GameState, Hero, Quest

ACTIVE_SLOTS: tuple[str, ...] = ("mainHand", "offHand", "body", "accessory")
STAT_MOD_KEYS = ("accuracy", "power", "evasion", "armor", "movement")


def item_card(name: str | None) -> dict[str, Any]:
    """Look up an item in the armory or artifacts catalog."""
    if not name:
        return {}
    return cards.find(name, "armory") or cards.find(name, "artifacts") or {}


def slot_of(name: str) -> str | None:
    """Which active equipment slot ``name`` fits in (mainHand/offHand/body/accessory), or None."""
    s = item_card(name).get("slot")
    return str(s) if s in ACTIVE_SLOTS else None


def is_two_handed(name: str | None) -> bool:
    return bool(name and item_card(name).get("twoHanded"))


def hero_slots(h: Mapping[str, Any]) -> EquipmentSlots:
    """Normalized 4-slot dict for a Hero or CampaignHero."""
    raw = h.get("slots") or {}
    return {
        "mainHand": raw.get("mainHand"),
        "offHand": raw.get("offHand"),
        "body": raw.get("body"),
        "accessory": raw.get("accessory"),
    }


def has_two_handed_conflict(slots: EquipmentSlots, slot: str, item: str) -> bool:
    """True when equipping ``item`` in ``slot`` conflicts with a 2-Hand weapon or an occupied Off-Hand."""
    return (
        (slot == "mainHand" and is_two_handed(item) and bool(slots.get("offHand")))
        or (slot == "offHand" and is_two_handed(slots.get("mainHand")))
    )


def apply_slot_equip(slots: EquipmentSlots, bag: list[str], item: str, slot: str) -> list[str]:
    """Move ``item`` from ``bag`` into ``slots[slot]``, returning any displaced item(s) to ``bag``.
    Handles 2-Hand Main Hand / Off-Hand swaps automatically. Mutates ``slots`` and ``bag`` in place."""
    slots_d = cast(dict[str, str | None], slots)
    displaced: list[str] = []
    bag.remove(item)
    if slots_d.get(slot):
        displaced.append(str(slots_d[slot]))
    slots_d[slot] = item
    if slot == "mainHand" and is_two_handed(item) and slots.get("offHand"):
        displaced.append(str(slots["offHand"]))
        slots["offHand"] = None
    elif slot == "offHand" and is_two_handed(slots.get("mainHand")):
        displaced.append(str(slots["mainHand"]))
        slots["mainHand"] = None
    bag.extend(displaced)
    return displaced


def backpack_of(state: GameState, hid: str) -> list[str]:
    """The hero's uncapped Backpack (stored in ``state['items'][hid]``)."""
    return state.setdefault("items", {}).setdefault(hid, [])


def effective_stats(hid: str, h: Hero) -> dict[str, int]:
    """Compute Total Stat = Hero Base + Equipped Slot Modifiers + Active Effects (GDD sections 5, 10, 12, 13)."""
    st = roster.hero_base_stats(hid)
    if not taken(h):
        slots_d = cast(dict[str, str | None], hero_slots(h))
        thrown = set(h.get("thrownWeapons") or [])
        for slot_name in ACTIVE_SLOTS:
            item = slots_d.get(slot_name)
            if not item or (slot_name == "mainHand" and item in thrown):
                continue
            card = item_card(item)
            for k in STAT_MOD_KEYS:
                st[k] += int(card.get(k) or 0)
            st["hp"] += int(card.get("hpBonus") or 0)

    # Active combat/buff effects on the hero:
    for e in fx_.effects(h):
        kind = e.get("kind")
        if kind == "rockSkin":
            st["armor"] += int(e.get("n") or 2)
        elif kind == "defenseBuff":
            st["evasion"] += int(e.get("evasion") or 2)
            st["armor"] += int(e.get("armor") or 1)
        elif kind == "evasionPenalty":
            st["evasion"] -= int(e.get("n") or 0)

    st["movement"] = max(1, st["movement"])
    st["power"] = max(1, st["power"])
    st["evasion"] = max(1, st["evasion"])
    st["armor"] = max(0, st["armor"])
    return st


def sync_stats(hid: str, h: Hero, *, full_heal: bool = False) -> dict[str, int]:
    """Recompute and write derived stats onto hero ``h``. Keeps ``hp`` bounded by ``maxHp`` and mirrors
    ``weapon`` / ``diagonal`` from ``slots['mainHand']``."""
    hd = cast(dict[str, Any], h)
    st = effective_stats(hid, h)
    old_max = int(hd["maxHp"]) if "maxHp" in hd else st["hp"]
    new_max = st["hp"]
    hd["maxHp"] = new_max
    if full_heal or "hp" not in hd:
        hd["hp"] = new_max
    else:
        delta = new_max - old_max
        cur = int(hd["hp"])
        if delta > 0 and hd.get("alive", True):
            cur += delta
        hd["hp"] = max(0, min(cur, new_max))

    hd["movement"] = st["movement"]
    hd["accuracy"] = st["accuracy"]
    hd["power"] = st["power"]
    hd["evasion"] = st["evasion"]
    hd["armor"] = st["armor"]

    # Keep mainHand weapon helpers synced for UI & legacy callers:
    main = hero_slots(h).get("mainHand")
    hd["weapon"] = main
    wcard = item_card(main) if main else {}
    if wcard.get("diagonal"):
        hd["diagonal"] = True
    else:
        hd.pop("diagonal", None)
    return st


def equip_refusal(state: GameState, hid: str, item: str) -> str | None:
    """Why hero ``hid`` cannot equip ``item`` from their Backpack right now, or None."""
    h = state["heroes"][hid]
    slot = slot_of(item)
    if not slot:
        return f"{item} cannot be equipped in an active equipment slot."
    if item not in backpack_of(state, hid):
        return f"{The(hid, state)} does not have {item} in their Backpack."
    card = item_card(item)
    if hid in (card.get("notFor") or []):
        return f"{The(hid, state)} may not use {item}."
    if taken(h):
        return f"{The(hid, state)} cannot use any equipment until they collect their own."
    thrown = set(h.get("thrownWeapons") or [])
    main = hero_slots(h).get("mainHand")
    if main and main in thrown and (slot == "mainHand" or (slot == "offHand" and is_two_handed(main))):
        return f"{The(hid, state)}'s {main} was thrown and cannot be swapped until recovered out of combat."
    return None


def equip_from_backpack(state: GameState, hid: str, item: str) -> str:
    """Move ``item`` from the hero's Backpack into its active slot, returning any displaced item(s) to the
    Backpack (including Off-Hand when equipping a 2-Hand weapon, or a 2-Hand Main Hand when equipping an
    Off-Hand shield). Recomputes stats. Does not check/spend Actions (callers handle Action cost)."""
    if why := equip_refusal(state, hid, item):
        raise Illegal(why)
    h = state["heroes"][hid]
    slots = hero_slots(h)
    bag = backpack_of(state, hid)
    slot = slot_of(item)
    assert slot is not None

    displaced = apply_slot_equip(slots, bag, item, slot)
    h["slots"] = slots
    sync_stats(hid, h)
    tail = f" (returned {', '.join(displaced)} to Backpack)" if displaced else ""
    line = f"{The(hid, state)} equips {item}{tail}."
    log(state, line)
    return line


def unequip_slot(state: GameState, hid: str, slot: str) -> str:
    """Move the item in active slot ``slot`` back to the hero's Backpack and recompute stats."""
    if slot not in ACTIVE_SLOTS:
        raise Illegal(f"Unknown equipment slot {slot!r}.")
    h = state["heroes"][hid]
    if taken(h):
        raise Illegal(f"{The(hid, state)} cannot use any equipment until they collect their own.")
    slots = hero_slots(h)
    slots_d = cast(dict[str, str | None], slots)
    item = slots_d.get(slot)
    if not item:
        raise Illegal(f"{The(hid, state)} has nothing equipped in {slot}.")
    if item in (h.get("thrownWeapons") or []):
        raise Illegal(f"{The(hid, state)}'s {item} was thrown and cannot be unequipped until recovered out of combat.")
    slots_d[slot] = None
    h["slots"] = slots
    backpack_of(state, hid).append(str(item))
    sync_stats(hid, h)
    line = f"{The(hid, state)} unequips {item} into their Backpack."
    log(state, line)
    return line


def set_talisman_mode(state: GameState, hid: str, mode: str) -> str:
    """Toggle Arcane Talisman mode between ``"accuracy"`` (+1 Accuracy to spells) and ``"power"`` (+1d6 Power)."""
    if mode not in ("accuracy", "power"):
        raise Illegal('Arcane Talisman mode must be "accuracy" or "power".')
    h = state["heroes"][hid]
    if hero_slots(h).get("accessory") != "Arcane Talisman":
        raise Illegal(f"{The(hid, state)} does not have an Arcane Talisman equipped.")
    h["talismanMode"] = mode
    bonus = "+1 Accuracy" if mode == "accuracy" else "+1d6 Power"
    line = f"{The(hid, state)} tunes their Arcane Talisman to {mode} ({bonus} to spells)."
    log(state, line, True)
    return line


def talisman_bonus(h: Hero) -> tuple[int, int]:
    """Return ``(spell_accuracy_bonus, spell_power_bonus)`` from equipped Accessory."""
    acc = hero_slots(h).get("accessory")
    if not acc or taken(h):
        return 0, 0
    if acc == "Arcane Talisman":
        return (0, 1) if h.get("talismanMode") == "power" else (1, 0)
    card = item_card(acc)
    return int(card.get("spellAccuracyBonus") or 0), int(card.get("spellPowerBonus") or 0)


# ----- Quest 6: equipment taken until found -----

def taken(h: Hero) -> bool:
    """Is this hero's equipment taken (and not collected yet)?"""
    return bool(h.get("taken"))


def take(state: GameState, quest: Quest) -> None:
    """At the start of a quest with ``equipmentTaken`` (Quest 6): stash every hero's active slots & backpack
    into ``taken`` and leave them fighting bare-handed at base stats until found."""
    if not quest.get("equipmentTaken"):
        return
    items = state.setdefault("items", {})
    for hid, hero in state["heroes"].items():
        if taken(hero):
            continue
        h = cast(dict[str, Any], hero)
        h["taken"] = {
            "slots": hero_slots(hero),
            "items": list(items.get(hid) or []),
            "talismanMode": h.get("talismanMode", "accuracy"),
        }
        h["slots"] = {"mainHand": None, "offHand": None, "body": None, "accessory": None}
        h["thrownWeapons"] = []
        items[hid] = []
        sync_stats(hid, hero)


def give_back(state: GameState, hid: str) -> list[str]:
    """Hero ``hid`` collects their taken equipment and restores their slots + backpack."""
    hero = state["heroes"][hid]
    h = cast(dict[str, Any], hero)
    stashed = h.pop("taken", None)
    if not stashed:
        return []
    h["slots"] = dict(stashed.get("slots") or {})
    if stashed.get("talismanMode"):
        h["talismanMode"] = stashed["talismanMode"]
    bag = state.setdefault("items", {})
    bag[hid] = list(stashed.get("items") or []) + list(bag.get(hid) or [])
    sync_stats(hid, hero)
    restored = [str(v) for v in hero_slots(hero).values() if v] + list(stashed.get("items") or [])
    return restored


def found(state: GameState, room: str | None) -> list[str]:
    """The equipment has been found in ``room`` (Quest 6 ``findEquipment`` effect)."""
    if not room:
        return []
    state["equipmentRoom"] = room
    log(state, "The heroes' equipment is found! Each hero collects their own by entering this room.", True)
    return collect(state)


def collect(state: GameState) -> list[str]:
    """Every living hero who stands in ``equipmentRoom`` gets their taken equipment back."""
    room = state.get("equipmentRoom")
    if not room:
        return []
    layout = layout_for(state)
    out = []
    for hid, h in state["heroes"].items():
        if taken(h) and h.get("alive") and layout.reg(h["x"], h["y"]) == room:
            give_back(state, hid)
            log(state, f"{The(hid, state)} collects their equipment"
                + (" and can cast spells again." if roster.spell_school_count(hid) else "."), True)
            out.append(hid)
    return out


def kit(state: GameState, hid: str) -> dict[str, Any]:
    """What the hero owns in this quest (collected or still stashed in ``taken``), for campaign end_quest."""
    h = state["heroes"][hid]
    carried = list((state.get("items") or {}).get(hid, []))
    t = h.get("taken")
    if not t:
        return {
            "slots": hero_slots(h),
            "backpack": carried,
            "talismanMode": h.get("talismanMode", "accuracy"),
        }
    return {
        "slots": dict(t.get("slots") or {}),
        "backpack": list(t.get("items") or []) + carried,
        "talismanMode": t.get("talismanMode", "accuracy"),
    }


def spell_block(h: Hero, hid: str) -> str | None:
    if taken(h):
        return f"{The(hid, {'heroes': {hid: h}})} cannot cast spells until they collect their equipment."
    return None


def item_block(h: Hero, hid: str) -> str | None:
    if taken(h):
        return f"{The(hid, {'heroes': {hid: h}})} cannot use any equipment until they collect their own."
    return None


def armor_pieces(h: Hero) -> list[str]:
    """Equipped non-weapon protective items (body/offHand/accessory)."""
    slots = hero_slots(h)
    return [str(slots[k]) for k in ("body", "offHand", "accessory") if slots.get(k)]

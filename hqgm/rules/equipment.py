"""Equipment taken until it is found (issue #41, Quest 6: Legacy of the Orc Warlord).

Quest 6 starts with the heroes in Grak's cell, robbed: "They may not use any equipment (weapons, armor,
potions, etc.) or cast any spells until they locate their equipment. A hero with no weapons or armor rolls 1
Attack die and 2 Defend dice." Note A: the equipment is in a cupboard; "When the room is searched for
treasure, the equipment is found. Each remaining hero must then enter the room to collect their belongings."

In the quest file:
* ``"equipmentTaken": {"attack": 1, "defend": 2}`` takes every hero's kit at the start, and gives them those
  dice instead (the Quest Book's numbers, so no rules code names them);
* a note runs ``{"do": "findEquipment"}`` (hqgm.rules.events), normally a treasure note with ``once``: the
  equipment is found in that note's room (game/state ``equipmentRoom``).

In game/state, a robbed hero carries their kit in ``heroes[id].taken`` (:func:`take`): weapons, the weapon in
hand, armor, items and the numbers that came from them (Attack, Defend, Body and Mind from artifacts, plate
mail's movement, a long weapon's diagonal). While ``taken`` is there the hero fights bare-handed, casts no
spells (:func:`spell_block`) and uses no items (:func:`item_block`), even ones found on the way, as the Quest
Book says "any equipment". Their spell cards stay theirs, uncast. Once the equipment is found, every living
hero who stands in that room gets theirs back (:func:`collect`, after every action through events.check).

Artifacts that work while carried (Wizard's Cloak, Ring of Fortitude, Talisman of Lore) change the hero's
Defend, Body and Mind. :func:`artifact_bonus` says by how much (hqgm.rules.campaign.hero_stats adds it at a
quest's start), and ``heroes[id].worn`` records what is already counted. One picked up mid-quest (a note's
``give``, a friend's ``give_item``, a GM adjustment) is put on by :func:`wear` after every action, and one given
away comes off. A robbed hero wears nothing, even an artifact found on the way, until they collect their kit.

Armor found or handed over mid-quest (Quest 7's Borin's Armor, a fallen friend's chain mail) is put on with
:func:`put_on`, on the hero's own turn and without using the action, as Quest 6's heroes put theirs back on
(Dave, 10 Dec 2026). The piece it replaces goes into the hero's items. ``heroes[id].armorPieces`` lists every
armor piece the hero wears (the campaign's ``armor``; ``armor`` is only the display text of the ones that
count), so the quest's end can carry the change home.

A hero who leaves the quest without collecting it still takes it home: :func:`kit` is what
hqgm.rules.campaign.end_quest reads. The Quest Book does not say otherwise; Zargon can rule it lost.

What it does not own: when a note runs (hqgm.rules.events), the campaign kit and its numbers
(hqgm.rules.campaign.hero_stats), and how the board shows it (web/js/board/hero.js).
"""

from __future__ import annotations

from typing import Any, cast

from .. import cards, roster
from ..board import reg
from . import Illegal
from .figures import The
from .reveal import log
from .schema import GameState, Hero, Quest

# What the kit changes on the hero record, saved in ``taken`` and put back by :func:`give_back`.
KIT_FIELDS = ("weapon", "weapons", "armor", "armorPieces", "attack", "defend", "moveDice", "diagonal", "spellRing",
              "worn")
ARMOR_SLOTS = ("armor", "helmet", "shield", "bracers")     # one piece per slot (the armory's rule)
BONUS_FIELDS = ("defend", "body", "mind")


def artifact_bonus(hid: str, items: list[str]) -> dict[str, int]:
    """What the carried artifacts add to the hero: extra Defend dice (``defendBonus``, the Wizard's Cloak) and
    an extra Body or Mind point (Ring of Fortitude, Talisman of Lore, which say so in their text). Only misc
    artifacts work by being carried, and only for a hero allowed to use them (``notFor``). Zero entries are
    left out, so an empty dict means nothing is worn."""
    out = {"defend": 0, "body": 0, "mind": 0}
    for it in items:
        art = cards.find(it, "artifacts")
        if not art or art.get("slot") != "misc" or hid in (art.get("notFor") or []):
            continue
        out["defend"] += int(art.get("defendBonus") or 0)
        if "Body Points by 1" in art.get("text", ""):
            out["body"] += 1
        if "Mind Points by 1" in art.get("text", ""):
            out["mind"] += 1
    return {k: v for k, v in out.items() if v}


def wear(state: GameState) -> list[str]:
    """Put on artifacts picked up mid-quest and take off ones given away: for every hero whose carried
    artifacts no longer match ``worn``, the difference goes onto Defend and onto Body and Mind (and their
    maximum; a Body point taken off cannot leave the hero above it). A save from before ``worn`` existed had
    its bonuses counted at the quest's start, so a hero without it just records what they carry. A robbed hero
    is skipped (their kit, ``worn`` included, is in ``taken``). Called after every action
    (hqgm.rules.events.check); returns who changed, for tests."""
    out = []
    bags = state.get("items") or {}
    for hid, hero in state["heroes"].items():
        if taken(hero):
            continue
        h = cast(dict[str, Any], hero)
        now = artifact_bonus(hid, list(bags.get(hid) or []))
        if "worn" not in h:
            h["worn"] = now
            continue
        was = h["worn"] or {}
        if now == was:
            continue
        for k in BONUS_FIELDS:
            more = now.get(k, 0) - was.get(k, 0)
            if not more:
                continue
            if k == "defend":
                h["defend"] = max(0, h.get("defend", 0) + more)
                continue
            top = "maxBody" if k == "body" else "maxMind"
            h[top] = h.get(top, h.get(k, 0)) + more
            h[k] = min(h.get(k, 0) + more, h[top]) if h.get("alive", True) else min(h.get(k, 0), h[top])
        h["worn"] = now
        log(state, f"{The(hid, state)} " + ("puts on" if any(now.get(k, 0) > was.get(k, 0) for k in BONUS_FIELDS)
                                           else "no longer wears") + " an artifact: Defend "
            f"{h['defend']}, Body {h.get('body')}/{h.get('maxBody')}, Mind {h.get('mind')}/{h.get('maxMind')}.", True)
        out.append(hid)
    return out


def taken(h: Hero) -> bool:
    """Is this hero's equipment taken (and not collected yet)?"""
    return bool(h.get("taken"))


def take(state: GameState, quest: Quest) -> None:
    """At the start of a quest with ``equipmentTaken``: every hero's kit goes into ``taken``, and they are left
    with the quest's bare dice, no weapon, no armor, no items, and the Body and Mind of their character card
    (an artifact's bonus point is in the cupboard too). Does nothing in other quests or to a hero already
    robbed, so calling it twice is safe."""
    bare = quest.get("equipmentTaken")
    if not bare:
        return
    items = state.setdefault("items", {})
    for hid, hero in state["heroes"].items():
        if taken(hero):
            continue
        h = cast(dict[str, Any], hero)        # the kit fields are read and written by name
        kit: dict[str, Any] = {k: h[k] for k in KIT_FIELDS if h.get(k) is not None}
        kit["weapons"] = list(h.get("weapons") or ([h["weapon"]] if h.get("weapon") else []))
        kit["items"] = list(items.get(hid) or [])
        kit.setdefault("worn", artifact_bonus(hid, kit["items"]))     # what the kit's numbers already count
        kit["maxBody"], kit["maxMind"] = h.get("maxBody", h.get("body", 0)), h.get("maxMind", h.get("mind", 0))
        card = roster.hero(hid)
        for k in KIT_FIELDS:
            h.pop(k, None)
        h["weapon"], h["weapons"], h["armor"], h["armorPieces"] = None, [], None, []
        h["attack"], h["defend"] = int(bare.get("attack", 1)), int(bare.get("defend", card["defend"]))
        h["maxBody"], h["maxMind"] = int(card["body"]), int(card["mind"])
        h["body"], h["mind"] = min(h.get("body", h["maxBody"]), h["maxBody"]), min(h.get("mind", h["maxMind"]), h["maxMind"])
        h["taken"] = kit
        items[hid] = []


def give_back(state: GameState, hid: str) -> list[str]:
    """Hero ``hid`` collects their equipment: the kit's numbers come back, the extra Body and Mind an artifact
    gives are added (wounds stay), and anything found on the way stays in the bag after their own items.
    Returns the names of what they got back, for the log."""
    h = cast(dict[str, Any], state["heroes"][hid])
    kit = h.pop("taken", None)
    if not kit:
        return []
    found_weapons = [w for w in (h.get("weapons") or []) if w not in kit["weapons"]]
    for k in KIT_FIELDS:
        h.pop(k, None)
        if kit.get(k) is not None:
            h[k] = kit[k]
    h["weapons"] = list(kit["weapons"]) + found_weapons
    h["weapon"] = kit.get("weapon")
    h["armor"] = kit.get("armor")
    for cur, top in (("body", "maxBody"), ("mind", "maxMind")):
        more = int(kit.get(top, h.get(top, 0))) - int(h.get(top, 0))
        h[top] = h.get(top, 0) + more
        if h.get("alive"):
            h[cur] = h.get(cur, 0) + more
    bag = state.setdefault("items", {})
    bag[hid] = list(kit.get("items") or []) + list(bag.get(hid) or [])
    return list(kit["weapons"]) + ([kit["armor"]] if kit.get("armor") else []) + list(kit.get("items") or [])


def found(state: GameState, room: str | None) -> list[str]:
    """The equipment has been found in ``room`` (the ``findEquipment`` effect). Every hero already there gets
    theirs at once; the rest when they come in. Returns who collected it now."""
    if not room:
        return []
    state["equipmentRoom"] = room
    log(state, "The heroes' equipment is found! Each hero collects their own by entering this room.", True)
    return collect(state)


def collect(state: GameState) -> list[str]:
    """Every living hero who stands in the room where the equipment was found, and has not collected theirs,
    gets it back. Called after every action (hqgm.rules.events.check); cheap when nothing is taken."""
    room = state.get("equipmentRoom")
    if not room:
        return []
    out = []
    for hid, h in state["heroes"].items():
        if taken(h) and h.get("alive") and reg(h["x"], h["y"]) == room:
            give_back(state, hid)
            log(state, f"{The(hid, state)} collects their equipment"
                + (" and can cast spells again." if roster.spell_schools(hid) else "."), True)
            out.append(hid)
    return out


def kit(state: GameState, hid: str) -> dict[str, Any]:
    """What the hero owns in this quest, collected or not: ``weapons``, ``weapon``, ``items`` (their own
    kit, if it is still in the cupboard, plus whatever they carry) and ``armor`` (the pieces worn; None in a
    game started before ``armorPieces`` existed, when the campaign's own list still holds). For the campaign
    at the quest's end."""
    h = state["heroes"][hid]
    carried = list((state.get("items") or {}).get(hid, []))
    weapons = list(h.get("weapons") or [])
    t = h.get("taken")
    if not t:
        return {"weapons": weapons, "weapon": h.get("weapon"), "items": carried, "armor": h.get("armorPieces")}
    return {"weapons": list(t.get("weapons") or []) + [w for w in weapons if w not in (t.get("weapons") or [])],
            "weapon": t.get("weapon"), "items": list(t.get("items") or []) + carried, "armor": t.get("armorPieces")}


def spell_block(h: Hero, hid: str) -> str | None:
    """Why the hero cannot cast a spell now, or None."""
    if taken(h):
        return f"{The(hid, {'heroes': {hid: h}})} cannot cast spells until they collect their equipment."
    return None


def item_block(h: Hero, hid: str) -> str | None:
    """Why the hero cannot use an item now, or None."""
    if taken(h):
        return f"{The(hid, {'heroes': {hid: h}})} cannot use any equipment until they collect their own."
    return None


# ----- armor put on mid-quest -----

def _armor_card(name: str) -> dict[str, Any]:
    return cards.find(name, "armory") or cards.find(name, "artifacts") or {}


def armor_pieces(h: Hero) -> list[str]:
    """The armor pieces the hero wears. A game started before ``armorPieces`` existed has only the display
    text, which leaves out a shield that does not count with the weapon in hand; good enough there."""
    if h.get("armorPieces") is not None:
        return list(h["armorPieces"])
    raw = h.get("armor")
    return [a for a in raw.split(", ") if a] if isinstance(raw, str) else []


def _set_pieces(h: dict[str, Any], pieces: list[str]) -> None:
    """Record the armor worn: ``armorPieces``, and ``armor``, the display text of the pieces that count (a
    shield does not with a Battle Axe or Staff in hand), as campaign.hero_stats writes it."""
    held = (cards.find(h["weapon"]) or {}) if h.get("weapon") else {}
    counted = [a for a in pieces if not (_armor_card(a).get("slot") == "shield" and "Shield" in (held.get("notWith") or []))]
    h["armorPieces"] = pieces
    h["armor"] = ", ".join(counted) or None


def take_off(hero: Hero, piece: str) -> bool:
    """Take ``piece`` off the armor the hero wears, for good (Rust destroys a helmet). Defend is the caller's
    to change. Returns False when the hero does not wear it."""
    pieces = armor_pieces(hero)
    if piece not in pieces:
        return False
    pieces.remove(piece)
    _set_pieces(cast(dict[str, Any], hero), pieces)
    return True


def wear_refusal(state: GameState, hid: str, item: str) -> str | None:
    """Why the hero cannot put on ``item`` now, or None. Only armor the hero carries and may use; not while
    their own equipment is taken (Quest 6); no shield with a weapon in hand that forbids one (Battle Axe,
    Staff: the armory's rule)."""
    h = state["heroes"][hid]
    card = _armor_card(item)
    if card.get("slot") not in ARMOR_SLOTS:
        return f"{item} is not armor."
    if item not in ((state.get("items") or {}).get(hid) or []):
        return f"{The(hid, state)} does not carry {item}."
    if hid in (card.get("notFor") or []):
        return f"{The(hid, state)} may not use {item}."
    if taken(h):
        return f"{The(hid, state)} cannot use any equipment until they collect their own."
    if item in armor_pieces(h):
        return f"{The(hid, state)} already wears {item}."
    held = h.get("weapon")
    if card["slot"] == "shield" and held and "Shield" in (cards.find(held) or {}).get("notWith", []):
        return f"No shield with the {held}."
    return None


def put_on(state: GameState, hid: str, item: str) -> str:
    """Put on armor the hero carries (Borin's Armor found in Quest 7). The piece worn in the same slot comes
    off into the hero's items. Defend changes by the difference, so spells and potions on top of it stay;
    plate mail's slow movement comes and goes with it. Returns the log line. Raises Illegal with the reason."""
    if why := wear_refusal(state, hid, item):
        raise Illegal(why)
    h = cast(dict[str, Any], state["heroes"][hid])
    slot = _armor_card(item)["slot"]
    pieces = armor_pieces(state["heroes"][hid])
    off = [a for a in pieces if _armor_card(a).get("slot") == slot]
    bag = state.setdefault("items", {}).setdefault(hid, [])
    bag.remove(item)
    bag.extend(off)
    pieces = [a for a in pieces if a not in off] + [item]
    h["defend"] = h.get("defend", 0) + int(_armor_card(item).get("defendBonus") or 0) \
        - sum(int(_armor_card(a).get("defendBonus") or 0) for a in off)
    if item == "Plate Mail":
        h["moveDice"] = 1                                   # 1 red die for movement (campaign.hero_stats)
    elif "Plate Mail" in off:
        h.pop("moveDice", None)
    _set_pieces(h, pieces)
    line = f"{The(hid, state)} puts on {item}" + (f" and takes off {', '.join(off)}" if off else "") \
        + f": Defend {h['defend']}."
    log(state, line)
    return line

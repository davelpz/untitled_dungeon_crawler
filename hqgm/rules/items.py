"""Consumables, usable relics, and handing items between heroes (docs/GDD.md sections 3, 5, 14).

GDD v1.4 Consumables:
* ``Potion of Healing`` (1 Action on turn, or Free at 0 HP to survive): restores 4 HP (capped at max HP).
* ``Heroic Brew`` (Free on your turn before attacking): +1 free Attack Action this turn.
* ``Potion of Strength`` (Free on your turn before attacking): +2d6 Power on your next attack.
* ``Potion of Defense`` (Free on your turn): +2 Evasion and +1 Armor until start of your next turn.

Relics & Quest Items:
* ``Elixir of Life``, ``Ring of Return``, ``Rod of Telekinesis``, and quest-specific ``questItems``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .. import cards
from ..roster import The_monster, the_monster
from . import Illegal, equipment, events, turns
from . import effects as fx_
from .figures import The, can_see, label, the
from .reveal import log, reveal_from
from .schema import GameState, Hero, Quest, QuestItem
from .turns import end_turn

NON_CONSUMABLE_SLOTS = (*equipment.ACTIVE_SLOTS, "gear")
WORN_SLOTS = NON_CONSUMABLE_SLOTS


def _spend(state: GameState, hero: str, item: str) -> None:
    """Move one copy of ``item`` from the hero's Backpack to itemsUsed."""
    items = state.setdefault("items", {}).setdefault(hero, [])
    items.remove(item)
    state.setdefault("itemsUsed", {}).setdefault(hero, []).append(item)


def _deck_of(item: str) -> str:
    c = cards.find(item)
    return c["deck"] if c else "treasure"


@dataclass
class ItemUse:
    state: GameState
    quest: Quest
    hero: str
    item: str
    target: str | None
    rev: int
    now: int
    caption: str = ""
    result: dict[str, Any] = field(default_factory=dict)

    @property
    def h(self) -> Hero:
        return self.state["heroes"][self.hero]

    @property
    def who(self) -> str:
        return label(self.hero, self.state)

    def on_turn(self, action: bool) -> None:
        """Refuse unless it is the hero's own turn (and if ``action``, they have an Action remaining)."""
        state = self.state
        if state.get("phase") != "heroes" or state.get("active") != self.hero:
            raise Illegal(f"{self.item} is used on {the(self.hero, self.state)}'s own turn.")
        if state.get("pending"):
            raise Illegal("Resolve the pending defense first.")
        if action:
            turns.require_action(state)


Handler = Callable[[ItemUse], "dict[str, Any] | None"]


@dataclass(frozen=True)
class ItemHandler:
    run: Handler
    fallen: bool = False
    target: str | None = None


ITEMS: dict[str, ItemHandler] = {}


def item(*names: str, fallen: bool = False, target: str | None = None) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        for n in names:
            ITEMS[cards.norm(n)] = ItemHandler(fn, fallen, target)
        return fn
    return deco


def use_item(state: GameState, quest: Quest, hero: str, item: str, target: str | None,
             rev: int, now: int) -> dict[str, Any]:
    """Use a consumable or relic from the hero's Backpack."""
    h = state["heroes"].get(hero)
    if h is None:
        raise Illegal(f"No hero {hero!r}.")
    if item not in (state.get("items") or {}).get(hero, []):
        raise Illegal(f"{The(hero, state)} does not carry {item} in their Backpack.")
    if (why := equipment.item_block(h, hero)):
        raise Illegal(why)
    card = cards.find(item) or {}
    if card.get("slot") in NON_CONSUMABLE_SLOTS:
        if card.get("slot") in equipment.ACTIVE_SLOTS:
            raise Illegal(f"{item} is gear—equip it into an active slot instead of consuming it.")
        raise Illegal(f"{item} works passively while carried in your Backpack.")
    handler = ITEMS.get(cards.norm(item))
    if h.get("escaped"):
        raise Illegal(f"{The(hero, state)} has escaped up the stairway and is no longer in the dungeon.")
    if not h.get("alive") and not (handler and handler.fallen):
        raise Illegal(f"{The(hero, state)} has fallen. Only a Potion of Healing works at 0 HP.")
    if handler is None and quest_item(quest, item) is not None:
        return _use_quest_item(state, quest, hero, item, rev, now)
    if handler is None:
        return {"needs_ruling": f"{item} is not handled by the server. Apply it with gm_adjust."}

    c = ItemUse(state, quest, hero, item, target, rev, now, caption=f"{The(hero, state)} uses {item}",
                result={"item": item, "hero": hero})
    early = handler.run(c)
    if early is not None:
        return early
    _spend(state, hero, item)
    state["reveal"] = {"id": f"r{rev}", "card": item, "deck": _deck_of(item), "hero": hero, "caption": c.caption,
                       "ts": now}
    log(state, f"{c.caption}.")
    return c.result


def quest_item(quest: Quest, item: str) -> QuestItem | None:
    return next((v for k, v in (quest.get("questItems") or {}).items() if cards.norm(k) == cards.norm(item)), None)


def _use_quest_item(state: GameState, quest: Quest, hero: str, item: str, rev: int,
                    now: int) -> dict[str, Any]:
    spec = quest_item(quest, item) or {}
    _spend(state, hero, item)
    log(state, f"{The(hero, state)} uses the {item}.")
    out = events.apply(state, quest, item, list(spec.get("do") or []), hero, {"id": f"s{rev}", "ts": now}, rev, now)
    h = state["heroes"][hero]
    if state.get("phase") == "heroes" and state.get("active") == hero and (why := fx_.disabled(h)):
        log(state, f"{The(hero, state)} {why}: their turn ends.")
        end_turn(state)
    return {"item": item, "hero": hero, "effects": out}


# ----- GDD v1.4 Consumables -----

@item("Potion of Healing", fallen=True)
def _potion_of_healing(c: ItemUse) -> None:
    """1 Action on your turn (restores 4 HP), or Free emergency save when reduced to 0 HP."""
    emergency = not c.h.get("alive")
    if not emergency:
        c.on_turn(action=True)
        turns.spend_action(c.state)
    c.result["healed"] = fx_.heal_hero(c.state, c.hero, 4, "Potion of Healing")
    c.caption = f"{The(c.hero, c.state)} drinks a Potion of Healing"


@item("Heroic Brew")
def _heroic_brew(c: ItemUse) -> None:
    """Free when used on your turn before attacking: +1 free Attack Action this turn."""
    c.on_turn(action=False)
    turn = c.state["turn"]
    turn["freeAttacks"] = int(turn.get("freeAttacks") or 0) + 1
    c.result["freeAttacks"] = turn["freeAttacks"]
    c.caption = f"{The(c.hero, c.state)} drinks Heroic Brew (+1 free Attack this turn)"


@item("Potion of Strength")
def _potion_of_strength(c: ItemUse) -> None:
    """Free when used on your turn before attacking: +2d6 Power on your next attack."""
    c.on_turn(action=False)
    fx_.add(c.h, "powerBonus", c.item, n=2)
    c.caption = f"{The(c.hero, c.state)} drinks Potion of Strength (+2d6 Power on next attack)"


@item("Potion of Defense")
def _potion_of_defense(c: ItemUse) -> None:
    """Free on your turn: +2 Evasion and +1 Armor until the start of your next turn."""
    c.on_turn(action=False)
    fx_.add(c.h, "defenseBuff", c.item, evasion=2, armor=1)
    equipment.sync_stats(c.hero, c.h)
    c.caption = f"{The(c.hero, c.state)} drinks Potion of Defense (+2 Evasion, +1 Armor until next turn)"


# ----- Relics (kept for adapted quests 1-14) -----

@item("Elixir of Life", target="fallen")
def _elixir_of_life(c: ItemUse) -> None:
    c.on_turn(action=True)
    t = c.state["heroes"].get(c.target or "")
    if not t or t.get("alive") or t.get("escaped"):
        raise Illegal("Elixir of Life brings back a fallen hero: give that hero as the target.")
    top = int(t["maxHp"]) if "maxHp" in t else int(t.get("maxBody") or 8)
    t["hp"], t["alive"] = top, True
    if "body" in t:
        t["body"] = top
    turns.spend_action(c.state)
    log(c.state, f"Elixir of Life: {the(c.target, c.state)} returns at full HP ({top}).", True)
    c.caption += f" on {the(c.target, c.state)}"
    c.result["target"] = c.target


@item("Ring of Return")
def _ring_of_return(c: ItemUse) -> None:
    c.on_turn(action=True)
    state, h = c.state, c.h
    st = (state.get("board") or {}).get("stairs") or c.quest["stairs"]
    moved = [hid for hid, t in state["heroes"].items()
             if t.get("alive") and (hid == c.hero or can_see(state, c.quest, (h["x"], h["y"]), (t["x"], t["y"])))]
    for hid in moved:
        state["heroes"][hid]["x"], state["heroes"][hid]["y"] = st["x"], st["y"]
    if moved:
        reveal_from(state, c.quest, st["x"], st["y"])
    turns.spend_action(state)
    log(state, f"Ring of Return: {', '.join(label(x, state) for x in moved)} vanish and reappear on the stairway.", True)
    c.result["returned"] = moved


@item("Rod of Telekinesis", target="monster")
def _rod_of_telekinesis(c: ItemUse) -> None:
    c.on_turn(action=True)
    state = c.state
    m = (state.get("monsters") or {}).get(c.target or "")
    if not m:
        raise Illegal("The Rod of Telekinesis needs a monster on the board as the target.")
    if not can_see(state, c.quest, (c.h["x"], c.h["y"]), (m["x"], m["y"])):
        raise Illegal(f"{The(c.hero, state)} cannot see {the_monster(m)}.")
    m["actionsPenalty"] = int(m.get("actionsPenalty") or 0) + 1
    turns.spend_action(state)
    log(state, f"{The_monster(m)} is staggered by magical force and loses 1 Action on its next turn.", True)
    c.caption += f" on {the_monster(m)}"
    c.result.update(target=c.target, staggered=True)


# ----- handing items over -----

def give_item(state: GameState, giver: str, to: str, item: str) -> None:
    """Hand an item from ``giver``'s Backpack (or active slot) to ``to``'s Backpack. Free on giver's turn."""
    if state.get("phase") != "heroes" or state.get("active") != giver:
        raise Illegal(f"Items are given on the giver's own turn (it is not {the(giver, state)}'s turn).")
    if state.get("pending"):
        raise Illegal("Resolve the pending defense first.")
    if to == giver or to not in state["heroes"]:
        raise Illegal("Give it to another hero.")
    if not state["heroes"][to].get("alive"):
        raise Illegal(f"{The(to, state)} has fallen.")
    g, r = state["heroes"][giver], state["heroes"][to]
    if g.get("carrying") == item:
        if r.get("carrying"):
            raise Illegal(f"{The(to, state)} already carries a {r['carrying']}.")
        del g["carrying"]
        r["carrying"] = item
        equipment.sync_stats(giver, g)
        equipment.sync_stats(to, r)
        log(state, f"{The(giver, state)} gives {item} to {the(to, state)}.")
        return

    bag = equipment.backpack_of(state, giver)
    from_slot = None
    if item in bag:
        bag.remove(item)
    else:
        slots = equipment.hero_slots(g)
        from_slot = next((s for s in equipment.ACTIVE_SLOTS if slots.get(s) == item), None)
        if not from_slot:
            raise Illegal(f"{The(giver, state)} does not carry {item}.")
        if item in (g.get("thrownWeapons") or []):
            raise Illegal(f"{The(giver, state)}'s {item} was thrown and cannot be given away until recovered out of combat.")
        slots[from_slot] = None  # type: ignore[literal-required]
        g["slots"] = slots
        equipment.sync_stats(giver, g)

    equipment.backpack_of(state, to).append(item)
    log(state, f"{The(giver, state)} gives {item} to {the(to, state)}.")

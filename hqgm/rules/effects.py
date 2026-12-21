"""Effects on figures (DESIGN.md 4.3): what spells, potions and Dread spells leave behind on a hero or monster.

Each hero and monster may carry ``effects``: a list of ``{"kind": ..., "src": <card name>, ...}``. Kinds:

Heroes
* ``attackDice`` {n}: n extra combat dice on the next attack (Courage, Potion of Strength). Courage also has
  ``breakNoLos``: it ends the moment no monster is in the hero's line of sight.
* ``defendDice`` {n}: n extra dice on the next defense (Potion of Defense).
* ``rockSkin`` {n}: n extra dice on every defense until the hero loses a Body Point.
* ``extraAttack``: the next attack does not use up the action, so the hero attacks twice (Heroic Brew).
* ``moveDice`` {mult}: the next movement roll uses mult times the red dice (Swift Wind, Potion of Speed).
* ``moveBonus`` {n}: n extra squares on the next movement roll (Potion of Dexterity).
* ``passThroughRock``: the next move may go through walls. Ending it in solid rock traps the hero forever.
* ``veilOfMist``: the next move may pass through squares with monsters (not end on one).
* ``fear``: attacks with 1 die only.
* ``sleep``, ``paralyzed``: no moving, attacking or defending (Dread Sleep, Cloud of Dread).
* ``commanded``: Zargon controls the hero; the hero's own turns are skipped (Command).
* ``missTurn``: the next turn is skipped, then the effect ends (Dread Tempest).
* ``dreadlights``: monsters roll 1 extra die when they attack this hero.
* ``restrained``: cannot move until an action frees them (Creeping Grasp vines).
* ``stone`` {turns}: a stone statue (Quest 7's purple flask, issue #43): skips its next ``turns`` turns,
  counted on the hero's own turns, and cannot be harmed (no Body lost, no monster attack, no Dread spell, no
  new harmful effect). At the start of the turn after the last one, it comes back to life and plays.
Monsters
* ``sleep``: no moving, attacking or defending (hero Sleep spell).
* (``skipRound`` stays a plain field on monsters: Tempest, Rod of Telekinesis; zargon_turn reads it.)

Breaking free: Fear, Sleep, Cloud of Dread and Command break on a 6 with 1 red die per Mind Point;
Dreadlights on a 5 or 6 with 1 red die. The cards say "at once or on a future turn": the cast rolls the
first try (where the card allows it), and the server rolls again at the start of each of the hero's turns
(for a sleeping monster, at the start of each Zargon turn).

Pure functions; dice from hqgm.dice. ``bonusAttack`` (the artifact-era Courage field) is still honoured by
combat so old saves keep working.
"""

from __future__ import annotations

from typing import Any, cast

from .. import cards, dice
from ..roster import monster_name
from .figures import The, label, the
from .reveal import log
from .schema import Effect, Figure, GameState, Monster

# Effects that stop a hero from taking their turn, and the words for the log.
DISABLING = {"stone": "is a stone statue", "sleep": "is asleep", "paralyzed": "is paralyzed",
             "commanded": "is under Malakor's command", "missTurn": "misses this turn"}
# Effects that break on a 6 with 1 red die per Mind Point.
MIND_BREAK = {"fear", "sleep", "paralyzed", "commanded"}
MOVE_ONLY = {"passThroughRock", "veilOfMist"}
# Effects that harm: a stone statue does not take them (:func:`add`).
HARMFUL = {"fear", "sleep", "paralyzed", "commanded", "missTurn", "actionsPenalty", "dreadlights", "restrained"}


def effects(fig: Figure) -> list[Effect]:
    return fig.get("effects") or []


def has(fig: Figure, kind: str) -> bool:
    return any(e.get("kind") == kind for e in effects(fig))


def get(fig: Figure, kind: str) -> list[Effect]:
    return [e for e in effects(fig) if e.get("kind") == kind]


def add(fig: Figure, kind: str, src: str, **extra: Any) -> None:
    """Add an effect. The same kind from the same card does not stack (casting Rock Skin twice is one). A
    stone statue takes no harmful effect (Quest 7: "during that time they cannot be harmed")."""
    if kind in HARMFUL and has(fig, "stone"):
        return
    lst = fig.setdefault("effects", [])
    if any(e.get("kind") == kind and e.get("src") == src for e in lst):
        return
    lst.append({"kind": kind, "src": src, **extra})


def remove(fig: Figure, kind: str) -> list[Effect]:
    """Remove every effect of ``kind``; returns what was removed."""
    lst = effects(fig)
    gone = [e for e in lst if e.get("kind") == kind]
    if gone:
        fig["effects"] = [e for e in lst if e.get("kind") != kind]
        if not fig["effects"]:
            del fig["effects"]
    return gone


def disabled(fig: Figure) -> str | None:
    """Why a hero cannot act this turn, or None."""
    for kind, why in DISABLING.items():
        if has(fig, kind):
            return why
    return None


def stone(fig: Figure) -> bool:
    """Is this hero a stone statue now (Quest 7), so nothing can harm them?"""
    return has(fig, "stone")


def stone_block(state: GameState, hid: str) -> str | None:
    """Why hero ``hid`` cannot be attacked or targeted now (a stone statue), or None."""
    h = (state.get("heroes") or {}).get(hid)
    if h is not None and stone(h):
        return f"{The(hid, state)} is a stone statue and cannot be harmed."
    return None


def cannot_defend(fig: Figure) -> bool:
    return has(fig, "sleep") or has(fig, "paralyzed")


def _hero_hp(h: dict[str, Any]) -> int:
    return int(h["hp"]) if "hp" in h else int(h.get("body") or 0)


def _hero_max_hp(h: dict[str, Any]) -> int:
    return int(h["maxHp"]) if "maxHp" in h else int(h.get("maxBody") or _hero_hp(h))


def _set_hero_hp(h: dict[str, Any], val: int) -> None:
    h["hp"] = val
    if "body" in h:
        h["body"] = val


def _monster_hp(m: dict[str, Any]) -> int:
    return int(m["hp"]) if "hp" in m else int(m.get("body") or 0)


def _set_monster_hp(m: dict[str, Any], val: int) -> None:
    m["hp"] = val
    if "body" in m:
        m["body"] = val


def mind_break_roll(mind: int = 1) -> tuple[list[int], bool]:
    """Roll 1d6 (or ``mind`` d6 if > 1) to shake off a status effect; a 6 breaks it."""
    roll = dice.roll_d6(max(1, mind))
    return roll, 6 in roll


def try_break(state: GameState, hid: str, kind: str) -> bool:
    """One attempt to throw off ``kind``. Logs the roll. Returns True when the effect is gone."""
    h = state["heroes"][hid]
    who = label(hid, state)
    src = (get(h, kind) or [{}])[0].get("src", kind)
    if kind in MIND_BREAK:
        roll, broken = mind_break_roll(int(h.get("mind") or 1))
    elif kind == "dreadlights":
        roll = dice.roll_d6(1)
        broken = roll[0] >= 5
    else:
        return False
    if broken:
        remove(h, kind)
    log(state, f"{who} tries to break {src}: rolls {', '.join(map(str, roll)) or 'nothing'}. "
               + ("The spell is broken!" if broken else "The spell holds."), True)
    return broken


def hero_turn_starts(state: GameState, hid: str) -> str | None:
    """Start-of-turn effects for the hero whose turn begins. Returns why the turn is skipped, or None.

    Clears "until start of your next turn" buffs/debuffs (Potion of Defense, Reckless Strike),
    runs break attempts on lasting ailments, and checks disabling effects."""
    h = state["heroes"][hid]
    if not effects(h):
        return None
    remove(h, "defenseBuff")
    remove(h, "evasionPenalty")
    for e in get(h, "stone"):
        # Quest 7: "unable to move for five of their turns ... After five of their turns, they come back to life."
        left = int(e.get("turns") or 0)
        if left > 0:
            e["turns"] = left - 1
            more = f" ({left - 1} more turn{'' if left - 1 == 1 else 's'})" if left > 1 else " (for the last turn)"
            return DISABLING["stone"] + more
        remove(h, "stone")
        log(state, f"{The(hid, state)} turns from stone back to flesh and comes back to life!", True)
    for kind in ("sleep", "paralyzed", "commanded", "fear", "dreadlights"):
        if has(h, kind):
            try_break(state, hid, kind)
    if has(h, "missTurn"):
        remove(h, "missTurn")
        return DISABLING["missTurn"]
    return disabled(h)


def monster_wakes(state: GameState, m: Monster) -> bool:
    """Start of GM turn: a sleeping monster tries to wake (6 on 1d6). True if awake."""
    if not has(m, "sleep"):
        return True
    roll, broken = mind_break_roll(int(m.get("mind") or 1))
    if broken:
        remove(m, "sleep")
    log(state, f"{monster_name(m)} stirs in its sleep: rolls {', '.join(map(str, roll)) or 'nothing'}. "
               + ("It wakes!" if broken else "It sleeps on."), True)
    return broken


def hero_damaged(state: GameState, hid: str, amount: int) -> None:
    """Things that end when a hero loses HP: Rock Skin."""
    if amount <= 0:
        return
    h = state["heroes"][hid]
    if remove(h, "rockSkin"):
        from . import equipment
        equipment.sync_stats(hid, h)
        log(state, f"{The(hid, state)}'s Rock Skin crumbles.", True)


def fall(state: GameState, hid: str) -> None:
    """A hero drops to 0 Body: they fall, and the moment of death begins. They join ``dying`` until they are
    saved (a Potion of Healing, their own healing spell, the Wizard's Water of Healing: hqgm.rules.options
    lists the ways, and the board asks the players) or the players let them fall (the ``let_fall`` action).
    A hero who rises by any means is no longer dying (the list is read with ``alive``, see :func:`dying`)."""
    state["heroes"][hid]["alive"] = False
    d = state.setdefault("dying", [])
    if hid not in d:
        d.append(hid)


def dying(state: GameState) -> list[str]:
    """The heroes at the moment of death: fallen, and neither saved nor let fall yet."""
    # An escaped hero is not alive either, but is not fallen (Dave, 11 Dec 2026: the Elf had fallen and been saved
    # earlier, stayed on the list, and was offered a death save again when she climbed the stairway).
    return [h for h in state.get("dying") or [] if h in state["heroes"] and not state["heroes"][h].get("alive")
            and not state["heroes"][h].get("escaped")]


def damage_hero(state: GameState, hid: str, amount: int, why: str, *, log_hit: bool = True) -> int:
    """Take ``amount`` HP from a hero (not below 0), fell them at 0. Returns the damage done."""
    h = state["heroes"][hid]
    hd = cast(dict[str, Any], h)
    if stone(h):
        if log_hit:
            log(state, f"{why}: {the(hid, state)} is a stone statue and cannot be harmed.", True)
        return 0
    cur = _hero_hp(hd)
    dmg = max(0, min(amount, cur))
    left = cur - dmg
    _set_hero_hp(hd, left)
    hero_damaged(state, hid, dmg)
    msg = (f"{why}: {the(hid, state)} loses {dmg} HP ({left} left)." if dmg
           else f"{why}: {the(hid, state)} takes no damage.")
    if left <= 0 and h.get("alive"):
        fall(state, hid)
        msg += f" {The(hid, state)} has fallen!"
    if log_hit:
        log(state, msg, True)
    return dmg


def immune(m: Monster, *, weapon: str | None = None, spell: str | None = None) -> str | None:
    """Why ``weapon`` or ``spell`` cannot affect monster ``m`` (quest monster fields), or None when it can.

    * ``harmedOnlyBy``: an artifact name (Quests 12 and 14: "Spirit Blade"). Every other weapon and every
      spell has no effect, even one that does no damage (Sleep, Tempest). Artifacts that are not weapons
      (the Rod of Telekinesis) are neither, so they still work (Dave, 30 Nov 2026).
    * ``immune``: a list of what cannot affect it: a spell school such as "Fire" (Quest 8's Balur), or
      "spells" / "weapons" for all of them.
    The hero may still try: the caller refuses the action with this sentence, so no turn is wasted.
    """
    name = monster_name(m)
    only = m.get("harmedOnlyBy")
    if only and weapon != only and (weapon is not None or spell is not None):
        return f"Nothing harms {name} but the {only}."
    tags = set(m.get("immune") or [])
    if spell is not None:
        school = (cards.find(spell, "spells") or {}).get("school")
        if "spells" in tags or (school and school in tags):
            return f"{spell} has no effect on {name}" + (f": no {school} magic can harm it." if school in tags else ".")
    if weapon is not None and "weapons" in tags:
        return f"No weapon can harm {name}."
    return None


def record_kill(state: GameState, mid: str, m: Monster, by: str | None) -> None:
    """A monster is destroyed: off the board, into ``dead``, and with the hero who did it, into ``killedBy``
    (a prize for the killer, Quests 6, 11, 14) and ``killedType`` (its type, for a quest's bounty by monster
    type, Quest 11: the monster itself is gone from game/state by then)."""
    del state["monsters"][mid]
    state.setdefault("dead", []).append(mid)
    if by:
        state.setdefault("killedBy", {})[mid] = by
        state.setdefault("killedType", {})[mid] = m["t"]


def damage_monster(state: GameState, mid: str, amount: int, why: str, *, by: str | None = None,
                   spell: str | None = None) -> int:
    """Take ``amount`` HP from a monster; at 0 it is removed and listed in ``dead``."""
    m = state["monsters"][mid]
    md = cast(dict[str, Any], m)
    name = monster_name(m)
    blocked = immune(m, spell=spell) if spell else None
    if blocked or m.get("statue"):
        log(state, f"{why}: {blocked or name + ' is stone and takes no damage.'}", True)
        return 0
    dmg = max(0, amount)
    left = _monster_hp(md) - dmg
    _set_monster_hp(md, left)
    if dmg and left <= 0:
        record_kill(state, mid, m, by)
        log(state, f"{why}: {name} is destroyed!", True)
    elif dmg:
        log(state, f"{why}: {name} takes {dmg} damage ({left} HP left).", True)
    else:
        log(state, f"{why}: {name} takes no damage.", True)
    return dmg


def heal_hero(state: GameState, hid: str, amount: int, why: str) -> int:
    """Restore up to ``amount`` HP, not above max HP. A fallen hero healed above 0 rises."""
    h = state["heroes"][hid]
    hd = cast(dict[str, Any], h)
    if h.get("escaped"):
        return 0                          # off the board (escape quests): out of reach of any healing
    cur, top = _hero_hp(hd), _hero_max_hp(hd)
    healed = max(0, min(amount, top - cur))
    now_hp = cur + healed
    _set_hero_hp(hd, now_hp)
    msg = f"{why}: {the(hid, state)} regains {healed} HP ({now_hp}/{top})."
    if now_hp > 0 and not h.get("alive"):
        h["alive"] = True
        msg += f" {The(hid, state)} rises!"
    log(state, msg, True)
    return healed

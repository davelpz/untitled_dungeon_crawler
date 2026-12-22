"""How a quest ends (issue #38): escaping by the stairs, and noticing that a quest is won or lost.

The rulebook (p.22): a quest is won when its goal is done and the living heroes are back on the stairway. Until
now Claude had to notice that by itself (Dave, 3 Dec 2026: Quest 1 did not end when the heroes came home). The
quest file says what its goal is, as facts game/state records, in ``win``::

    "win": {"killed": ["ga1"]}                       Quest 1: Verag destroyed (and everyone home)
    "win": {"allyHome": "ragnar"}                    Quest 2: Sir Ragnar alive on the stairway
    "win": {"carrying": {"item": "Royal Chest", "count": 3}}   Quest 4: three heroes home with a chest each
    "win": {"carried": "Talisman of Lore"}           Quest 5: a living hero holds it
    "win": [{"killed": "all", "home": false}, {"escaped": true}]   Quest 10: every monster dead, or everyone gone

Each condition holds when all its parts do: ``killed`` (those monster ids, or "all" of the quest's monsters but a statue
still asleep, in ``dead``), ``carried`` (a living or escaped hero holds the item), ``carrying`` (that many heroes carry it),
``allyHome`` (that ally alive on the stairway), and ``home`` (true unless said otherwise: every hero still on
the board stands on the stairway, and at least one hero is alive or escaped) and ``escaped`` (no hero is left on
the board and at least one escaped: Quest 10, whose heroes start on the stairway, so ``home`` alone holds at the
first move). A list means any one of them.
A quest without ``win`` is left to Claude, as before.

``escape: true`` on the quest (Quests 6, 9, 10): a hero who steps onto the stairway leaves the board
(:func:`escape`): ``escaped`` and no longer ``alive``, so nothing else treats them as on the board (no turn,
no blocking, no attacks), but they count as a survivor at the end (hqgm.rules.campaign).

:func:`check` runs after every action (hqgm.rules.after_change, on every write path) and keeps ``questOver`` up to date:
{"outcome": "won" | "failed", "why"} while the quest can be ended, gone when it can no longer be (a hero
stepped off the stairs). Every hero dead is "failed". From there the quest ends in one of three ways (issue #105,
step 3): the players press "End the quest" (:func:`ask_to_end` leaves their choices in ``ending``), it ends by itself
when Zargon plays by himself and nobody has anything left to decide (:func:`ends_alone`), or Claude ends it after
"go" in the Claude app (hqgm.rules.zargon.next_step says "end_quest"). hqgm.auto_zargon does the first two.

What the players decide: who carries a fallen hero's things home (:func:`fallen`). It cannot be undone, so the server
never decides it for them.

What it does not own: ending the quest (hqgm.rules.campaign.end_quest, hqgm.gm_tools.close_quest).
"""

from __future__ import annotations

from typing import Any

from .. import cards
from . import Illegal, turns, zones
from .figures import The, on_stairs, the
from .reveal import log
from .schema import GameState, Quest, WinCondition


def escape(state: GameState, hid: str) -> None:
    """The hero climbs the stairway and leaves the board (``escape`` quests)."""
    h = state["heroes"][hid]
    h["escaped"] = True
    h["alive"] = False
    if hid in (state.get("dying") or []):          # a fall survived earlier this quest is long over
        state["dying"] = [d for d in state["dying"] if d != hid]
    log(state, f"{The(hid, state)} climbs the stairway and escapes!")


def escaped(state: GameState) -> list[str]:
    return [hid for hid, h in state["heroes"].items() if h.get("escaped")]


def survivors(state: GameState) -> list[str]:
    """The heroes who come out of the quest: alive on the board, or escaped."""
    return [hid for hid, h in state["heroes"].items() if h.get("alive") or h.get("escaped")]


def _met(state: GameState, quest: Quest, cond: WinCondition) -> bool:
    heroes = state["heroes"]
    dead = set(state.get("dead") or [])
    killed = cond.get("killed")
    if killed == "all":
        # A statue that never woke (Quest 11's gargoyle, when the heroes disarm the chest that wakes it) cannot be
        # harmed, so it is part of the room, not a monster still to kill.
        placed = state.get("monsters") or {}
        killed = [m["id"] for m in zones.all_quest_monsters(quest)
                  if (placed.get(m["id"]) or m).get("statue") != "asleep"]
    if killed and not all(m in dead for m in killed):
        return False
    if cond.get("carried"):
        want_item = cards.norm(cond["carried"])
        holders = survivors(state)
        # Check Backpack (items), v1.4 active equipment slots, and legacy weapons list.
        def _has_carried(h: str) -> bool:
            bag = (state.get("items") or {}).get(h, [])
            slots = [str(v) for v in (heroes[h].get("slots") or {}).values() if v]
            legacy_w = heroes[h].get("weapons") or []
            return any(cards.norm(it) == want_item for it in [*bag, *slots, *legacy_w])
        if not any(_has_carried(h) for h in holders):
            return False
    if cond.get("carrying"):
        want = cond["carrying"]
        n = sum(1 for h in heroes.values() if (h.get("alive") or h.get("escaped")) and h.get("carrying") == want["item"])
        if n < int(want.get("count", 1)):
            return False
    if cond.get("allyHome"):
        a = (state.get("allies") or {}).get(cond["allyHome"])
        if not a or not a.get("alive", True) or not on_stairs(state, a["x"], a["y"]):
            return False
    if cond.get("escaped") and (not escaped(state) or any(h.get("alive") for h in heroes.values())):
        return False
    if cond.get("home", True):
        on_board = [h for h in heroes.values() if h.get("alive")]
        if not survivors(state) or not all(on_stairs(state, h["x"], h["y"]) for h in on_board):
            return False
    return True


def outcome(state: GameState, quest: Quest) -> dict[str, str] | None:
    """{"outcome", "why"} if the quest can be ended now, else None."""
    if not survivors(state):
        if turns.has_death_save(state):
            return None
        return {"outcome": "failed", "why": "every hero has fallen"}
    win = quest.get("win")
    if win is None:
        return None
    for cond in win if isinstance(win, list) else [win]:
        if _met(state, quest, cond):
            gone = escaped(state)
            why = f"the goal is done: {quest.get('goal', '')}".strip()
            if gone and not any(h.get("alive") for h in state["heroes"].values()):
                why = "every surviving hero has escaped"
            return {"outcome": "won", "why": why}
    return None


def check(state: GameState, quest: Quest) -> None:
    """Keep ``questOver`` up to date after an action (see the module docstring); log the moment it is reached."""
    if state.get("phase") == "armory":
        return
    now = outcome(state, quest)
    before = state.get("questOver")
    if now is None:
        state.pop("questOver", None)
        state.pop("ending", None)
        return
    state["questOver"] = now
    if before != now:
        msg = "The quest is won!" if now["outcome"] == "won" else "The quest is lost."
        how = "" if ends_alone(state) else " Press End the quest when you are ready, or type go in Claude."
        log(state, f"{msg} ({now['why']}){how}")


# ----- ending it -----

def fallen(state: GameState) -> list[dict[str, Any]]:
    """The fallen heroes whose things somebody could carry home, each with the survivors who could: [{"hero", "heirs"}].
    The rulebook (p.22) lets only a hero in the same room pick them up; game/state does not say who was, the players
    do. Empty when nobody came through: the monsters take everything."""
    heirs = survivors(state)
    return [{"hero": hid, "heirs": heirs} for hid in state["heroes"] if hid not in heirs] if heirs else []


def _all_done(state: GameState) -> bool:
    """Nobody is still in the dungeon with something to do there: every hero is home, escaped or fallen. False after
    Quest 10's "every monster dead", say: the heroes may still want to search for treasure."""
    return all(on_stairs(state, h["x"], h["y"]) for h in state["heroes"].values() if h.get("alive"))


def ends_alone(state: GameState) -> bool:
    """Should the server end the quest now? The players said so, or Zargon plays by himself and nothing is left to do
    or to decide."""
    if not state.get("questOver") or state.get("phase") == "armory":
        return False
    return state.get("ending") is not None or bool(state.get("autoZargon") and _all_done(state) and not fallen(state))


def ask_to_end(state: GameState, give: Any) -> None:
    """The players end the quest. ``give``: for each hero in :func:`fallen`, the survivor who carries their things
    home, or None for the monsters. Every one must be named, so none is lost by an oversight."""
    if not state.get("questOver") or state.get("phase") == "armory":
        raise Illegal("The quest is not over yet.")
    if state.get("ending") is not None:
        raise Illegal("The quest is already ending.")
    give = give if isinstance(give, dict) else {}
    chosen: dict[str, str | None] = {}
    for f in fallen(state):
        hid = f["hero"]
        if hid not in give or (give[hid] is not None and give[hid] not in f["heirs"]):
            raise Illegal(f"Say who carries {the(hid, state)}'s things home: one of {', '.join(f['heirs'])}, or nobody (null).")
        chosen[hid] = give[hid]
    state["ending"] = {"give": chosen}


def view(state: GameState) -> dict[str, Any] | None:
    """What the board shows while the quest can be ended, or None. ``soon``: the server is ending it. ``ask``: only
    the players' choice for the fallen is missing, so the board asks at once."""
    if not state.get("questOver") or state.get("phase") == "armory":
        return None
    soon, dead = ends_alone(state), fallen(state)
    return {"soon": soon, "fallen": dead, "ask": bool(not soon and dead and state.get("autoZargon") and _all_done(state))}

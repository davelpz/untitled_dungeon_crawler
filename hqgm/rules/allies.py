"""Allies: figures on the heroes' side that are not heroes (Quest 2's Sir Ragnar). Playtest, 28 Nov 2026.

What it owns:
* ``game/state.allies`` = {id: {"id", "name", "x", "y", "body", "maxBody", "defend", "moveDice", "escort",
  "alive", "safe"?}}. ``escort`` is the hero who moves the ally (the one who opened Sir Ragnar's cell);
  ``safe`` is set once the ally stands on the stairway.
* :func:`add_ally`: put an ally on the board, from a quest event note's ``ally`` (Quest 2's X).
* :func:`roll`, :func:`step`: the escort, after their own turn, rolls the ally's movement (Sir Ragnar:
  1 red die) and moves him square by square. Once the escort has rolled for the ally their own turn is over:
  only the ally's move and End turn are left (intents._active_hero enforces it with ``turn.allyRoll``).
* Where allies stand (living allies block monsters like heroes do) is in :mod:`hqgm.rules.figures`
  (``living_allies``, ``ally_squares``, ``ally_at``), shared with every other figure.
* :func:`target`: an ally as the target of a monster attack (zargon_turn). The defense roll is in combat.defend.

Quest 2's rules (Quest Book p.7, quest note X): Sir Ragnar may not attack, rolls 2 Defend dice and has 2 Body
Points. He must reach the stairs alive for the reward.

Dave's rulings (28 Nov 2026): when the escort falls, Zargon picks a new one (gm_adjust, or the players ask
Claude). Hidden traps spring under an ally as under a hero (:func:`_spring`, on top of
:func:`hqgm.rules.traps.spring_square`): a pit costs 1 Body and ends
his move; a spear rolls 1 die, a skull costs 1 Body and ends his move, and the spear is spent either way; a
falling block rolls 3 dice and he must step off the rubble (1 square) before the escort ends the turn. An
ally never steps onto a known trap on purpose.

What it does not own: allies are not hero spell or potion targets.
"""

from __future__ import annotations

from typing import Any

from .. import dice
from ..board import cell_key
from . import Illegal
from .figures import The, ally_at, check_step, free_neighbours, hero_at, known_traps, on_stairs, the
from .reveal import log
from .schema import Ally, GameState, Quest
from .traps import Victim, spring_square, square_trap


def allies(state: GameState) -> dict[str, Ally]:
    return state.get("allies") or {}


def add_ally(state: GameState, spec: dict[str, Any], escort: str | None) -> Ally:
    """Put the ally from a quest note on the board. ``escort``: the hero who moves them (None: Zargon picks)."""
    aid = spec["id"]
    dice_n = int(str(spec.get("move") or "1").split()[0]) if str(spec.get("move") or "1")[0].isdigit() else 1
    a: Ally = {"id": aid, "name": spec.get("name") or aid, "x": int(spec["x"]), "y": int(spec["y"]),
         "body": int(spec.get("body", 2)), "maxBody": int(spec.get("maxBody", spec.get("body", 2))),
         "defend": int(spec.get("defend", 2)), "moveDice": dice_n, "escort": escort, "alive": True}
    if spec.get("color"):
        a["color"] = str(spec["color"])            # the board token (issue #6: from the quest, not board.js)
    if spec.get("init"):
        a["init"] = str(spec["init"])
    state.setdefault("allies", {})[aid] = a
    who = f" {The(escort, state)} escorts him." if escort else ""
    log(state, f"{a['name']} joins the heroes (Body {a['body']}, Defend {a['defend']}, cannot attack).{who}", True)
    return a


def _escorted(state: GameState, aid: str, hero: str | None) -> tuple[str, Ally]:
    """The ally ``aid`` and the active hero, who must be their escort, on a hero turn with no defense waiting."""
    a = allies(state).get(aid)
    if not a:
        raise Illegal(f"No ally {aid!r}.")
    if not a.get("alive", True):
        raise Illegal(f"{a['name']} has fallen.")
    if state.get("phase") != "heroes" or not state.get("turn"):
        raise Illegal("It is not a hero's turn.")
    hid: str = state.get("active") or ""
    if hero and hero != hid:
        raise Illegal(f"It is {the(hid, state)}'s turn.")
    if a.get("escort") != hid:
        esc = a.get("escort")
        raise Illegal(f"{a['name']} is moved by {the(esc, state)}." if esc
                      else f"Nobody escorts {a['name']} yet: ask Malakor.")
    if state.get("pending"):
        raise Illegal("Roll defense for the attack first.")
    if (state["turn"] or {}).get("attackRoll"):
        raise Illegal("Finish the attack first: keep the roll or drink the Potion of Battle.")
    return hid, a


def roll(state: GameState, aid: str, hero: str | None = None) -> list[int]:
    """The escort rolls the ally's movement. This ends the escort's own turn (they move him after it)."""
    hid, a = _escorted(state, aid, hero)
    turn = state["turn"]
    if turn.get("allyRoll") is not None:
        raise Illegal(f"You have already rolled for {a['name']} this turn.")
    reds = dice.roll_red(a.get("moveDice", 1))
    turn["allyRoll"] = turn["allyLeft"] = sum(reds)
    turn["moveLeft"] = 0                     # the escort's own turn is over
    state["dice"] = {"label": f"{a['name']} moves", "red": reds, "hero": hid}
    log(state, f"{The(hid, state)} rolls {dice.format_roll(reds)} to move {a['name']}.")
    return reds


def step(state: GameState, quest: Quest, aid: str, to: list[int] | tuple[int, int],
         hero: str | None = None, last: bool = False, fx: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Move the ally one square. He may pass over heroes but not end on one (the stairway excepted), and is
    stopped by walls, closed doors, furniture, rock, monsters and known traps. A hidden trap on the square
    springs (returned, as from hqgm.rules.traps.spring)."""
    hid, a = _escorted(state, aid, hero)
    turn = state["turn"]
    if turn.get("allyRoll") is None:
        raise Illegal(f"Roll to move {a['name']} first.")
    if (turn.get("allyLeft") or 0) <= 0:
        raise Illegal(f"{a['name']} has no movement left.")
    x, y = int(to[0]), int(to[1])
    check_step(state, quest, (a["x"], a["y"]), (x, y))
    t = known_traps(state).get(cell_key(x, y))
    if t and t.get("kind") != "chest":
        raise Illegal(f"{a['name']} will not step onto a known trap.")
    if ally_at(state, x, y):
        raise Illegal("Another ally stands there.")
    if last and not on_stairs(state, x, y) and hero_at(state, x, y):
        raise Illegal(f"{a['name']} cannot end his move on a hero.")
    leaving_rubble = turn.get("allyLeaveBlock")
    a["x"], a["y"] = x, y
    turn["allyLeft"] -= 1
    if leaving_rubble:
        del turn["allyLeaveBlock"]               # off the fallen block: his move is over
        turn["allyLeft"] = 0
    if on_stairs(state, x, y) and not a.get("safe"):
        a["safe"] = True
        log(state, f"{a['name']} reaches the stairway!", True)
    if last:
        turn["allyLeft"] = 0
    return _spring(state, quest, a, hid, fx)


def _damage(state: GameState, a: Ally, n: int, src: str) -> int:
    a["body"] = max(0, a["body"] - n)
    if n:
        log(state, f"{src}: {a['name']} loses {n} Body ({a['body']} left).", True)
    if a["body"] <= 0:
        fall(state, a)
    return n


def _spring(state: GameState, quest: Quest, a: Ally, hid: str,
            fx: dict[str, Any] | None) -> dict[str, Any] | None:
    """A hidden trap under the ally springs (known ones he never steps on). His move ends; the escort's turn
    does not (their own turn is already over; they still click End turn)."""
    t = square_trap(state, quest, a["x"], a["y"])
    if not t or t["known"]:
        return None
    turn = state["turn"]
    key, name = cell_key(a["x"], a["y"]), a["name"]
    turn["allyLeft"] = 0
    v = Victim(obj=name, damage=lambda n, why: _damage(state, a, n, why), alive=lambda: bool(a.get("alive", True)),
               dodge_tail="", block_tail="Move him off the rubble, ahead or back.")
    out: dict[str, Any] = {"trap": t["kind"], "at": [a["x"], a["y"]], "ally": a["id"]}
    res = spring_square(state, key, t["kind"], v, hid, fx)
    res.pop("hit", None)
    out.update(res)
    if t["kind"] == "block" and v.alive() and free_neighbours(state, a["x"], a["y"]):
        turn["allyLeaveBlock"] = key
        turn["allyLeft"] = 1
        out["mustLeave"] = True
    return out


def must_leave_block(state: GameState) -> bool:
    return bool((state.get("turn") or {}).get("allyLeaveBlock"))


def target(state: GameState, tid: str) -> Ally | None:
    """A living or fallen ally as a monster's target, or None when ``tid`` is not an ally."""
    return allies(state).get(tid)


def fall(state: GameState, a: Ally) -> None:
    a["alive"] = False
    log(state, f"{a['name']} has fallen! The quest reward is lost.", True)


def summary_lines(state: GameState) -> list[str]:
    out = []
    for a in allies(state).values():
        esc = a.get("escort")
        alive_esc = esc and state["heroes"].get(esc, {}).get("alive")
        out.append(f"Ally {a['name']} ({a['id']}) at {a['x']},{a['y']}: Body {a['body']}/{a['maxBody']}, Defend "
                   f"{a['defend']}" + ("" if a.get("alive", True) else " (FALLEN: no reward)")
                   + (" ON THE STAIRWAY" if a.get("safe") else "")
                   + (f", escorted by {the(esc, state)}" if alive_esc else
                      ". NO LIVING ESCORT: set one with gm_adjust {\"allies\": {\"" + a["id"] + "\": {\"escort\": hero}}}"))
    return out

"""Allies: figures on the heroes' side that are not heroes (Quest 2's Sir Ragnar).

What it owns:
* ``game/state.allies`` = {id: {"id", "name", "x", "y", "hp", "maxHp", "movement", "evasion", "armor",
  "escort", "alive", "safe"?}}. ``escort`` is the hero who moves the ally (the one who opened Sir Ragnar's
  cell); ``safe`` is set once the ally stands on the stairway.
* :func:`add_ally`: put an ally on the board, from a quest event note's ``ally`` (Quest 2's X).
* :func:`roll`, :func:`step`: the escort, after their own turn, activates the ally's fixed movement
  (Sir Ragnar: 4 squares) and moves him square by square. Once the escort starts moving the ally their own
  turn is over: only the ally's move and End turn are left (intents._active_hero enforces it with
  ``turn.allyRoll``).
* Where allies stand (living allies block monsters like heroes do) is in :mod:`hqgm.rules.figures`
  (``living_allies``, ``ally_squares``, ``ally_at``), shared with every other figure.
* :func:`target`: an ally as the target of a monster attack (zargon_turn). Defense is passive
  (``evasion`` + ``armor``) in :func:`hqgm.rules.combat.resolve_monster_attack`.

Quest 2 (Blade & Sorcery v1.4): Sir Ragnar may not attack, has 6 HP, 4 Movement, 10 Evasion, and 1 Armor.
He must reach the stairs alive for the reward.

Hidden traps spring under an ally as under a hero (:func:`_spring`, on top of
:func:`hqgm.rules.traps.spring_square`). An ally never steps onto a known trap on purpose.

What it does not own: allies are not hero spell or potion targets.
"""

from __future__ import annotations

from typing import Any

from ..board import cell_key
from . import Illegal
from .figures import The, ally_at, check_step, free_neighbours, hero_at, known_traps, on_stairs, the
from .reveal import log
from .schema import Ally, GameState, Quest
from .traps import Victim, spring_square, square_trap


def allies(state: GameState) -> dict[str, Ally]:
    return state.get("allies") or {}


def add_ally(state: GameState, spec: dict[str, Any], escort: str | None) -> Ally:
    """Put the ally from a quest note on the board. ``escort``: the hero who moves them (None: Malakor picks)."""
    aid = spec["id"]
    hp = int(spec.get("hp", spec.get("body", 6)))
    max_hp = int(spec.get("maxHp", spec.get("maxBody", hp)))
    movement = int(spec.get("movement", 4))
    evasion = int(spec.get("evasion", 10))
    armor = int(spec.get("armor", 1))
    a: Ally = {
        "id": aid, "name": spec.get("name") or aid, "x": int(spec["x"]), "y": int(spec["y"]),
        "hp": hp, "maxHp": max_hp, "movement": movement, "evasion": evasion, "armor": armor,
        "escort": escort, "alive": True,
    }
    if spec.get("color"):
        a["color"] = str(spec["color"])            # the board token (issue #6: from the quest, not board.js)
    if spec.get("init"):
        a["init"] = str(spec["init"])
    state.setdefault("allies", {})[aid] = a
    who = f" {The(escort, state)} escorts him." if escort else ""
    log(state, f"{a['name']} joins the heroes (HP {a['hp']}, Move {a['movement']}, Evasion {a['evasion']}, "
               f"Armor {a['armor']}, cannot attack).{who}", True)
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
    """The escort starts the ally's fixed movement (v1.4). This ends the escort's own turn."""
    hid, a = _escorted(state, aid, hero)
    turn = state["turn"]
    if turn.get("allyRoll") is not None:
        raise Illegal(f"You have already moved {a['name']} this turn.")
    mv = int(a.get("movement") or 4)
    turn["allyRoll"] = turn["allyLeft"] = mv
    turn["moveLeft"] = 0                     # the escort's own turn is over
    log(state, f"{The(hid, state)} guides {a['name']} ({mv} sq).")
    return [mv]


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
    cur = int(a["hp"]) if "hp" in a else int(a.get("body") or 0)
    left = max(0, cur - n)
    a["hp"] = left
    if "body" in a:
        a["body"] = left
    if n:
        log(state, f"{src}: {a['name']} loses {n} HP ({left} left).", True)
    if left <= 0:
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
        hp = int(a["hp"]) if "hp" in a else int(a.get("body") or 0)
        max_hp = int(a["maxHp"]) if "maxHp" in a else int(a.get("maxBody") or hp)
        mv = int(a.get("movement") or 4)
        eva = int(a.get("evasion") or 10)
        arm = int(a["armor"]) if "armor" in a else 1
        out.append(f"Ally {a['name']} ({a['id']}) at {a['x']},{a['y']}: HP {hp}/{max_hp}, Move {mv}, "
                   f"Evasion {eva}, Armor {arm}"
                   + ("" if a.get("alive", True) else " (FALLEN: no reward)")
                   + (" ON THE STAIRWAY" if a.get("safe") else "")
                   + (f", escorted by {the(esc, state)}" if alive_esc else
                      ". NO LIVING ESCORT: set one with gm_adjust {\"allies\": {\"" + a["id"] + "\": {\"escort\": hero}}}"))
    return out

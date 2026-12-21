"""Traps on the map: springing, jumping, disarming, finding them, and fighting from a pit (rulebook p.16-20).

What it owns:
* The public trap list ``game/state.traps``: {"x,y": {"x", "y", "kind", "sprung"[, "furniture"]}}. Only traps
  the heroes know about are there (found by a search, or sprung). Hidden ones stay in the private quest map
  (``zargon/questN.traps``). ``game/state.trapsGone`` lists the squares whose trap is spent for good (a spear
  that has thrust, any trap disarmed).
* Kinds on a square: ``pit``, ``spear``, ``block`` (falling block). A trap with a ``note`` is a chest or
  furniture trap (Quest 2's poison needle): its square is the furniture's square and its damage is in the
  quest note's ``trap`` (springing it on a treasure search lives in :mod:`hqgm.rules.search`).
* :func:`on_step`: what happens when a hero moves onto a square (the step itself is
  :func:`hqgm.rules.intents.step`).
* :func:`jump` and :func:`disarm`: the two hero intents.
* :func:`hero_dice`, :func:`monster_dice`: one fewer combat die in a pit (:func:`hqgm.rules.figures.in_pit`).
* :func:`jump_refusal`, :func:`disarm_refusal`: why a jump or a disarm is not allowed, shared by the intents
  and the board's options (issue #76), like :func:`hqgm.rules.figures.search_refusal`.
* :func:`spring_square`: what a trap does to whoever stands on it, hero or ally (the parts both share);
  :func:`spring` adds the hero's side (turn ends, step off rubble). Allies use it from hqgm.rules.allies.
* The two falling-block variants of the late quests (issue #40):
  - a block with ``auto`` (Quest 12's C) is not sprung by stepping on it. Each hero who steps onto it is noted
    in ``game/state.trapWatch`` (server only: the board would see the trap's square), and once every hero
    still on the board has passed it and nobody stands on it, :func:`drop_behind` brings it down as rubble for
    good, sealing that way back. hqgm.rules.after_change calls it after every action. A move taken back
    (undo) unnotes the hero (:func:`unwatch`, from ``turn.watched``, also kept from the board); the move that
    brings the block down cannot be taken back;
  - a quest with ``"fallingBlocks": "hurt"`` (Quest 13) turns every block square into loose ceiling: a hero
    who steps onto one rolls 1 red die and loses 1 Body on a 4 to 6 (only on a 6 with a helmet worn), every
    time, and carries on moving (:func:`loose_ceiling`). Nothing falls and nothing blocks; there are no tiles.
  Neither is found by a search for traps: one is not a trap a hero can spring, the other has no tile to put
  down. Neither can be jumped or disarmed, since the heroes never know of them as traps.

The trap list lookups (:func:`hqgm.rules.figures.known_traps`, :func:`hqgm.rules.figures.rubble`) live in the
figures module, because movement and every figure need them.

What it does not own: monsters never spring traps (p.20) and jump pits freely (p.19); monster movement just
treats rubble as blocked (:func:`hqgm.rules.figures.blocked_squares`).

The rules as written (p.16-20), and the readings taken where the book is loose:
* Pit: 1 Body, the pit tile goes down, the turn ends. In a pit a figure rolls one fewer combat die to attack
  and defend (a hero never below 1; a monster can drop to 0, the book gives the floor to heroes only). Climbing
  out next turn is a normal step. Stepping into a pit already sprung (to fight a monster beyond it, p.19
  diagram) costs 1 Body and ends the move, but the hero may still act.
* Spear: roll 1 combat die; a skull is 1 Body and ends the turn, a shield lets the hero carry on moving.
  Either way the spear is spent and the square is safe. There is no tile.
* Falling block: 3 combat dice, 1 Body per skull, no defense; the rubble tile goes down under the hero, who
  must then step to an adjacent free square, ahead or back, which ends the turn (``turn.leaveBlock``).
* Jump: needs 2 squares of movement left; 1 combat die, anything but a skull lands the hero on a free square
  next to the trap (not the one they came from) and costs 2 moves. A skull springs the trap with the hero on
  it and ends the turn. Unsprung traps the heroes know about and sprung pits can be jumped; rubble cannot.
  Reading: when a failed jump or disarm springs a spear, the hero takes its 1 Body without a second roll.
* Disarm (an action): a hero with a Tool Kit, or the Dwarf, next to a trap they know about. A square trap:
  the hero moves onto it and rolls 1 combat die; the Tool Kit fails on a skull, the Dwarf only on a black
  shield. Success removes the trap and the hero may go on moving. Failure springs it. A chest trap: the same
  roll from next to the chest.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

from .. import cards, dice
from ..board import cell_key
from ..roster import has_ability
from . import Illegal, equipment, turns
from . import effects as fx_
from .figures import (
    ORTHOGONAL,
    Blocker,
    The,
    ally_at,
    blocker_at,
    free_neighbours,
    hero_at,
    in_pit,
    known_traps,
    label,
    monster_squares,
    the,
)
from .geometry import can_melee, step_edge_blocks
from .reveal import log, reveal_from
from .schema import Ally, GameState, Hero, Monster, Quest, QuestTrap, Trap
from .turns import end_turn, finish_action

SQUARE_KINDS = ("pit", "spear", "block")
KIND_NAMES = {"pit": "pit trap", "spear": "spear trap", "block": "falling block trap", "chest": "trapped chest"}
TOOL_KIT = "Toolkit"
LEGACY_TOOL_KIT = "Tool Kit"


# ----- lookups -----


def _quest_trap(quest: Quest, key: str) -> QuestTrap | None:
    for t in quest.get("traps") or []:
        if cell_key(t["x"], t["y"]) == key:
            return t
    return None


def square_trap(state: GameState, quest: Quest, x: int, y: int) -> dict[str, Any] | None:
    """The live trap on (x, y) that a hero can step on: {"kind", "known", "sprung"}, or None (no trap, spent,
    or a chest trap, which is under furniture)."""
    key = cell_key(x, y)
    if key in (state.get("trapsGone") or []):
        return None
    t = _quest_trap(quest, key)
    if not t or t.get("note") or t.get("kind") not in SQUARE_KINDS or not _searchable(quest, t):
        return None                 # the two late-quest blocks are handled by on_step itself (issue #40)
    k = known_traps(state).get(key)
    return {"kind": t["kind"], "known": bool(k), "sprung": bool(k and k.get("sprung"))}


def hero_dice(state: GameState, h: Hero | Ally, n: int) -> int:
    """Combat dice for a hero, one fewer in a pit but never below 1 (p.17). Dice already at 0 stay 0
    (a sleeping hero rolls none)."""
    if n > 0 and in_pit(state, h["x"], h["y"]):
        return max(1, n - 1)
    return n


def monster_dice(state: GameState, m: Monster, n: int) -> int:
    """Combat dice for a monster, one fewer in a pit (p.17). The floor of 1 is for heroes only."""
    if in_pit(state, m["x"], m["y"]):
        return max(0, n - 1)
    return n


def _has_tool_kit(state: GameState, hid: str) -> bool:
    bag = (state.get("items") or {}).get(hid) or []
    return TOOL_KIT in bag or LEGACY_TOOL_KIT in bag


def hurting_blocks(quest: Quest) -> bool:
    """Quest 13: falling-block squares cost Body instead of falling (``"fallingBlocks": "hurt"``)."""
    return quest.get("fallingBlocks") == "hurt"


def _searchable(quest: Quest, t: QuestTrap) -> bool:
    """Can a search for traps find this one? Not a self-dropping block (Quest 12's C), nor Quest 13's loose
    ceiling squares: the heroes cannot spring either, and the book puts no tile down for them."""
    return not t.get("auto") and not (t.get("kind") == "block" and hurting_blocks(quest))


# ----- changing the trap list -----

def _mark(state: GameState, key: str, kind: str, sprung: bool, **extra: Any) -> None:
    x, y = (int(v) for v in key.split(","))
    state.setdefault("traps", {})[key] = cast(Trap, {"x": x, "y": y, "kind": kind, "sprung": sprung, **extra})


def _gone(state: GameState, key: str) -> None:
    (state.get("traps") or {}).pop(key, None)
    if key not in (state.get("trapsGone") or []):
        state["trapsGone"] = (state.get("trapsGone") or []) + [key]


def found_by_search(state: GameState, quest: Quest, view: set[str]) -> list[Trap]:
    """A search for traps: every live trap in ``view`` becomes known (shown on the board, not sprung).
    Returns the newly found ones, as they appear in ``game/state.traps``."""
    out = []
    gone = set(state.get("trapsGone") or [])
    for t in quest.get("traps") or []:
        key = cell_key(t["x"], t["y"])
        if key not in view or key in gone or key in known_traps(state) or not _searchable(quest, t):
            continue
        if t.get("note"):
            if t["note"] in (state.get("trapsDisarmed") or []):
                continue                                   # sprung on an earlier treasure search
            fid = next((f["id"] for f in quest.get("furniture") or [] if f.get("note") == t["note"]), None)
            _mark(state, key, "chest", False, furniture=fid)
        else:
            _mark(state, key, t["kind"], False)
        out.append(known_traps(state)[key])
    return out


# ----- springing -----

def note(state: GameState, fx: dict[str, Any] | None, title: str, text: str, hid: str) -> None:
    """The trap scroll every open board shows (game/state.note, kind "trap"). Only with an ``fx`` id: rules
    replays without one (tests, golden games) write no scroll."""
    if fx:
        state["note"] = {"id": "n" + str(fx["id"]), "kind": "trap", "title": title, "text": text, "gold": 0, "hero": hid,
                         "ts": fx.get("ts", 0)}


@dataclass
class Victim:
    """Whoever a trap springs on, as :func:`spring_square` needs it.

    ``obj``: how the text names them ("the Barbarian", "Sir Ragnar"). ``damage(n, why)``: take ``n`` Body
    and return what was taken. ``alive()``: still standing. The two tails finish the scroll text, because a
    hero carries on moving after dodging a spear and an ally does not.
    """
    obj: str
    damage: Callable[[int, str], int]
    alive: Callable[[], bool]
    dodge_tail: str
    block_tail: str


def spring_square(state: GameState, key: str, kind: str, v: Victim, hid: str, fx: dict[str, Any] | None,
                  spear_rolls: bool = True) -> dict[str, Any]:
    """What a square trap does to the figure on ``key`` (rulebook p.16-18), the part heroes and allies share:
    mark or spend the trap, roll, write the scroll and log, and take the damage.

    ``spear_rolls``: a spear rolls 1 die to hit when walked onto; after a failed jump or disarm it simply hits
    (the reading in the module docstring). Returns {"trap", "damage", "roll"?, "hit"?}. Turn and move
    bookkeeping (what ends, stepping off rubble) is the caller's.
    """
    out: dict[str, Any] = {"trap": kind}
    obj = v.obj
    cap = obj[0].upper() + obj[1:]
    if kind == "pit":
        _mark(state, key, "pit", True)
        note(state, fx, "A pit!", f"{cap} has stumbled into a pit and loses 1 HP.", hid)
        out["damage"] = v.damage(1, "A pit trap")
    elif kind == "spear":
        _gone(state, key)
        hit = True
        if spear_rolls:
            roll = dice.roll_d6(1)
            state["dice"] = {"label": "Spear trap", "d6": roll, "red": roll}
            out["roll"] = roll
            hit = roll[0] >= 4
        out["hit"] = hit
        if hit:
            note(state, fx, "A spear trap!", f"A spear thrusts out at {obj}!", hid)
            why = f"A spear trap (rolled {out['roll'][0]})" if out.get("roll") else "A spear trap"
            out["damage"] = v.damage(1, why)
        else:
            note(state, fx, "A spear trap!", f"A spear thrusts out, but {obj} dodges it{v.dodge_tail}.", hid)
            rolled = f" (rolled {out['roll'][0]})" if out.get("roll") else ""
            log(state, f"A spear trap{rolled}: {obj} dodges the spear.", True)
            out["damage"] = 0
    elif kind == "block":
        _mark(state, key, "block", True)
        roll = dice.roll_d6(1)
        state["dice"] = {"label": "Falling block", "d6": roll, "red": roll}
        out["roll"] = roll
        dmg_raw = (roll[0] + 1) // 2    # 1-2: 1 dmg, 3-4: 2 dmg, 5-6: 3 dmg
        note(state, fx, "A falling block!", f"The ceiling is caving in on {obj}! {v.block_tail}", hid)
        out["damage"] = v.damage(dmg_raw, f"A falling block trap (rolled {roll[0]})")
    else:
        raise Illegal(f"Unknown trap kind {kind!r}.")
    return out


def spring(state: GameState, hid: str, key: str, kind: str, how: str,
           fx: dict[str, Any] | None = None) -> dict[str, Any]:
    """The hero on ``key`` springs the trap (GDD section 11.4): stepping onto an unrevealed trap springs it
    and ends the current Move action (not the whole turn, unless the hero falls to 0 HP)."""
    h = state["heroes"][hid]
    turn = state.get("turn") or {}
    turn["noUndo"] = True
    v = Victim(obj=f"{the(hid, state)}", damage=lambda n, why: fx_.damage_hero(state, hid, n, why),
               alive=lambda: bool(h.get("alive")), dodge_tail=" and carries on",
               block_tail="Step off the rubble, ahead or back.")
    out: dict[str, Any] = {"trap": kind, "at": [h["x"], h["y"]]}
    res = spring_square(state, key, kind, v, hid, fx, spear_rolls=how == "step")
    hit = res.pop("hit", True)
    out.update(res)
    if kind == "block" and v.alive() and free_neighbours(state, h["x"], h["y"]):
        turn["leaveBlock"] = key
        turn["moveLeft"] = 1
        out["mustLeave"] = True
        return out
    if kind != "spear" or hit:
        turn["moveLeft"] = 0
        turn["freeSteps"] = 0
        for mk in fx_.MOVE_ONLY:
            fx_.remove(h, mk)
        out["moveEnded"] = True
    if not h.get("alive") and state.get("phase") == "heroes" and state.get("active") == hid:
        end_turn(state)
        out["turnEnded"] = True
    return out


def on_step(state: GameState, quest: Quest, hid: str, fx: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """The hero has just moved onto their square. Spring a live trap there, or fall into a sprung pit. On one of
    the late quests' blocks (issue #40): note the hero as having passed a self-dropping block, or roll for loose
    ceiling."""
    h = state["heroes"][hid]
    turn = state.get("turn") or {}
    key = cell_key(h["x"], h["y"])
    qt = _quest_trap(quest, key)
    if qt and qt.get("kind") == "block" and key not in (state.get("trapsGone") or []) \
            and key not in known_traps(state):
        if qt.get("auto"):
            watch = state.setdefault("trapWatch", {})
            if hid not in watch.get(key, []):
                watch[key] = watch.get(key, []) + [hid]
                turn["watched"] = (turn.get("watched") or []) + [key]     # for unwatch, if the move is undone
            return None
        if hurting_blocks(quest):
            return loose_ceiling(state, hid, fx)
    t = square_trap(state, quest, h["x"], h["y"])
    if not t:
        return None
    if t["sprung"]:
        if t["kind"] != "pit":
            return None
        # Into a pit that is already open (p.19: to reach a monster on the far side). The move ends here.
        turn["noUndo"] = True
        turn["moveLeft"] = 0
        dmg = fx_.damage_hero(state, hid, 1, f"{The(hid, state)} drops into the pit")
        if not h.get("alive") and state.get("active") == hid:
            end_turn(state)
        return {"trap": "pit", "at": [h["x"], h["y"]], "damage": dmg, "moveEnded": True}
    return spring(state, hid, cell_key(h["x"], h["y"]), t["kind"], "step", fx)


def loose_ceiling(state: GameState, hid: str, fx: dict[str, Any] | None = None) -> dict[str, Any]:
    """Quest 13: the hero stepped onto a falling-block square. 1 red die: 4 to 6 costs 1 Body, only a 6 with a
    helmet worn. Nothing falls, the move goes on (the book says no more), and the next step onto it rolls again.

    The roll is told in a scroll, hit or miss, and never put in ``state.dice``: that is the movement roll the board
    shows in its dice tray, and a lone trap die there looked like the hero's move (Dave, 12 Dec 2026)."""
    h = state["heroes"][hid]
    turn = state.get("turn") or {}
    turn["noUndo"] = True
    protected = {cards.norm(n) for n in ("Helmet", "Plate Mail", "Chainmail", "Borin's Armor", "Heavy Armor")}
    helmet = bool(protected & {cards.norm(a) for a in equipment.armor_pieces(h)})
    roll = dice.roll_red(1)
    # Now the heroes know this square: the board marks it (dust and stones on the floor, not the falling-block
    # tile, which the book says is never placed in this quest), so they can steer round it (Dave, 12 Dec 2026).
    known = state.setdefault("looseCeiling", [])
    if cell_key(h["x"], h["y"]) not in known:
        known.append(cell_key(h["x"], h["y"]))
    hit = roll[0] >= (6 if helmet else 4)
    out: dict[str, Any] = {"trap": "loose", "at": [h["x"], h["y"]], "roll": roll, "helmet": helmet}
    rolled = f"{The(hid, state)} rolls a {roll[0]} on the red die"
    if hit:
        note(state, fx, "Falling rubble!", f"{rolled}: stones break loose from the ceiling and strike "
             f"{the(hid, state)}{', denting the helmet' if helmet else ''}. 1 Body lost.", hid)
        out["damage"] = fx_.damage_hero(state, hid, 1, "Falling rubble")
        if not h.get("alive") and state.get("active") == hid:
            end_turn(state)
            out["turnEnded"] = True
    else:
        turned = helmet and roll[0] >= 4
        note(state, fx, "Loose ceiling", f"{rolled}: dust trickles from the ceiling"
             f"{', and the helmet turns a falling stone' if turned else ''}. No harm done.", hid)
        log(state, f"{rolled}: dust trickles from the ceiling. No harm done.", True)
        out["damage"] = 0
    return out


def drop_behind(state: GameState, quest: Quest, fx: dict[str, Any] | None = None) -> list[str]:
    """Quest 12: bring down every self-dropping block (``auto``) that every hero still on the board has passed,
    once nobody stands on it. It becomes rubble the heroes know about, blocking that way for good. Returns the
    squares that fell. Run after every action (hqgm.rules.after_change)."""
    watch = state.get("trapWatch") or {}
    if not watch:
        return []
    fell = []
    heroes = [hid for hid, h in state["heroes"].items() if h.get("alive")]
    gone = set(state.get("trapsGone") or [])
    for t in quest.get("traps") or []:
        key = cell_key(t["x"], t["y"])
        if not t.get("auto") or key in gone or key in known_traps(state) or key not in watch:
            continue
        if not heroes or any(hid not in watch[key] for hid in heroes):
            continue                                    # someone has not come past yet
        if hero_at(state, t["x"], t["y"]) or ally_at(state, t["x"], t["y"]) or key in monster_squares(state):
            continue                                    # it waits until the square is clear
        _mark(state, key, "block", True)
        del watch[key]
        fell.append(key)
        if state.get("turn"):
            state["turn"]["noUndo"] = True              # the move that brought it down cannot be taken back
        note(state, fx, "The ceiling collapses!", "With a roar the ceiling behind you comes down. Rubble now "
             "blocks that way back to the stairs for good.", heroes[0])
        log(state, "A falling block crashes down behind the heroes and seals the passage.", True)
    if not watch:
        state.pop("trapWatch", None)
    return fell


def unwatch(state: GameState, hid: str) -> None:
    """The hero takes the move back (hqgm.rules.intents.undo_move): they have not passed the self-dropping block
    they stepped onto during it after all."""
    turn = state.get("turn") or {}
    watch = state.get("trapWatch") or {}
    for key in turn.pop("watched", None) or []:
        if hid in watch.get(key, []):
            watch[key] = [h for h in watch[key] if h != hid]
            if not watch[key]:
                del watch[key]
    if "trapWatch" in state and not watch:
        del state["trapWatch"]


def left_block(state: GameState, hid: str) -> None:
    """After the step off fallen rubble: that step ends the turn (p.18)."""
    turn = state.get("turn") or {}
    if turn.get("leaveBlock"):
        log(state, f"{The(hid, state)} scrambles clear of the rubble.", True)
        end_turn(state)


def must_leave_block(state: GameState, hid: str) -> bool:
    """True while a hero on fresh rubble still has a square to step to (so may not just end the turn)."""
    turn = state.get("turn") or {}
    h = state["heroes"][hid]
    return bool(turn.get("leaveBlock")) and bool(free_neighbours(state, h["x"], h["y"]))


# ----- the two intents -----

def _beside_trap(state: GameState, h: Hero, x: int, y: int) -> str | None:
    """Why the hero is not right next to the trap on (x, y) (orthogonally, no wall or closed door between)."""
    if abs(x - h["x"]) + abs(y - h["y"]) != 1:
        return "Stand right next to the trap (not diagonally)."
    if step_edge_blocks(state.get("doors") or {}, h["x"], h["y"], x, y):
        return "A wall or a closed door is between you and the trap."
    return None


def _live_known_trap(state: GameState, x: int, y: int) -> Trap | None:
    """The trap the heroes know on (x, y) that a figure can step on (not a chest trap, not disarmed)."""
    key = cell_key(x, y)
    t = known_traps(state).get(key)
    if not t or t.get("kind") not in SQUARE_KINDS or key in (state.get("trapsGone") or []):
        return None
    return t


def jump_refusal(state: GameState, hid: str, trap: tuple[int, int], to: tuple[int, int], blocker: Blocker) -> str | None:
    """Why the hero may not jump the trap on ``trap`` to land on ``to``, or None (2 squares of movement; a trap
    they know of, right next to them; land beside it on another side, on a free square; never over another
    hero, who would share the pit if the jump fell short: Dave, 8 Dec 2026). ``blocker`` is what may stand on
    the landing square (hqgm.rules.figures.Blocker): the intent passes the full map, the options game/state."""
    h = state["heroes"][hid]
    (tx, ty), (lx, ly) = trap, to
    if fx_.has(h, "restrained"):
        return "Held fast by the vines. Free yourself first."
    if ((state.get("turn") or {}).get("moveLeft") or 0) < 2:
        return "Jumping a trap takes 2 squares of movement."
    t = _live_known_trap(state, tx, ty)
    if not t:
        return "There is no trap you know of on that square."
    if t.get("kind") == "block" and t.get("sprung"):
        return "Fallen rubble cannot be jumped."
    why = _beside_trap(state, h, tx, ty)
    if why:
        return why
    if abs(lx - tx) + abs(ly - ty) != 1 or (lx, ly) == (h["x"], h["y"]):
        return "Land on a square right next to the trap, on another side than the one you jump from."
    if step_edge_blocks(state.get("doors") or {}, tx, ty, lx, ly):
        return "A wall or a closed door is in the way of that landing square."
    what = blocker(lx, ly)
    if what:
        return f"You cannot land there: {what}."
    if hero_at(state, lx, ly):
        return "You cannot land on another hero."
    if hero_at(state, tx, ty, except_hero=hid):
        return "Another hero is on that square."
    return None


def jump_targets(state: GameState, hid: str, blocker: Blocker) -> list[dict[str, Any]]:
    """Every jump the hero may make now: {"trap": [x, y], "to": [x, y]} for each known trap and landing square
    :func:`jump_refusal` allows (the board's options)."""
    h = state["heroes"][hid]
    out = []
    for t in known_traps(state).values():
        if abs(t["x"] - h["x"]) + abs(t["y"] - h["y"]) != 1:
            continue
        for dx, dy in ORTHOGONAL:
            to = (t["x"] + dx, t["y"] + dy)
            if jump_refusal(state, hid, (t["x"], t["y"]), to, blocker) is None:
                out.append({"trap": [t["x"], t["y"]], "to": list(to)})
    return out


def jump(state: GameState, quest: Quest, trap: list[int], to: list[int], hid: str,
         fx: dict[str, Any] | None = None) -> dict[str, Any]:
    """Jump over a revealed trap (GDD section 11.4): roll 1d6 — on 2-6 clear it (costs 2 movement squares);
    on 1 trigger it and end the current Move action."""
    h = state["heroes"][hid]
    turn = state["turn"]
    tx, ty, lx, ly = int(trap[0]), int(trap[1]), int(to[0]), int(to[1])
    why = jump_refusal(state, hid, (tx, ty), (lx, ly), lambda x, y: blocker_at(state, quest, x, y))
    if why:
        raise Illegal(why)
    t = square_trap(state, quest, tx, ty)
    assert t is not None
    roll = dice.roll_d6(1)
    state["dice"] = {"label": f"{label(hid, state)} jumps", "d6": roll, "red": roll}
    turn["noUndo"] = True
    turn["moved"] = True
    turn["movedThisTurn"] = True
    if roll[0] == 1:
        log(state, f"{The(hid, state)} tries to jump the {KIND_NAMES[t['kind']]} (rolls 1) and falls short!", True)
        h["x"], h["y"] = tx, ty
        turn["moveLeft"] = 0
        reveal_from(state, quest, tx, ty)
        if t["sprung"]:
            dmg = fx_.damage_hero(state, hid, 1, "A pit trap")
            note(state, fx, "A pit!", f"{The(hid, state)} falls short and tumbles into the pit, losing {dmg} HP.", hid)
            out: dict[str, Any] = {"jumped": False, "roll": roll, "trap": "pit", "damage": dmg, "moveEnded": True}
            if not h.get("alive") and state.get("active") == hid:
                end_turn(state)
                out["turnEnded"] = True
            return out
        res = spring(state, hid, cell_key(tx, ty), t["kind"], "jump", fx)
        return {"jumped": False, "roll": roll, **res}
    h["x"], h["y"] = lx, ly
    turn["moveLeft"] -= 2
    reveal_from(state, quest, lx, ly)
    log(state, f"{The(hid, state)} leaps over the {KIND_NAMES[t['kind']]} (rolls {roll[0]}).", True)
    return {"jumped": True, "roll": roll, "at": [lx, ly]}


def disarm_refusal(state: GameState, hid: str, trap: tuple[int, int]) -> str | None:
    """Why the hero may not disarm the trap on ``trap`` now (GDD section 11.4): costs 1 Action, requires
    Dwarf (Dungeon Delver) or a Toolkit, adjacent to a revealed unsprung trap."""
    h = state["heroes"][hid]
    if turns.actions_left(state) <= 0:
        return "You have no Actions left this turn."
    if not has_ability(hid, "disarm") and not _has_tool_kit(state, hid):
        return "Only the Dwarf, or a hero carrying a Toolkit, can disarm traps."
    tx, ty = trap
    k = known_traps(state).get(cell_key(tx, ty))
    if not k or k.get("sprung"):
        return "You can only disarm a trap you have found and that has not been sprung."
    if fx_.has(h, "restrained"):
        return "Held fast by the vines. Free yourself first."
    if k["kind"] == "chest":
        if not can_melee(state.get("doors") or {}, h["x"], h["y"], tx, ty):
            return "Stand right next to the chest to disarm it."
        return None
    why = _beside_trap(state, h, tx, ty)
    if why:
        return why
    if hero_at(state, tx, ty) or cell_key(tx, ty) in monster_squares(state):
        return "Someone is standing on that trap."
    return None


def disarm(state: GameState, quest: Quest, trap: list[int], hid: str,
           fx: dict[str, Any] | None = None) -> dict[str, Any]:
    """Disarm a revealed trap (1 Action, GDD section 11.4): roll 1d6 — Dwarf succeeds on 2-6; Toolkit
    succeeds on 4-6; failing triggers the trap."""
    h = state["heroes"][hid]
    turn = state["turn"]
    who = label(hid, state)
    tx, ty = int(trap[0]), int(trap[1])
    why = disarm_refusal(state, hid, (tx, ty))
    if why:
        raise Illegal(why)
    natural = has_ability(hid, "disarm")
    need = 2 if natural else 4
    key = cell_key(tx, ty)
    k = known_traps(state)[key]
    roll = dice.roll_d6(1)
    state["dice"] = {"label": f"{who} disarms", "d6": roll, "red": roll}
    turn["noUndo"] = True
    failed = roll[0] < need
    name = KIND_NAMES[k["kind"]]
    out: dict[str, Any] = {"roll": roll, "need": need, "trap": k["kind"]}
    if k["kind"] == "chest":
        qt = _quest_trap(quest, key) or {}
        letter = qt.get("note")
        _gone(state, key)
        state["trapsDisarmed"] = (state.get("trapsDisarmed") or []) + ([letter] if letter else [])
        trap_def = ((quest.get("notes") or {}).get(letter or "") or {}).get("trap") or {}
        if failed and trap_def.get("do") is not None:
            log(state, trap_def.get("text") or "The trap springs!", True)
            out.update(disarmed=False, springs=letter)
        elif failed:
            dmg = fx_.damage_hero(state, hid, int(trap_def.get("damage") or 1), trap_def.get("text") or "The trap springs")
            if trap_def.get("poison"):
                h["poisonDamage"] = int(h.get("poisonDamage") or 0) + dmg
            out.update(disarmed=False, damage=dmg)
        else:
            log(state, f"{The(hid, state)} disarms the {name} (rolls {roll[0]}).", True)
            out["disarmed"] = True
            if trap_def.get("disarmText"):
                note(state, fx, "Trap disarmed", trap_def["disarmText"], hid)
        finish_action(state)
        if state.get("active") == hid and not h.get("alive"):
            end_turn(state)
        return out
    finish_action(state)
    if failed:
        log(state, f"{The(hid, state)} fumbles the {name} (rolls {roll[0]}, needed {need}+)!", True)
        h["x"], h["y"] = tx, ty
        reveal_from(state, quest, tx, ty)
        out.update(disarmed=False, **spring(state, hid, key, k["kind"], "disarm", fx))
        return out
    _gone(state, key)
    log(state, f"{The(hid, state)} disarms the {name} (rolls {roll[0]}). The square is safe now.", True)
    out["disarmed"] = True
    return out

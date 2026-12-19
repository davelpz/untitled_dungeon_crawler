"""Quest events: what a quest note does, and when it happens by itself (issue #6).

Quest notes (``notes`` in data/quests/questN.json) describe the letters on the map. Most are treasure or text.
A note can also *do* things, as a list of effects, and say *when* they happen:

    "X": {"kind": "event", "text": "...for Zargon...",
          "when": {"revealed": "X"},
          "do": [{"do": "revealAll", "openDoors": true},
                 {"do": "scroll", "title": "Alarm!", "text": "...read to the players..."},
                 {"do": "addAlly", "ally": {"id": "ragnar", "name": "Sir Ragnar", "x": 5, "y": 11, ...}}]}

``when`` (optional; without it Claude plays the note with ``trigger_event``):
* ``{"door": "V:7:11"}``: that door is open (Quest 5: the gargoyle wakes when the next door is opened);
* ``{"revealed": "X"}``: the room holding letter X has been revealed (Quest 2: Sir Ragnar is found);
* ``{"enter": "D"}``: a living hero stands in the room holding letter D (Quest 12: the Witch Lord wakes);
* ``{"killed": ["dw1", "dw2"]}``: every one of those monsters is dead (Quests 6, 11, 14: prizes).
Each is a fact game/state already records, so :func:`check` runs after every action (hqgm.actions,
hqgm.gm_tools) and plays each due note once (its letter goes into ``notesTaken``).

``do`` effects (:data:`EFFECTS`; each takes the effect dict and a :class:`Ctx`):
* ``revealAll`` (``openDoors``): every room, monster and door appears (Quest 2's alarm);
* ``scroll`` (``title``, ``text``): a parchment scroll every board shows, for text read to the players;
* ``addAlly`` (``ally``: id, name, x, y, body, defend, move, color, init): an ally joins, moved by the hero
  whose turn it is (Quest 2's Sir Ragnar);
* ``placeMonster`` (``monster``: id, t, x, y, optional name, stats and quest fields): a monster appears
  (Quest 12: the Witch Lord rises at X);
* ``wake`` (``monster``): a statue comes to life; it can be harmed once it has moved or attacked
  (Quests 5 and 11);
* ``attack`` (``monster``, ``hero``: "searcher" or a hero id): it attacks that hero at once if it stands next
  to them (Quest 11's gargoyle); otherwise Zargon moves it on his turn;
* ``revealSecretDoor`` (``door``): a secret door of the quest appears (Quest 5: Melar's key);
* ``moveFurniture`` (``furniture``, ``to``: a list of [x, y] squares in order of preference): the piece slides to
  the first square where its whole footprint is free (Quest 5: the throne slides off Melar's secret door);
* ``give`` (``item``; ``to``: "killer", "searcher" or a hero id; ``monster`` for "killer"): a hero gets an
  item (Quest 6: Grak's cloak for the Wizard; Quest 11: Orc's Bane for whoever kills the Dread warrior);
* ``stone`` (``turns``): the hero the effect concerns turns to stone for that many of their own turns
  (hqgm.rules.effects; Quest 7's purple flask, run from the quest's ``questItems`` when drunk);
* ``findEquipment``: the heroes' taken equipment is found in the note's room (Quest 6's cupboard,
  hqgm.rules.equipment); each hero collects theirs on entering it, which :func:`check` looks for.

Quest items run ``do`` lists too: ``questItems`` in the quest file names items that are not cards (Quest 7's
"Flask of Purple Liquid"), each with the ``do`` list that runs when a hero uses it (hqgm.rules.items), its
``hero`` being the one who used it. The list lives only in the quest file, which never reaches a browser, so
the players learn what the item does only by using it. Giving one adds its name (only) to game/state
``questItems``, so the board offers Use for it.

Treasure notes and trapped chests run ``do`` lists too (hqgm.rules.search): a treasure search that reveals a
secret door (Quest 5's E), a chest trap that wakes a statue instead of hurting (Quest 11's B).

Older notes say ``revealAll`` / ``openAllDoors`` / ``ally`` / ``title`` / ``scroll`` on the note itself (quest
maps already in a save); :func:`effects_of` reads those as the same effects.

What it does not own: the effects' own rules (reveal, allies, combat, search) and checking a quest file
(hqgm.quests).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

from .. import cards
from ..board import reg
from ..roster import monster_name, monster_stats
from . import Illegal, equipment
from . import effects as fx_
from .allies import add_ally
from .combat import attack_now, hero_weapons
from .figures import The, blocked_squares, furniture_in_place, mref, occupied, the
from .geometry import can_melee
from .movement import monster_reach, monster_route
from .reveal import QUEST_MONSTER_FIELDS, find_secret_door, log, reveal_all
from .schema import GameState, Monster, Note, Quest, QuestEffect


@dataclass
class Ctx:
    """What an effect may need: the state and quest, the note's letter, the hero it concerns (who opened the
    door, entered the room or searched), the fx id for an animation, and the rev and clock for a scroll."""
    state: GameState
    quest: Quest
    letter: str
    hero: str | None
    fx: dict[str, Any]
    rev: int
    now: int


Effect = Callable[[dict[str, Any], Ctx], dict[str, Any]]
EFFECTS: dict[str, Effect] = {}


def effect(name: str) -> Callable[[Effect], Effect]:
    def deco(fn: Effect) -> Effect:
        EFFECTS[name] = fn
        return fn
    return deco


# ----- the effects -----

@effect("revealAll")
def _reveal_all(e: dict[str, Any], c: Ctx) -> dict[str, Any]:
    found = reveal_all(c.state, c.quest, bool(e.get("openDoors")))
    return {"revealed": [m["id"] for m in found], "doorsOpened": bool(e.get("openDoors"))}


@effect("scroll")
def _scroll(e: dict[str, Any], c: Ctx) -> dict[str, Any]:
    c.state["note"] = {"id": f"n{c.rev}-{c.letter}", "title": e.get("title") or "Event", "text": e["text"],
                       "gold": 0, "hero": None, "ts": c.now}
    return {"scroll": e.get("title") or "Event"}


@effect("addAlly")
def _add_ally(e: dict[str, Any], c: Ctx) -> dict[str, Any]:
    escort = c.hero if c.hero in c.state["heroes"] else None
    a = add_ally(c.state, e["ally"], escort)
    return {"ally": dict(a)}


@effect("placeMonster")
def _place_monster(e: dict[str, Any], c: Ctx) -> dict[str, Any]:
    spec = dict(e["monster"])
    mid = spec["id"]
    if mid in (c.state.get("monsters") or {}) or mid in (c.state.get("dead") or []):
        return {"placed": None, "note": f"{mid} is already on the board or dead."}
    st = monster_stats(spec["t"])
    rec: dict[str, Any] = {"id": mid, "t": spec["t"], "x": int(spec["x"]), "y": int(spec["y"]), "name": spec.get("name")}
    for k in ("hp", "movement", "accuracy", "power", "evasion", "armor"):
        rec[k] = int(spec.get(k, st[k]))
    rec["maxHp"] = rec["hp"]
    for k in QUEST_MONSTER_FIELDS:
        if spec.get(k) is not None:
            rec[k] = spec[k]
    c.state.setdefault("monsters", {})[mid] = cast(Monster, rec)
    c.state.setdefault("seenM", []).append(mid)
    log(c.state, f"{monster_name(rec)} appears!", True)
    return {"placed": mid}


@effect("wake")
def _wake(e: dict[str, Any], c: Ctx) -> dict[str, Any]:
    m = (c.state.get("monsters") or {}).get(e["monster"])
    if not m or m.get("statue") != "asleep":
        return {"woke": None}
    m["statue"] = "awake"
    log(c.state, f"The statue comes to life: it is {monster_name(m)}!", True)
    return {"woke": e["monster"]}


def _hero_for(who: Any, c: Ctx, monster: str | None = None) -> str | None:
    """"searcher" (the hero the note concerns), "killer" (who destroyed ``monster``) or a hero id."""
    if who in (None, "searcher", "hero"):
        return c.hero
    if who == "killer":
        return (c.state.get("killedBy") or {}).get(monster or "") or c.hero
    return str(who) if who in c.state["heroes"] else None


@effect("attack")
def _attack(e: dict[str, Any], c: Ctx) -> dict[str, Any]:
    mid, hid = e["monster"], _hero_for(e.get("hero"), c)
    m = (c.state.get("monsters") or {}).get(mid)
    h = c.state["heroes"].get(hid or "")
    if not m or not h or not h.get("alive"):
        return {"attack": None}
    doors = c.state.get("doors") or {}
    move_ev = _approach(c, mid, str(hid)) if e.get("approach") else None
    if not can_melee(doors, m["x"], m["y"], h["x"], h["y"]):
        log(c.state, f"{monster_name(m)} is not next to {the(hid, c.state)}: it comes for them on Malakor's turn.", True)
        return {"attack": None, "note": "not adjacent"}
    if m.get("statue"):
        del m["statue"]                       # it has attacked: from now on it can be harmed
    out = attack_now(c.state, mid, str(hid), c.fx, f"e{c.letter}")
    if move_ev:
        shown = c.state.get("fx")
        if shown:
            shown["ev"].insert(0, move_ev)   # the board shows the step, then the blow
    return {"attack": hid, **out}


def _approach(c: Ctx, mid: str, hid: str) -> dict[str, Any] | None:
    """``approach``: the monster first steps, within its Move, to the nearest square from which it can attack the
    hero (Quest 11's gargoyle "springs to life and immediately attacks" whoever opened the chest, wherever in its
    room they stand). Returns the board's move event, or None when it already stands there or cannot get there."""
    m, h = c.state["monsters"][mid], c.state["heroes"][hid]
    doors = c.state.get("doors") or {}
    if can_melee(doors, m["x"], m["y"], h["x"], h["y"]):
        return None
    reach = monster_reach(c.state, c.quest, mid)
    spots = []
    for k, d in reach.items():
        sx, sy = (int(v) for v in k.split(","))
        if can_melee(doors, sx, sy, h["x"], h["y"]):
            spots.append((d, sx, sy))
    if not spots:
        return None
    _, tx, ty = min(spots)
    to = (tx, ty)
    route = monster_route(c.state, c.quest, mid, to)
    m["x"], m["y"] = to
    ev: dict[str, Any] = {"type": "move", "a": mref(m), "to": [m["x"], m["y"]]}
    if route:
        ev["path"] = route
    return ev


@effect("revealSecretDoor")
def _reveal_secret_door(e: dict[str, Any], c: Ctx) -> dict[str, Any]:
    key = e["door"]
    if not any(d["key"] == key for d in c.quest.get("secretDoors") or []):
        raise Illegal(f"Note {c.letter}: {key} is not a secret door of this quest.")
    if find_secret_door(c.state, key):
        log(c.state, "A secret door is revealed!", True)
    return {"secretDoor": key}


@effect("moveFurniture")
def _move_furniture(e: dict[str, Any], c: Ctx) -> dict[str, Any]:
    """Slide a piece of furniture to another square (Quest 5: the throne stands right in front of the secret door
    Melar's key reveals, and slides sideways to open the way). The piece goes to the first square in ``to``
    where its whole footprint is free of rock, other furniture, rubble and figures, so a hero standing on the
    preferred square does not end up under the throne. Its new place goes into game/state.furnitureMoved,
    which the blocking checks read (figures.furniture_in_place), and into the piece the boards draw."""
    fid = e["furniture"]
    piece = next((f for f in furniture_in_place(c.quest, c.state) if f["id"] == fid), None)
    if piece is None:
        raise Illegal(f"Note {c.letter}: there is no furniture {fid!r} on the board.")
    others: Quest = {**c.quest, "furniture": [f for f in c.quest.get("furniture", []) if f["id"] != fid]}
    taken = blocked_squares(c.state, others) | occupied(c.state)
    for x, y in e["to"]:
        cells = {f"{x + dx},{y + dy}" for dx in range(piece.get("w", 1)) for dy in range(piece.get("h", 1))}
        if not cells & taken:
            c.state.setdefault("furnitureMoved", {})[fid] = {"x": x, "y": y}
            if fid in (c.state.get("furniture") or {}):
                c.state["furniture"][fid].update(x=x, y=y)
            return {"furniture": fid, "x": x, "y": y}
    log(c.state, f"The {piece['t'].replace('_', ' ')} cannot slide: something stands in its way.", True)
    return {"furniture": fid, "stuck": True}


@effect("give")
def _give(e: dict[str, Any], c: Ctx) -> dict[str, Any]:
    hid = _hero_for(e.get("to"), c, e.get("monster"))
    if not hid:
        log(c.state, f"Nobody takes the {e['item']}: Malakor decides who finds it.", True)
        return {"give": None}
    h = c.state["heroes"][hid]
    card = cards.find(e["item"], "armory") or cards.find(e["item"], "artifacts") or {}
    if card.get("slot") == "weapon":
        h["weapons"] = hero_weapons(h) + [e["item"]]            # ready to fight with at once, kept afterwards
    else:
        c.state.setdefault("items", {}).setdefault(hid, []).append(e["item"])
    spec = (c.quest.get("questItems") or {}).get(e["item"])
    if spec is not None and "do" in spec and e["item"] not in (c.state.get("questItems") or []):
        # Only the name goes into game/state (the board offers Use for it); what it does stays in the quest.
        # An item with no "do" (Quest 12's Star of the West) is only carried: nothing to use.
        c.state["questItems"] = (c.state.get("questItems") or []) + [e["item"]]
    log(c.state, f"{The(hid, c.state)} takes the {e['item']}.", True)
    return {"give": e["item"], "to": hid}


@effect("stone")
def _stone(e: dict[str, Any], c: Ctx) -> dict[str, Any]:
    hid = _hero_for(e.get("hero"), c)
    h = c.state["heroes"].get(hid or "")
    if not h or not h.get("alive"):
        return {"stone": None}
    turns = int(e.get("turns") or 5)
    fx_.remove(h, "stone")
    fx_.add(h, "stone", c.letter, turns=turns)
    log(c.state, f"{The(hid, c.state)} turns into a stone statue for {turns} of their turns!", True)
    return {"stone": hid, "turns": turns}


@effect("findEquipment")
def _find_equipment(e: dict[str, Any], c: Ctx) -> dict[str, Any]:
    room = _room_of(c.quest, c.letter)
    return {"equipmentFound": room, "collected": equipment.found(c.state, room)}


@effect("mine")
def _mine(e: dict[str, Any], c: Ctx) -> dict[str, Any]:
    """Quest 10's mine entrance: from now on a hero in this note's room may take ``gold`` (hqgm.rules.intents
    take_gold); carrying it they may not attack or defend, and it is worth nothing at the end. The note's letter
    square is where the map draws the entrance, so ``x``/``y`` tell the board where to draw it (Dave, 11 Dec 2026:
    nothing showed where the entrance was)."""
    room = _room_of(c.quest, c.letter)
    at = (c.quest.get("letters") or {}).get(c.letter or "")
    c.state["mine"] = {"room": room, "gold": int(e.get("gold") or 0)}
    if at:
        c.state["mine"].update(x=int(at[0]), y=int(at[1]))
    return {"mine": room}


# ----- running notes -----

def effects_of(note: Note) -> list[QuestEffect]:
    """A note's effects: its ``do`` list, or the older flags on the note itself (quest maps in old saves)."""
    if note.get("do") is not None:
        return list(note["do"])
    out: list[dict[str, Any]] = []
    if note.get("revealAll"):
        out.append({"do": "revealAll", "openDoors": bool(note.get("openAllDoors"))})
    out.append({"do": "scroll", "title": note.get("title") or "Event", "text": note.get("scroll") or note["text"]})
    if note.get("ally"):
        out.append({"do": "addAlly", "ally": note["ally"]})
    return out


def apply(state: GameState, quest: Quest, letter: str, ops: list[dict[str, Any]], hero: str | None,
          fx: dict[str, Any], rev: int, now: int) -> list[dict[str, Any]]:
    """Run a list of effects in order. Returns one result per effect."""
    c = Ctx(state, quest, letter, hero, fx, rev, now)
    out = []
    for e in ops:
        fn = EFFECTS.get(str(e.get("do")))
        if fn is None:
            raise Illegal(f"Note {letter}: unknown effect {e.get('do')!r}. Known: {', '.join(EFFECTS)}.")
        out.append({"do": e["do"], **fn(e, c)})
    return out


def play(state: GameState, quest: Quest, letter: str, hero: str | None, fx: dict[str, Any],
         rev: int, now: int) -> dict[str, Any]:
    """Play note ``letter`` once: its effects, a log line, and the letter into ``notesTaken``."""
    note = (quest.get("notes") or {}).get(letter)
    if not note:
        raise Illegal(f"There is no note {letter!r} in this quest.")
    if letter in (state.get("notesTaken") or []):
        raise Illegal(f"Event {letter} has already happened.")
    state["notesTaken"] = (state.get("notesTaken") or []) + [letter]
    log(state, note["text"].split(".")[0] + ".", True)
    return {"event": letter, "effects": apply(state, quest, letter, effects_of(note), hero, fx, rev, now)}


def _room_of(quest: Quest, letter: str) -> str | None:
    at = (quest.get("letters") or {}).get(letter)
    return reg(int(at[0]), int(at[1])) if at else None


def due(state: GameState, quest: Quest, letter: str, note: Note) -> tuple[bool, str | None]:
    """Has note ``letter``'s ``when`` come true? Returns (due, the hero it concerns)."""
    when = note.get("when")
    if not when or letter in (state.get("notesTaken") or []):
        return False, None
    active = state.get("active")
    if "door" in when:
        return (state.get("doors") or {}).get(when["door"]) == "open", active
    if "revealed" in when:
        room = _room_of(quest, when["revealed"])
        return bool(room and (state.get("rooms") or {}).get(room)), active
    if "enter" in when:
        room = _room_of(quest, when["enter"])
        inside = [hid for hid, h in state["heroes"].items() if h.get("alive") and room and reg(h["x"], h["y"]) == room]
        return bool(inside), (active if active in inside else (inside[0] if inside else None))
    if "killed" in when:
        ids = list(when["killed"])
        dead = set(state.get("dead") or [])
        return bool(ids) and all(i in dead for i in ids), (state.get("killedBy") or {}).get(ids[-1]) if ids else None
    return False, None


def check(state: GameState, quest: Quest, fx: dict[str, Any], rev: int, now: int) -> list[dict[str, Any]]:
    """Play every note whose ``when`` has come true, until none is left (one event can set off another), and
    give back taken equipment to any hero now standing where it was found (Quest 6), and put on (or take
    off) artifacts that changed hands. Called after every action; cheap when nothing is due."""
    equipment.collect(state)
    played: list[dict[str, Any]] = []
    for _ in range(20):                         # a guard; real chains are one or two long
        ready = [(letter, hero) for letter, note in (quest.get("notes") or {}).items()
                 for ok, hero in [due(state, quest, letter, note)] if ok]
        if not ready:
            break
        for letter, hero in ready:
            if letter not in (state.get("notesTaken") or []):
                played.append(play(state, quest, letter, hero, fx, rev, now))
    equipment.wear(state)                       # after the notes: Grak's cloak is worn at once
    return played

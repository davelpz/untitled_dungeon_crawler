"""Resolving a hero's request: treasure, secret doors, traps, questions (reference doc section 5).

:func:`resolve_request` takes the open request (the first, or ``index``) and applies it:
* treasure: the quest note in the searcher's room wins (kind "treasure": its gold, once if ``once``, then the
  room is empty; kind "search": flavor text only). With no note, or once it is taken, a room note of kind
  "treasure" means nothing more is found; otherwise a card is drawn from the Treasure deck: gold, jewels and
  gems add gold, potions go to ``items``, Hazard! costs 1 Body and ends the searcher's turn, Wandering Monster
  puts the quest's wandering monster next to the searcher and it attacks at once (a defense is queued).
* secret doors: doors in the quest's ``secretDoors`` on the searcher's room, or in sight down their corridor,
  appear (as "closed" in ``doors``).
* traps: live traps in the quest's ``traps`` in the room or in sight become known (``game/state.traps``, see
  :mod:`hqgm.rules.traps`): the board draws them and offers Jump and Disarm. A chest trap found this way no
  longer springs on a treasure search (p.16: chest traps spring when a room is searched for treasure
  "before searching the room for traps").
* spell: answered with a pointer to cast_spell. other (a question) and ruling: cleared; ``ruling`` is logged.
Every result also shows as a parchment ``note`` on the board (deck draws flip their card instead).

Since 8 Dec 2026 the board's own searches (treasure, secret doors, traps) are resolved the moment the hero
asks (:func:`resolve_now`, called by the ``request`` action): Claude only relayed them, with no decision to
make (Dave: "is it really needed to involve Claude?"). Only a question, a spell request, or a search the
server cannot finish (:data:`AUTO_KINDS`, ``needs_ruling``) waits for Claude as an open request. Claude's
``resolve_request`` tool still resolves any open request, including searches left in old saves.

The deck draw itself is :func:`hqgm.deck.draw`; this module returns the deck patch for the caller to store.
Pure apart from dice.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .. import cards
from .. import deck as deckmod
from ..board import cell_key, door_cells, reg
from ..roster import is_monster_type, monster_name, new_monster
from . import Illegal, ask, events
from . import effects as fx_
from .combat import attack_now
from .figures import The, free_squares_around, label, the
from .reveal import find_secret_door, log, visible_corridor
from .schema import GameState, Hero, Note, Quest
from .traps import KIND_NAMES, found_by_search
from .turns import end_turn


def _note(state: GameState, rev: int, now: int, title: str, text: str, gold: int, hero: str) -> None:
    state["note"] = {"id": f"n{rev}", "title": title, "text": text, "gold": gold, "hero": hero, "ts": now}


def _room_note(quest: Quest, x: int, y: int) -> tuple[str, Note] | tuple[None, None]:
    room = reg(x, y)
    if not room:
        return None, None
    for letter, (lx, ly) in (quest.get("letters") or {}).items():
        if reg(lx, ly) == room and letter in (quest.get("notes") or {}):
            return letter, quest["notes"][letter]
    return None, None


def _in_view(state: GameState, quest: Quest, x: int, y: int) -> set[str]:
    """The searcher's room, or the corridor squares in their sight."""
    room = reg(x, y)
    if room:
        return {f"{cx},{cy}" for cy in range(19) for cx in range(26) if reg(cx, cy) == room}
    return visible_corridor(state, quest, x, y)


# Searches the server resolves by itself, the moment the hero asks.
AUTO_KINDS = frozenset({"treasure", "secret", "traps", "traps_and_secrets"})


def resolve_now(state: GameState, quest: Quest, deck: dict[str, Any] | None, rev: int, now: int,
                fx: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Resolve the request just added (the last one) on the spot. Returns (result, deck patch or None).

    When the server cannot finish it (the quest's wandering monster has no stat card, or no square is free
    next to the searcher) the card stays drawn and a ``ruling`` request takes its place, carrying the reason in
    ``need``: Claude sees it in get_situation (``next`` says resolve) and settles it, typically with
    place_monster, then clears it with resolve_request.
    """
    i = len(state.get("requests") or []) - 1
    result, patch = resolve_request(state, quest, deck, i, None, rev, now, fx)
    if result.get("needs_ruling"):
        r = {"hero": result["hero"], "kind": "ruling", "round": state.get("round"), "need": result["needs_ruling"]}
        h = state["heroes"][result["hero"]]
        r.update(x=h["x"], y=h["y"])
        if result.get("card"):
            r["card"] = result["card"]
        state.setdefault("requests", []).append(r)
        log(state, f"Malakor must rule on {the(result['hero'], state)}'s search. Type go in Claude.")
    return result, patch


@dataclass
class _Search:
    """One request being resolved: what every kind's resolver needs. ``result`` is what Claude gets back;
    each resolver adds to it."""

    state: GameState
    quest: Quest
    hid: str
    ruling: str | None
    rev: int
    now: int
    fx: dict[str, Any]
    result: dict[str, Any]

    @property
    def hero(self) -> Hero:
        return self.state["heroes"][self.hid]

    @property
    def who(self) -> str:
        return label(self.hid, self.state)

    def note(self, title: str, text: str, gold: int = 0) -> None:
        """The parchment the board shows for this result. Claude's ``ruling`` replaces the text."""
        _note(self.state, self.rev, self.now, title, self.ruling or text, gold, self.hid)


def resolve_request(state: GameState, quest: Quest, deck: dict[str, Any] | None,
                    index: int | None, ruling: str | None, rev: int, now: int,
                    fx: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Apply one open request. Returns (result for Claude, patch for zargon/deck or None)."""
    reqs = state.get("requests") or []
    if not reqs:
        raise Illegal("There is no open request.")
    i = 0 if index is None else int(index)
    if not 0 <= i < len(reqs):
        raise Illegal(f"Request index {i} is out of range (there are {len(reqs)}).")
    req = reqs[i]
    kind = req["kind"]
    if kind == "spell":
        raise Illegal("Spell requests are cast with cast_spell (players can also use the board's spell picker).")
    if kind not in ("other", "ruling", "treasure", "secret", "traps", "traps_and_secrets"):
        raise Illegal(f"Unknown request kind {kind!r}.")
    # Off the list before anything happens: a card that ends the turn (Hazard!) must find no open request, or
    # turns.end_turn hands an empty board to Claude instead of passing Zargon's turn (Quest 5, 9 Dec 2026).
    state["requests"] = [r for j, r in enumerate(reqs) if j != i]
    s = _Search(state, quest, req["hero"], ruling, rev, now, fx, {"hero": req["hero"], "kind": kind})
    deck_patch = None
    if kind in ("other", "ruling"):
        if ruling and req.get("text"):
            ask.answer(state, req, ruling, rev, now)
        elif ruling:
            log(state, ruling, True)
        s.result["answered"] = bool(ruling)
    elif kind == "treasure":
        deck_patch = _search_treasure(s, deck, req["x"], req["y"])
    else:
        _search_secrets_or_traps(s, kind)
    return s.result, deck_patch


def _search_treasure(s: _Search, deck: dict[str, Any] | None, x: int, y: int) -> dict[str, Any] | None:
    """A treasure search from (x, y): the room's quest note wins; without one, a Treasure card. Returns the
    deck patch when a card was drawn."""
    state = s.state
    letter, note = _room_note(s.quest, x, y)
    if not note:
        return _draw_treasure(s, deck)
    taken = letter in (state.get("notesTaken") or [])
    waiting = [mid for mid in (note.get("requires") or {}).get("killed", []) if mid not in (state.get("dead") or [])]
    if note.get("noTreasure"):
        # Quest 2's cell, Quest 6's cell: the quest says nothing can be found here.
        s.note("Nothing", note.get("noTreasureText") or "There is no treasure to find here.")
        log(state, f"{The(s.hid, state)} searches, but there is nothing to find here.", True)
        s.result.update(questNote=letter, noTreasure=True)
    elif note.get("kind") == "treasure" and waiting and not taken:
        # Quest 7 (Wardoz), Quest 10 (two Dread warriors): the treasure is found only once they are destroyed.
        s.note("Nothing yet", note.get("waitingText") or "You find nothing... yet.")
        log(state, f"{The(s.hid, state)} searches but finds nothing yet.", True)
        s.result.update(questNote=letter, waitingFor=waiting)
    elif note.get("kind") == "search":
        s.note("Search", note["text"])
        log(state, f"{The(s.hid, state)} searches: {s.ruling or note['text']}", True)
        s.result.update(questNote=letter, text=note["text"])
    elif note.get("kind") == "treasure" and not taken:
        _quest_treasure(s, str(letter), note)
    elif note.get("kind") == "treasure":
        s.note("Nothing", "Someone has already searched here. You find nothing.")
        log(state, f"{The(s.hid, state)} searches but finds nothing more.", True)
        s.result.update(questNote=letter, alreadyTaken=True)
    else:
        return _draw_treasure(s, deck)
    return None


def _quest_treasure(s: _Search, letter: str, note: Note) -> None:
    """The treasure a quest note puts in the room: its trap first (a trapped chest), then gold and items, and
    the note's own effects (``do``)."""
    state, h = s.state, s.hero
    _spring_chest_trap(s, letter, note)
    if not h.get("alive", True):
        s.result.update(questNote=letter, gold=0, items=[])
        return
    gold = int(note.get("gold") or 0)
    h["gold"] = (h.get("gold") or 0) + gold
    for item in note.get("items") or []:
        state.setdefault("items", {}).setdefault(s.hid, []).append(item)
    if note.get("once"):
        state["notesTaken"] = (state.get("notesTaken") or []) + [letter]
    s.note("Treasure", note["text"], gold)
    if note.get("do") is not None:
        # Quest 5's E: Melar's key, and the throne slides aside to reveal a secret door.
        s.result["effects"] = events.apply(state, s.quest, letter, note["do"], s.hid, s.fx, s.rev, s.now)
    log(state, f"{The(s.hid, s.state)} finds treasure" + (f": {gold} gold." if gold else "."), True)
    s.result.update(questNote=letter, gold=gold, items=note.get("items") or [])


def _spring_chest_trap(s: _Search, letter: str, note: Note) -> None:
    """A trapped chest (Quest 2, note A): searching before the trap is disarmed, or found by a search for
    traps (p.16), springs it. A trap with its own effects (Quest 11's B: the gargoyle wakes and attacks) runs
    those instead of hurting."""
    state, quest = s.state, s.quest
    trap = note.get("trap")
    found_first = any(t.get("kind") == "chest" and t.get("furniture") in
                      {f["id"] for f in quest.get("furniture") or [] if f.get("note") == letter}
                      for t in (state.get("traps") or {}).values())
    if not trap or letter in (state.get("trapsDisarmed") or []) or found_first:
        return
    state["trapsDisarmed"] = (state.get("trapsDisarmed") or []) + [letter]   # sprung: it is spent
    if trap.get("do") is not None:
        if trap.get("text"):
            log(state, trap["text"], True)
        s.result["trapSprung"] = {"effects": events.apply(state, quest, letter, trap["do"], s.hid, s.fx, s.rev, s.now)}
    else:
        dmg = fx_.damage_hero(state, s.hid, int(trap.get("damage") or 1), trap.get("text") or "A trap springs")
        if trap.get("poison"):
            s.hero["poisonDamage"] = int(s.hero.get("poisonDamage") or 0) + dmg   # Venom Antidote can heal it
        s.result["trapSprung"] = {"damage": dmg, "poison": bool(trap.get("poison"))}


def _draw_treasure(s: _Search, deck: dict[str, Any] | None) -> dict[str, Any]:
    """No quest treasure here: draw a Treasure card and apply it. Returns the deck patch."""
    state, hid, h = s.state, s.hid, s.hero
    if not deck:
        raise Illegal("zargon/deck does not exist: it is made when a quest starts (load_quest).")
    try:
        card, deck_patch = deckmod.draw(deck, hid, state.get("round") or 1)
    except ValueError as e:
        raise Illegal(f"{e}. A new deck is shuffled when a quest starts (load_quest).") from None
    ctype = cards.treasure_type(card)
    s.result["card"] = card
    if ctype == "gold":
        gold = cards.treasure_gold(card)
        h["gold"] = (h.get("gold") or 0) + gold
        log(state, f"{The(s.hid, state)} draws {card}: {gold} gold.", True)
        s.result["gold"] = gold
    elif ctype == "potion":
        state.setdefault("items", {}).setdefault(hid, []).append(card)
        log(state, f"{The(s.hid, state)} draws {card} and keeps it.", True)
    elif ctype == "hazard":
        fx_.damage_hero(state, hid, 1, f"{card}")
        if state.get("phase") == "heroes" and state.get("active") == hid:
            end_turn(state)
            s.result["turnEnded"] = True
    elif ctype == "wandering_monster":
        s.result.update(_wandering(state, s.quest, hid, s.fx))
    else:
        log(state, f"{The(s.hid, state)} draws {card}.", True)
    return deck_patch


def _search_secrets_or_traps(s: _Search, kind: str) -> None:
    """Search for traps and/or secret doors in the searcher's room or in sight down their corridor (GDD §11.4)."""
    state, quest, h = s.state, s.quest, s.hero
    view = _in_view(state, quest, h["x"], h["y"])
    found_doors: list[str] = []
    traps_found: list[Any] = []

    if kind in ("secret", "traps_and_secrets"):
        for d in quest.get("secretDoors") or []:
            if d.get("search") is False:
                continue
            ax, ay, bx, by = door_cells(d["d"], d["x"], d["y"])
            if (cell_key(ax, ay) in view or cell_key(bx, by) in view) and d["key"] not in (state.get("doors") or {}):
                find_secret_door(state, d["key"])
                found_doors.append(d["key"])
    if kind in ("traps", "traps_and_secrets"):
        traps_found = found_by_search(state, quest, view)

    if kind == "traps_and_secrets":
        parts = []
        if traps_found:
            names = [KIND_NAMES.get(t["kind"], t["kind"]) for t in traps_found]
            parts.append(f"You find {'a ' + names[0] if len(names) == 1 else str(len(names)) + ' traps'}!")
        if found_doors:
            parts.append(f"You find {'a secret door' if len(found_doors) == 1 else str(len(found_doors)) + ' secret doors'}!")
        text = s.ruling or (" ".join(parts) if parts else "You search carefully but find no traps or secret doors.")
        s.result["found"] = {"traps": traps_found, "secretDoors": found_doors}
        s.note("Traps & Secret Doors", text)
        log(state, f"{The(s.hid, s.state)} searches for traps and secret doors: {text}", True)
    elif kind == "secret":
        default_text = ("You find a secret door!" if found_doors
                        else "You search the walls carefully but find no secret doors.")
        text = s.ruling or default_text
        s.result["found"] = found_doors
        s.note("Secret doors", text)
        log(state, f"{The(s.hid, s.state)} searches for secret doors: {text}", True)
    else:
        names = [KIND_NAMES.get(t["kind"], t["kind"]) for t in traps_found]
        text = s.ruling or (f"You find {'a ' + names[0] if len(names) == 1 else str(len(names)) + ' traps'}! "
                            "Jump it, or the Dwarf (or a hero with a Toolkit) can disarm it."
                            if traps_found else "You search carefully but find no traps.")
        s.result["found"] = traps_found
        s.note("Traps", text)
        log(state, f"{The(s.hid, s.state)} searches for traps: {text}", True)


def _wandering(state: GameState, quest: Quest, hid: str, fx: dict[str, Any]) -> dict[str, Any]:
    """The quest's wandering monster appears next to the searcher and attacks at once."""
    kind = quest.get("wandering")
    if kind is None and quest.get("wanderingText"):
        log(state, quest["wanderingText"], True)            # Quest 10: Ollar's ghost chuckles and vanishes
        return {"wanderingText": quest["wanderingText"]}
    if not is_monster_type(kind):
        return {"needs_ruling": f"The quest's wandering monster ({kind!r}) has no stat card here; place it with place_monster."}
    h = state["heroes"][hid]
    squares = free_squares_around(state, quest, h["x"], h["y"], 1)
    if not squares:
        return {"needs_ruling": "No free square near the searcher for the wandering monster."}
    x, y = squares[0]
    used = set(state.get("monsters") or {}) | set(state.get("dead") or []) | {m["id"] for m in quest.get("monsters", [])}
    n = 1
    while f"wm{n}" in used:
        n += 1
    mid = f"wm{n}"
    m = new_monster(str(kind), mid, x, y)
    state.setdefault("monsters", {})[mid] = m
    state.setdefault("seenM", []).append(mid)
    adjacent = abs(x - h["x"]) + abs(y - h["y"]) == 1
    out: dict[str, Any] = {"monster": mid, "at": [x, y]}
    log(state, f"A wandering {monster_name(m)} stalks {the(hid, state)}!", True)
    if adjacent:
        out.update(attack_now(state, mid, hid, fx, "w"))
    else:
        out["note"] = "No square right next to the searcher was free, so it could not attack at once."
    return out

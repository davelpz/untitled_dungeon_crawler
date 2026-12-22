"""Figures on the board and the squares they may use: the shared lower layer of the rules (issue #4).

Heroes, allies (Sir Ragnar) and monsters all stand on squares, block squares, step and get hurt by traps.
Before this module each rules module rebuilt "who stands where" and "what blocks this square" for itself,
which had drifted apart in small ways. Everything here is a pure read of ``state`` (game/state) and
``quest`` (the private zargon/questN map); nothing is changed.

What it owns:
* :func:`label`: a hero's display name, the name the players gave them ("Borin", issue #98) or else their type
  ("Dwarf"); :func:`the` / :func:`The` for a sentence ("Borin", "the Dwarf"), :func:`full_label` for Claude
  ("Borin (Dwarf)"); and :func:`mref`, the monster reference the combat animations use.
* Occupancy: :func:`hero_squares`, :func:`monster_squares`, :func:`ally_squares`, :func:`occupied`,
  :func:`hero_at`, :func:`ally_at`, :func:`living_allies`, :func:`on_stairs`.
* Squares nobody may enter: :func:`known_traps`, :func:`rubble`, :func:`in_pit`, :func:`furniture_in_place`,
  :func:`blocked_squares` (from the full quest map, or from what the heroes know), and :func:`blocker_at` /
  :func:`public_blocker_at` (the same per square, with a reason a player can read, plus figures).
* Refusals shared by an intent (which refuses with the reason) and the board's options (which offer only what
  the same check allows), so the two never disagree (issue #76, the #62 pattern): :func:`step_refusal` and
  :func:`check_step` (orthogonal, no wall or closed door, nothing in the way, for heroes and allies alike),
  :func:`hero_step_refusal`, :func:`move_end_refusal`, :func:`door_refusal`, :func:`search_refusal`. Each
  takes what it may know as an argument: the server passes the full map, the options pass game/state only.
* :func:`free_neighbours`: where a figure standing on fallen rubble may step off to, from what the
  players can see.
* :func:`can_see`: line of sight between two squares (walls, closed doors, blocked squares and figures).
* :func:`free_squares_around`: the nearest free squares to a point (summoned and wandering monsters).

What it does not own: the rules that use these (moving, traps, combat, spells). It imports only the board,
geometry and reveal, so every other rules module can import it at the top without a cycle (issue #5).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, cast

from ..board import cell_key, door_cells, layout_for, parse_edge
from ..roster import hero_label
from . import Illegal
from .geometry import los, step_edge_blocks
from .reveal import all_blocked, rock_set
from .schema import Ally, GameState, Monster, Note, Quest, QuestFurniture, Trap

ORTHOGONAL = ((1, 0), (-1, 0), (0, 1), (0, -1))

# What stands on a square, for a refusal: a reason a player can read ("a monster"), or None when it is free.
# The server passes the full quest map (blocker_at), the board's options what the heroes know (public_blocker_at).
Blocker = Callable[[int, int], str | None]


# ----- names -----

# A hero may have a name the players gave them (the New campaign screen or the armory, issue #98): it is kept
# on the hero in the campaign (campaign.heroes[hid].name) and copied into game/state at the start of each quest
# (game/state.heroes[hid].name). ``where`` is either document: anything with a "heroes" map. Without it, or
# for a hero without a name, the type from their character card is used ("Dwarf"), as before names existed.

def hero_name(hid: str | None, where: Mapping[str, Any] | None) -> str | None:
    """The name the players gave this hero in ``where`` (game/state or the campaign), or None."""
    heroes = (where or {}).get("heroes") or {}
    h = heroes.get(hid) if hid else None
    name = h.get("name") if isinstance(h, Mapping) else None
    return name.strip() if isinstance(name, str) and name.strip() else None


def label(hid: str | None, where: Mapping[str, Any] | None = None) -> str:
    """A hero's display name for log lines and messages: their name ("Borin") or else their type ("Dwarf"). An
    unknown id (an ally such as "ragnar") comes back as is."""
    return hero_name(hid, where) or hero_label(hid)


def the(hid: str | None, where: Mapping[str, Any] | None = None) -> str:
    """A hero in the middle of a sentence: "Borin", or "the Dwarf" for a hero without a name."""
    return hero_name(hid, where) or f"the {hero_label(hid)}"


def The(hid: str | None, where: Mapping[str, Any] | None = None) -> str:  # noqa: N802 (reads as the sentence it starts)
    """A hero at the start of a sentence: "Borin", or "The Dwarf" for a hero without a name."""
    return hero_name(hid, where) or f"The {hero_label(hid)}"


def full_label(hid: str | None, where: Mapping[str, Any] | None = None) -> str:
    """For Claude: the name with the type, so the rules still read right ("Borin (Dwarf)"); "Dwarf" without one."""
    name = hero_name(hid, where)
    return f"{name} ({hero_label(hid)})" if name else hero_label(hid)


def mref(m: Monster) -> dict[str, Any]:
    """The reference to a monster that combat animations (game/state.fx) carry. ``titled`` is only there for a
    monster whose name is a title: the call-outs say "the Witch Lord" but "Balur" (who() in voice.js)."""
    ref: dict[str, Any] = {"k": "m", "id": m["id"], "t": m["t"], "name": m.get("name"), "x": m["x"], "y": m["y"]}
    return ref | {"titled": True} if m.get("titled") else ref


# ----- hit points & quest room notes -----

def fig_hp(fig: Mapping[str, Any], default: int = 0) -> int:
    """Current HP of a hero, monster, or ally (falling back to legacy ``body``)."""
    if fig.get("hp") is not None:
        return int(fig["hp"])
    if fig.get("body") is not None:
        return int(fig["body"])
    return default


def fig_max_hp(fig: Mapping[str, Any], default: int | None = None) -> int:
    """Maximum HP of a hero, monster, or ally (falling back to legacy ``maxBody``, or current HP)."""
    if fig.get("maxHp") is not None:
        return int(fig["maxHp"])
    if fig.get("maxBody") is not None:
        return int(fig["maxBody"])
    return fig_hp(fig) if default is None else default


def set_fig_hp(fig: Any, val: int) -> None:
    """Set a figure's current HP, keeping legacy ``body`` in sync when present."""
    d = cast(dict[str, Any], fig)
    d["hp"] = val
    if "body" in d:
        d["body"] = val


def room_note(quest: Quest, x: int, y: int) -> tuple[str, Note] | tuple[None, None]:
    """The quest note whose letter sits in the same room as ``(x, y)``, or ``(None, None)``."""
    layout = layout_for(quest)
    room = layout.reg(x, y)
    if not room:
        return None, None
    notes = quest.get("notes") or {}
    for letter, (lx, ly) in (quest.get("letters") or {}).items():
        if layout.reg(lx, ly) == room and letter in notes:
            return letter, notes[letter]
    return None, None


# ----- who stands where -----

def living_allies(state: GameState) -> list[Ally]:
    return [a for a in (state.get("allies") or {}).values() if a.get("alive", True)]


def ally_squares(state: GameState) -> set[str]:
    """Squares holding a living ally."""
    return {cell_key(a["x"], a["y"]) for a in living_allies(state)}


def ally_at(state: GameState, x: int, y: int) -> Ally | None:
    return next((a for a in living_allies(state) if (a["x"], a["y"]) == (x, y)), None)


def hero_squares(state: GameState, except_hero: str | None = None) -> set[str]:
    """Squares holding a living hero (a fallen hero does not block)."""
    return {cell_key(h["x"], h["y"]) for hid, h in state["heroes"].items() if h.get("alive") and hid != except_hero}


def hero_at(state: GameState, x: int, y: int, except_hero: str | None = None) -> str | None:
    """The id of a living hero on (x, y), other than ``except_hero``, or None."""
    return next((hid for hid, h in state["heroes"].items()
                 if hid != except_hero and h.get("alive") and (h["x"], h["y"]) == (x, y)), None)


def monster_squares(state: GameState, except_monster: str | None = None) -> set[str]:
    """Squares holding a monster on the board."""
    return {cell_key(m["x"], m["y"]) for mid, m in (state.get("monsters") or {}).items() if mid != except_monster}


def occupied(state: GameState) -> set[str]:
    """Squares holding any figure: living heroes, monsters and living allies. Used for line of sight, for
    stepping off rubble and for placing new monsters: an ally (Sir Ragnar) counts like a hero everywhere."""
    return hero_squares(state) | monster_squares(state) | ally_squares(state)


def on_stairs(state: GameState, x: int, y: int) -> bool:
    """Is (x, y) on the 2 x 2 stairway? Figures may share it (heroes start there together)."""
    st = (state.get("board") or {}).get("stairs")
    if not st:
        return False
    return bool(st["x"] <= x < st["x"] + 2 and st["y"] <= y < st["y"] + 2)


# ----- squares nobody may enter -----

def known_traps(state: GameState) -> dict[str, Trap]:
    """The traps the heroes know about: game/state.traps, {"x,y": {...}} (hqgm.rules.traps owns them)."""
    return state.get("traps") or {}


def in_pit(state: GameState, x: int, y: int) -> bool:
    """A hero (or ally) on (x, y) is down in a sprung pit."""
    t = known_traps(state).get(cell_key(x, y))
    return bool(t and t.get("kind") == "pit" and t.get("sprung"))


def rubble(state: GameState) -> set[str]:
    """Squares under a sprung falling block: blocked for heroes and monsters for the rest of the quest."""
    return {k for k, t in known_traps(state).items() if t.get("kind") == "block" and t.get("sprung")}


def furniture_in_place(quest: Quest, state: GameState | None = None) -> list[QuestFurniture]:
    """The quest's furniture minus pieces carried off (Quest 4's chests: game/state.furnitureGone), each where
    it stands now: a piece a quest event slid aside (Quest 5's throne: game/state.furnitureMoved) is at its new
    square, so it blocks there and no longer blocks where the quest map put it."""
    gone = set((state or {}).get("furnitureGone") or [])
    moved = (state or {}).get("furnitureMoved") or {}
    return [cast(QuestFurniture, {**f, **moved[f["id"]]}) if f["id"] in moved else f
            for f in quest.get("furniture", []) if f["id"] not in gone]


def blocked_squares(state: GameState, quest: Quest | None = None) -> set[str]:
    """Squares no figure may enter: rock, blocked squares, furniture (its whole footprint) and fallen rubble.
    Figures are not included (each caller decides about those).

    With ``quest``: from the full quest map, revealed or not (the server: Zargon's monsters, summons, a check
    that refuses). Without: only what the heroes know from game/state (the board's options), so nothing hidden
    is avoided and given away. One helper for both, so the two lists cannot drift apart (issue #76)."""
    layout = layout_for(quest if quest is not None else state)
    if quest is not None:
        out = set(rock_set(quest)) | set(layout.void) | {cell_key(b["x"], b["y"]) for b in quest.get("blocked", [])}
        pieces: list[Any] = furniture_in_place(quest, state)
    else:
        out = set((state.get("board") or {}).get("rock") or []) | set(layout.void)
        out |= {cell_key(b["x"], b["y"]) for b in (state.get("blocked") or {}).values()}
        pieces = list((state.get("furniture") or {}).values())
    for f in pieces:
        for dy in range(f.get("h", 1)):
            for dx in range(f.get("w", 1)):
                out.add(cell_key(f["x"] + dx, f["y"] + dy))
    return out | rubble(state)


def blocker_at(state: GameState, quest: Quest, x: int, y: int,
               through_rock: bool = False, through_monsters: bool = False) -> str | None:
    """What stops a hero or an ally from stepping onto (x, y), using the full quest map; None when free.

    Checked against the private map on purpose: something the heroes cannot see yet (a hidden monster, a
    blocked square) still stops them, and the board re-renders with it revealed. Heroes may pass over other
    heroes (whether a move may END on one is the caller's check). Pass Through Rock lets a hero cross rock,
    Veil of Mist lets them pass monsters (M6 effects).
    """
    layout = layout_for(quest)
    key = cell_key(x, y)
    if not layout.is_playable(x, y):
        return "the edge of the board"
    if key in rock_set(quest) and not through_rock:
        return "solid rock"
    if any((b["x"], b["y"]) == (x, y) for b in quest.get("blocked", [])):
        return "a blocked square"
    if key in rubble(state):
        return "fallen rubble"
    for f in furniture_in_place(quest, state):
        if f["x"] <= x < f["x"] + f["w"] and f["y"] <= y < f["y"] + f["h"]:
            return "furniture"
    if through_monsters:
        return None
    if key in monster_squares(state):
        return "a monster"
    seen = set(state.get("seenM") or [])
    if any((m["x"], m["y"]) == (x, y) and m["id"] not in seen for m in quest.get("monsters", [])):
        return "a monster"   # not revealed yet; the step is refused and the board re-renders
    return None


def public_blocker_at(state: GameState, x: int, y: int, through_rock: bool = False,
                      through_monsters: bool = False) -> str | None:
    """:func:`blocker_at` from what the heroes know (game/state only), with the same reasons: what the board's
    options use, so a hidden monster or blocked square is not avoided (the server refuses the step when it is
    sent, and the board re-renders with it revealed)."""
    layout = layout_for(state)
    key = cell_key(x, y)
    if not layout.is_playable(x, y):
        return "the edge of the board"
    if key in set((state.get("board") or {}).get("rock") or []) and not through_rock:
        return "solid rock"
    if any((b["x"], b["y"]) == (x, y) for b in (state.get("blocked") or {}).values()):
        return "a blocked square"
    if key in rubble(state):
        return "fallen rubble"
    for f in (state.get("furniture") or {}).values():
        if f["x"] <= x < f["x"] + f.get("w", 1) and f["y"] <= y < f["y"] + f.get("h", 1):
            return "furniture"
    if not through_monsters and key in monster_squares(state):
        return "a monster"
    return None


def step_refusal(state: GameState, frm: tuple[int, int], to: tuple[int, int], blocker: Blocker,
                 through_rock: bool = False) -> str | None:
    """Why a one-square step may not be taken, or None: the checks every step shares, for a hero or an ally
    (orthogonal, no wall or closed door unless ``through_rock``, nothing in the way). ``blocker`` says what
    stands on the square (see :data:`Blocker`), already told about Pass Through Rock and Veil of Mist.
    Whether the move may END on the square differs per mover (:func:`move_end_refusal` for a hero)."""
    (fx, fy), (x, y) = frm, to
    if abs(x - fx) + abs(y - fy) != 1:
        return "One square at a time, never diagonally."
    if not through_rock and step_edge_blocks(state.get("doors") or {}, fx, fy, x, y, layout=layout_for(state)):
        return "A wall or a closed door is in the way."
    what = blocker(x, y)
    return f"The way is blocked by {what}." if what else None


def check_step(state: GameState, quest: Quest, frm: tuple[int, int], to: tuple[int, int], *,
               through_rock: bool = False, through_monsters: bool = False) -> None:
    """:func:`step_refusal` against the full quest map, raising :class:`Illegal` (the step intents)."""
    why = step_refusal(state, frm, to, lambda x, y: blocker_at(state, quest, x, y, through_rock, through_monsters),
                       through_rock)
    if why:
        raise Illegal(why)


def move_end_refusal(state: GameState, hid: str, x: int, y: int) -> str | None:
    """Why the hero's move may not end on (x, y), or None: never on another hero (except on the stairway, where
    they all start) and never on an ally. The board offers only squares this allows; the last step checks it."""
    if hero_at(state, x, y, except_hero=hid) and not on_stairs(state, x, y):
        return "A move cannot end on another hero."
    ally = ally_at(state, x, y)
    if ally:
        return f"A move cannot end on {ally['name']}."
    return None


def hero_step_refusal(state: GameState, hid: str, frm: tuple[int, int], to: tuple[int, int], blocker: Blocker, *,
                      last: bool = False, through_rock: bool = False) -> str | None:
    """Why the hero may not take this one-square step, or None: :func:`step_refusal`, then (on the ``last``
    step of a move) :func:`move_end_refusal`, then no stepping into a pit another hero is down in. The step
    intent refuses with it; the board's movement planner passes only steps it allows (issue #76: before, the
    planner sent heroes through a pit with a hero in it and the server stopped them halfway)."""
    why = step_refusal(state, frm, to, blocker, through_rock)
    if why:
        return why
    x, y = to
    if last:
        why = move_end_refusal(state, hid, x, y)
        if why:
            return why
    if hero_at(state, x, y, except_hero=hid) and in_pit(state, x, y):
        return "Another hero is down in that pit."
    return None


def door_refusal(state: GameState, hid: str, key: str) -> str | None:
    """Why the hero may not open door ``key`` from the board now, or None: it must be a door the heroes know
    about, still closed, with the hero on one of its two squares. (A false door, Quest 12, is in the private
    map only: the open-door intent refuses it after this.)"""
    doors = state.get("doors") or {}
    if key not in doors:
        return "No known door there."
    if doors[key] == "open":
        return "That door is already open."
    h = state["heroes"][hid]
    d, x, y = parse_edge(key)
    ax, ay, bx, by = door_cells(d, x, y)
    if (h["x"], h["y"]) not in ((ax, ay), (bx, by)):
        return "Stand next to the door to open it."
    return None


def free_neighbours(state: GameState, x: int, y: int) -> list[tuple[int, int]]:
    """Free squares next to (x, y) that the figure standing there may step to: for leaving fallen rubble.

    Uses only what the players can see (rock, revealed blocked squares and furniture, rubble, figures), so
    the board can tell the player the same thing. Another hero, a monster or an ally on a square makes it
    unusable (a move cannot end on them); the figure on (x, y) itself does not count.
    """
    layout = layout_for(state)
    doors = state.get("doors") or {}
    blocked = blocked_squares(state) | (occupied(state) - {cell_key(x, y)})
    return [(nx, ny) for nx, ny in ((x + dx, y + dy) for dx, dy in ORTHOGONAL)
            if layout.is_playable(nx, ny) and cell_key(nx, ny) not in blocked
            and not step_edge_blocks(doors, x, y, nx, ny, layout=layout)]


# ----- sight and space -----

def search_refusal(state: GameState, hid: str, kind: str,
                   sees: Callable[[tuple[int, int], tuple[int, int]], bool]) -> str | None:
    """Why the hero may not make this search now, or None when they may (rulebook p.15 and p.16):

    * treasure: only inside a room, only "if the room is uninhabited by monsters", and "each individual hero
      may only search the room once";
    * secret doors and traps: only "if there are no monsters visible to you".

    ``sees(a, b)`` is the line of sight to use: the server passes the full map (``can_see``), the board's
    options pass what the heroes know (hqgm.rules.options). Monsters on the board are the ones the heroes
    have seen, so nothing hidden is given away. Shared by the request intent (which refuses) and the options
    (which grey the button out with the same words), so the two never disagree (Dave, 9 Dec 2026: since
    searches resolve on the server nothing checked this; Claude used to, as game master)."""
    h = state["heroes"][hid]
    # A statue still asleep (Quests 5 and 11: "appears to be a stone statue") is not a monster to the heroes
    # until it wakes, so it does not stop a search. In Quest 11 it must not: searching the chest beside it is
    # what wakes it (Dave, 11 Dec 2026: no search was offered in that room).
    layout = layout_for(state)
    monsters = [m for m in (state.get("monsters") or {}).values() if m.get("statue") != "asleep"]
    if kind == "treasure":
        room = layout.reg(h["x"], h["y"])
        if not room:
            return "Search for treasure inside a room."
        if any(layout.reg(m["x"], m["y"]) == room for m in monsters):
            return "A monster is in this room."
        if any(sees((h["x"], h["y"]), (m["x"], m["y"])) for m in monsters):
            return "A monster is in sight."
        if (state.get("searched") or {}).get(room):
            return "This room has already been searched for treasure."
    elif kind in ("secret", "traps", "traps_and_secrets"):
        if any(sees((h["x"], h["y"]), (m["x"], m["y"])) for m in monsters):
            return "A monster is in sight."
    return None


def can_see(state: GameState, quest: Quest, a: tuple[int, int], b: tuple[int, int],
            *, viewer_side: str = "hero") -> bool:
    """Line of sight from square ``a`` to square ``b`` (centre to centre; GDD section 11.1):
    walls, closed doors, blocked squares and opposing figures block it; friendly figures never block LoS."""
    if a == b:
        return True
    if viewer_side == "monster":
        opposing = hero_squares(state) | ally_squares(state)
    else:
        opposing = monster_squares(state)
    return los(state.get("doors") or {}, all_blocked(quest), a[0], a[1], b[0], b[1], opposing,
               layout=layout_for(quest))


def free_squares_around(state: GameState, quest: Quest, x: int, y: int, n: int) -> list[tuple[int, int]]:
    """The ``n`` free squares closest to (x, y), walking out through open edges (summoned and wandering
    monsters). Squares with a figure on them, allies included, are never chosen, but the walk goes on past them:
    a figure fills its square, it does not wall off the floor behind it (Dave, 12 Dec 2026: the Barbarian searched
    in a corner with his three friends around him, and the wandering monster found nowhere to appear)."""
    layout = layout_for(quest)
    walls = blocked_squares(state, quest)
    taken = occupied(state)
    doors = state.get("doors") or {}
    seen, frontier = {(x, y)}, [(x, y)]
    out: list[tuple[int, int]] = []
    while frontier and len(out) < n:
        nxt = []
        for cx, cy in frontier:
            for nx, ny in ((cx + dx, cy + dy) for dx, dy in ORTHOGONAL):
                if (nx, ny) in seen or not layout.is_playable(nx, ny) or step_edge_blocks(doors, cx, cy, nx, ny, layout=layout):
                    continue
                seen.add((nx, ny))
                if cell_key(nx, ny) in walls:
                    continue
                nxt.append((nx, ny))
                if cell_key(nx, ny) not in taken:
                    out.append((nx, ny))
        frontier = nxt
    return out[:n]

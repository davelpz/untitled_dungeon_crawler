"""What the heroes discover. Ported from web/js/board.js ("Reveal", Zargon's job automated from the map).

Three ways things get revealed, all writing into ``game/state``:
* :func:`reveal_room`: a hero enters or looks into a room (or opens its door). The whole room shows:
  its furniture, blocked squares, monsters and every door on its walls (as "closed").
* :func:`reveal_from`: a hero stands somewhere. Their room (if any) is revealed, and every corridor
  square in line of sight is checked for blocked squares, monsters and doors.
* :func:`open_door_reveal`: a door opens. The rooms on both sides are revealed, then the active hero
  looks around again.

Fog of war (Dave, 24 Nov 2026): the board covers every square the heroes have not explored. Explored means a
room in ``rooms``, or a corridor square in ``seenCells`` (every corridor square a hero has had in line of
sight, kept for the rest of the quest). Only squares the heroes saw are listed, so the map stays private.

Inputs are plain dicts: ``state`` (game/state, mutated in place) and ``quest`` (the private zargon/questN
map). Only what the heroes may know is copied into ``state``. Furniture ``note`` letters (which room
holds a quest note) stay in the quest map.

Log lines match the board's: quiet Zargon lines (``z: true``), log capped at 80 entries.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, cast

from ..board import cell_key, door_cells, layout_for
from ..roster import monster_name, new_monster
from .geometry import los
from .schema import Door, GameState, Monster, Quest, QuestMonster

LOG_MAX = 80
PUBLIC_FURNITURE_KEYS = ("id", "t", "x", "y", "w", "h")



def stairs_hidden(state: GameState) -> bool:
    """Is the stairway still unseen? Only in a quest that starts the heroes away from it (Quests 6 and 9: the
    quest file's ``start``), until a hero has seen one of its squares. While hidden, the browser is not told
    where it is (hqgm.server.browser_view) and it is no part of the explored squares; the rules still use it."""
    return bool((state.get("board") or {}).get("stairsHidden"))


def stairs_check(state: GameState) -> None:
    """Uncover the stairway once one of its squares is explored (a revealed room or a corridor square seen).
    Called wherever the fog lifts: :func:`reveal_room` and :func:`_remember`. ``stairsHidden`` becomes False
    rather than going away, so a store merge of the change clears it."""
    board = state.get("board") or {}
    st = board.get("stairs")
    if not board.get("stairsHidden") or not st:
        return
    layout = layout_for(state)
    seen = set(state.get("seenCells") or [])
    rooms = state.get("rooms") or {}
    for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)):
        x, y = st["x"] + dx, st["y"] + dy
        r = layout.reg(x, y)
        if cell_key(x, y) in seen or (r and rooms.get(r)):
            board["stairsHidden"] = False
            return


def explored(state: GameState) -> set[str] | None:
    """Fog of war: the squares the heroes have explored (revealed rooms, corridor squares seen, the stairway
    unless :func:`stairs_hidden`). None for a game saved before the fog (no ``seenCells``): then nothing is
    fogged."""
    if not isinstance(state.get("seenCells"), list):
        return None
    layout = layout_for(state)
    out = set(state.get("seenCells") or [])
    rooms = state.get("rooms") or {}
    for y in range(layout.h):
        for x in range(layout.w):
            r = layout.reg(x, y)
            if r and rooms.get(r):
                out.add(cell_key(x, y))
    st = (state.get("board") or {}).get("stairs")
    if st and not stairs_hidden(state):
        out |= {cell_key(st["x"] + dx, st["y"] + dy) for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1))}
    return out

def log(state: GameState, msg: str, quiet: bool = False) -> None:
    """Append a log line the way board.js does (``z`` marks a Zargon-voice line)."""
    entries = state.setdefault("log", [])
    entries.append({"r": state.get("round") or 1, "m": msg, "z": bool(quiet)})
    if len(entries) > LOG_MAX:
        del entries[:-LOG_MAX]


def speak(state: GameState, text: str, sid: str, now: int) -> None:
    """Zargon says ``text`` out loud: every board with its voice on speaks it in Zargon's voice (hqgm.tts,
    role "zargon"), once per ``id``. Only Claude's own words go here (narrate and zargon_turn's narration),
    never the rules' log lines: those are the call-outs' job. Dave, 7 Dec 2026: Zargon gets a voice."""
    state["speech"] = {"id": sid, "text": text, "ts": now}


def summarize(found: Sequence[Mapping[str, Any]]) -> str:
    """"2 Goblins, Orc": counts by display name, in first-seen order (like the JS)."""
    counts: dict[str, int] = {}
    for m in found:
        n = monster_name(m)
        counts[n] = counts.get(n, 0) + 1
    return ", ".join(f"{k} {n}s" if k > 1 else n for n, k in counts.items())


def all_blocked(quest: Quest) -> set[str]:
    """Every blocked square in the quest, revealed or not. They block sight whether or not the heroes
    know about them yet (that is how a corridor stays dark behind one)."""
    return {cell_key(b["x"], b["y"]) for b in quest.get("blocked", [])}


def rock_set(quest: Quest) -> set[str]:
    return set(quest.get("rock", []))


# Quest monster fields that go onto the board with the monster (issue #6, hqgm/rules/events.py): a statue,
# immunities, the one weapon that harms it, the Dread spells it knows, and whether its name is a title.
QUEST_MONSTER_FIELDS = ("statue", "immune", "harmedOnlyBy", "spells", "titled")


def add_monster(state: GameState, m: QuestMonster) -> None:
    """Put a quest monster on the board, inheriting defaults from data/monsters.json plus any overrides."""
    state.setdefault("seenM", []).append(m["id"])
    rec: dict[str, Any] = dict(new_monster(m["t"], m["id"], m["x"], m["y"], m.get("name"), overrides=m))
    for k, v in m.items():
        if k in QUEST_MONSTER_FIELDS and v is not None:
            rec[k] = v
    state.setdefault("monsters", {})[m["id"]] = cast(Monster, rec)


def _seen(state: GameState, mid: str) -> bool:
    return mid in (state.get("seenM") or [])


def reveal_room(state: GameState, quest: Quest, room: str | None) -> list[QuestMonster]:
    """Reveal a whole room once. Returns the monsters found (also logged)."""
    if not room:
        return []
    rooms = state.setdefault("rooms", {})
    if rooms.get(room):
        return []
    rooms[room] = True
    stairs_check(state)
    furniture = state.setdefault("furniture", {})
    blocked = state.setdefault("blocked", {})
    doors = state.setdefault("doors", {})

    layout = layout_for(quest)

    def in_room(x: int, y: int) -> bool:
        return layout.is_playable(x, y) and layout.reg(x, y) == room

    found: list[QuestMonster] = []
    for f in quest.get("furniture", []):
        if in_room(f["x"], f["y"]) and f["id"] not in furniture:
            pub: dict[str, Any] = {k: v for k, v in f.items() if k in PUBLIC_FURNITURE_KEYS}
            if ((quest.get("notes") or {}).get(f.get("note") or "") or {}).get("kind") == "carry":
                pub["carry"] = True        # a chest the heroes can pick up (Quest 4); not a secret once seen
            furniture[f["id"]] = pub
    for b in quest.get("blocked", []):
        if in_room(b["x"], b["y"]) and b["id"] not in blocked:
            blocked[b["id"]] = dict(b)
    for m in quest.get("monsters", []):
        if in_room(m["x"], m["y"]) and not _seen(state, m["id"]):
            add_monster(state, m)
            found.append(m)
    for d in quest.get("doors", []):
        ax, ay, bx, by = door_cells(d["d"], d["x"], d["y"])
        if (in_room(ax, ay) or in_room(bx, by)) and d["key"] not in doors:
            doors[d["key"]] = "closed"
    if found:
        log(state, f"Revealed in the room: {summarize(found)}.", True)
    return found


def visible_corridor(state: GameState, quest: Quest, x: int, y: int) -> set[str]:
    """Corridor squares (not rock or void) a figure at (x, y) can see, plus its own square."""
    layout = layout_for(quest)
    doors = state.get("doors") or {}
    blocked = all_blocked(quest)
    rock = rock_set(quest)
    visible = {cell_key(x, y)}
    for cy in range(layout.h):
        for cx in range(layout.w):
            if not layout.is_playable(cx, cy) or layout.reg(cx, cy) or cell_key(cx, cy) in rock:
                continue
            if los(doors, blocked, x, y, cx, cy, layout=layout):
                visible.add(cell_key(cx, cy))
    return visible


def _remember(state: GameState, keys: Any) -> None:
    """Add corridor squares to ``seenCells`` (the fog lifts there for good), in the order first seen."""
    seen = state.setdefault("seenCells", [])
    have = set(seen)
    for k in keys:
        if k not in have:
            seen.append(k)
            have.add(k)
    stairs_check(state)


def reveal_from(state: GameState, quest: Quest, x: int, y: int) -> list[QuestMonster]:
    """A hero looks around from (x, y). Returns every monster found (room and corridor)."""
    layout = layout_for(quest)
    found = reveal_room(state, quest, layout.reg(x, y))
    visible = visible_corridor(state, quest, x, y)
    _remember(state, (k for k in visible if not layout.reg(*(int(v) for v in k.split(",")))))
    blocked = state.setdefault("blocked", {})
    doors = state.setdefault("doors", {})
    spotted: list[QuestMonster] = []
    for b in quest.get("blocked", []):
        if cell_key(b["x"], b["y"]) in visible and b["id"] not in blocked:
            blocked[b["id"]] = dict(b)
    for m in quest.get("monsters", []):
        if not layout.reg(m["x"], m["y"]) and cell_key(m["x"], m["y"]) in visible and not _seen(state, m["id"]):
            add_monster(state, m)
            spotted.append(m)
    for d in quest.get("doors", []):
        if d["key"] in doors:
            continue
        ax, ay, bx, by = door_cells(d["d"], d["x"], d["y"])
        if ((not layout.reg(ax, ay) and cell_key(ax, ay) in visible)
                or (not layout.reg(bx, by) and cell_key(bx, by) in visible)):
            doors[d["key"]] = "closed"
    if spotted:
        log(state, f"Spotted down the corridor: {summarize(spotted)}.", True)
    return found + spotted


def reveal_all(state: GameState, quest: Quest, open_doors: bool = False) -> list[QuestMonster]:
    """Put everything on the board (a quest event such as Quest 2's alarm): every room with its furniture,
    blocked squares and monsters, every corridor monster and blocked square, and every door (opened when
    ``open_doors``). Secret doors stay hidden unless already found. Returns the monsters revealed."""
    layout = layout_for(quest)
    found: list[QuestMonster] = []
    for room in sorted(layout.all_rooms()):
        found += reveal_room(state, quest, room)
    blocked = state.setdefault("blocked", {})
    for b in quest.get("blocked", []):
        blocked.setdefault(b["id"], dict(b))
    rock = rock_set(quest)
    _remember(state, (cell_key(x, y) for y in range(layout.h) for x in range(layout.w)
                      if layout.is_playable(x, y) and not layout.reg(x, y) and cell_key(x, y) not in rock))
    corridor = [m for m in quest.get("monsters", []) if not layout.reg(m["x"], m["y"]) and not _seen(state, m["id"])]
    for m in corridor:
        add_monster(state, m)
    found += corridor
    doors = state.setdefault("doors", {})
    for d in quest.get("doors", []):
        if open_doors or d["key"] not in doors:
            doors[d["key"]] = "open" if open_doors else doors.get(d["key"], "closed")
    if found:
        log(state, f"Revealed: {summarize(found)}.", True)
    return found


def quest_door(quest: Quest, key: str) -> Door | None:
    """The door ``key`` of this quest: an ordinary door, or a secret door (once a search finds one it is in
    game/state.doors and opens like any other). Room and corridor reveals still only list ordinary doors:
    a secret door is never shown until it is found."""
    return next((d for d in quest.get("doors", []) + quest.get("secretDoors", []) if d["key"] == key), None)


def find_secret_door(state: GameState, key: str) -> bool:
    """A secret door is found (a search, a quest note, Zargon's ruling): it joins game/state.doors, closed, and
    ``secretFound``, so the board can draw it as the stone door it is. Only found doors are listed, so the list
    tells a browser nothing it does not already see. True if it was not known before."""
    doors = state.setdefault("doors", {})
    new = key not in doors
    if new:
        doors[key] = "closed"
    found = state.setdefault("secretFound", [])
    if key not in found:
        found.append(key)
    return new


def open_door_reveal(state: GameState, quest: Quest, key: str,
                     viewer: tuple[int, int] | None) -> list[QuestMonster]:
    """Open a door, reveal both sides, and let ``viewer`` (the active hero's square) look again."""
    d = quest_door(quest, key)
    if d is None:
        raise KeyError(key)
    state.setdefault("doors", {})[key] = "open"
    layout = layout_for(quest)
    ax, ay, bx, by = door_cells(d["d"], d["x"], d["y"])
    found = reveal_room(state, quest, layout.reg(ax, ay)) if layout.is_playable(ax, ay) else []
    found += reveal_room(state, quest, layout.reg(bx, by)) if layout.is_playable(bx, by) else []
    if viewer:
        found += reveal_from(state, quest, *viewer)
    return found

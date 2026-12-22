"""Quest files (data/quests/questN.json): checking a transcription and drawing it for a visual check (M7).

Transcribing a quest from the Quest Book (docs/DESIGN.md section 4.2 has the format):
1. Read the quest page (parchment text, map, notes).
2. Write data/quests/questN.json: doors, blocked squares, furniture (with footprint), monsters, letters and
   their notes, rock (the shaded squares), stairs, wandering monster, and optional secretDoors, traps and
   escapeTo.
3. ``python scripts/quest_check.py N``: :func:`validate` lists every mistake it can find (a door not on a
   wall, a monster on rock, a letter without a note, ...).
4. ``python scripts/quest_overlay.py N``: :func:`overlay_svg` draws the transcription over the board grid as
   an SVG; open it next to the printed map and compare square by square.
5. ``load_quest`` (MCP) when it is right.

What it does not own: loading quests into the store (hqgm.changes.ensure_quest) and the rules.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import cards
from .board import CLASSIC_LAYOUT, BoardLayout, cell_key, door_cells, layout_from_dict, parse_edge
from .roster import STAT_KEYS, is_monster_type, monster_types
from .rules import zones as zones_mod
from .rules.events import EFFECTS

REQUIRED = ("id", "name", "goal", "stairs", "rock", "doors", "blocked", "furniture", "monsters", "letters",
            "wandering", "notes")
# event: a scripted moment (Sir Ragnar found); rule: a room rule with no treasure (Quest 6's cell, noTreasure)
NOTE_KINDS = {"treasure", "search", "monster", "trap", "secret", "event", "carry", "rule"}
WHEN_KINDS = ("door", "revealed", "enter", "killed")     # hqgm/rules/events.py
STATUE = ("asleep", "awake")
FURNITURE = {"tomb", "chest", "table", "sorcerers_table", "fireplace", "throne", "rack", "bookcase",
             "alchemists_bench", "weapons_rack", "cupboard"}


MULTI_ZONE_REQUIRED = ("id", "name", "goal", "zones", "wandering")
TRANSITION_KINDS = {"stairs", "portal", "gate"}


def _validate_multi_zone(q: dict[str, Any]) -> list[str]:
    """Validate a multi-zone quest (Phase 2 of issue #24): each zone's layout/entities, cross-zone
    transitions, and quest-level wandering/rewards/win conditions."""
    missing = [f"missing field {k!r}" for k in MULTI_ZONE_REQUIRED if k not in q]
    if missing:
        return missing
    raw_zones = q.get("zones")
    if not isinstance(raw_zones, dict) or not raw_zones:
        return ["zones must be a non-empty object mapping zone id to zone definition"]
    out: list[str] = []
    start_zone = q.get("startZone")
    if start_zone is not None and start_zone not in raw_zones:
        out.append(f"startZone {start_zone!r} is not in zones")
    zone_layouts: dict[str, BoardLayout] = {}
    all_monsters: list[dict[str, Any]] = []
    all_notes: dict[str, Any] = {}
    for zid, z in raw_zones.items():
        if not isinstance(z, dict):
            out.append(f"zone {zid!r} must be an object")
            continue
        proj = dict(zones_mod.active_zone_quest(q, zid))  # type: ignore[arg-type]
        c = _Check(proj)
        zone_layouts[zid] = c.layout
        for check in (_check_rock_and_stairs, _check_doors, _check_blocked, _check_furniture,
                      _check_monsters, _check_letters_and_notes, _check_traps, _check_escape):
            check(c)
        c.out.extend(_check_teleport(c.q, c.square))
        c.out.extend(_check_events(c.q, c.square, c.layout))
        out.extend(f"zone {zid}: {err}" for err in c.out)
        all_monsters.extend(z.get("monsters", []))
        all_notes.update(z.get("notes") or {})

    # Validate transitions now that every zone's layout is known.
    for zid, z in raw_zones.items():
        if not isinstance(z, dict) or zid not in zone_layouts:
            continue
        src_lay = zone_layouts[zid]
        seen_tids: set[str] = set()
        for t in z.get("transitions") or []:
            tid = t.get("id")
            if not isinstance(tid, str) or not tid:
                out.append(f"zone {zid}: transition missing string id")
            elif tid in seen_tids:
                out.append(f"zone {zid}: transition id {tid!r} is used twice")
            else:
                seen_tids.add(tid)
            tx, ty = t.get("x"), t.get("y")
            if not (isinstance(tx, int) and isinstance(ty, int) and src_lay.is_playable(tx, ty)):
                out.append(f"zone {zid}: transition {tid!r} square {tx},{ty} is not playable")
            if "kind" in t and t["kind"] not in TRANSITION_KINDS:
                out.append(f"zone {zid}: transition {tid!r} kind must be one of {', '.join(sorted(TRANSITION_KINDS))}")
            to_zone = t.get("toZone")
            if to_zone not in zone_layouts:
                out.append(f"zone {zid}: transition {tid!r} target zone {to_zone!r} does not exist")
                continue
            dst_lay = zone_layouts[to_zone]
            for p in t.get("to") or []:
                if not (isinstance(p, list) and len(p) == 2 and isinstance(p[0], int) and isinstance(p[1], int)
                        and dst_lay.is_playable(p[0], p[1])):
                    out.append(f"zone {zid}: transition {tid!r} landing square {p!r} is not playable in {to_zone!r}")

    combined = {**q, "monsters": all_monsters, "notes": all_notes}
    if combined.get("wandering") is None:
        if not combined.get("wanderingText"):
            out.append("wandering is null: give wanderingText")
    elif not is_monster_type(combined["wandering"]):
        out.append(f"wandering monster {combined['wandering']!r} is not a known type")
    out.extend(_check_rewards(combined))
    out.extend(_check_win(combined))
    return out


def validate(q: dict[str, Any]) -> list[str]:
    """Every problem found in a quest file, as readable sentences. An empty list means it looks right.

    One checker per part of the file (issue #128: this was one function with 60 branches), run in order on a
    shared :class:`_Check`, which keeps the problems found and what squares are taken so far."""
    if "zones" in q:
        return _validate_multi_zone(q)
    missing = [f"missing field {k!r}" for k in REQUIRED if k not in q]
    if missing:
        return missing
    c = _Check(q)
    for check in _CHECKS:
        check(c)
    return c.out


def _parse_layout_rooms(raw_rooms: Any, w: int, h: int, out: list[str]) -> dict[str, list[tuple[int, int, int, int]]]:
    rooms_clean: dict[str, list[tuple[int, int, int, int]]] = {}
    if not isinstance(raw_rooms, dict):
        out.append("layout.rooms must be an object mapping room id to list of [x1, y1, x2, y2]")
        return rooms_clean
    for rid, rects in raw_rooms.items():
        if not isinstance(rects, list) or not rects:
            out.append(f"layout.rooms[{rid!r}] must be a non-empty list of [x1, y1, x2, y2]")
            continue
        parsed: list[tuple[int, int, int, int]] = []
        for r in rects:
            if not (isinstance(r, list) and len(r) == 4 and all(isinstance(v, int) and not isinstance(v, bool) for v in r)):
                out.append(f"layout.rooms[{rid!r}]: rect {r!r} must be [x1, y1, x2, y2]")
                continue
            x1, y1, x2, y2 = r
            if not (0 <= x1 <= x2 < w and 0 <= y1 <= y2 < h):
                out.append(f"layout.rooms[{rid!r}]: rect {r!r} is out of bounds for {w}x{h}")
                continue
            parsed.append((x1, y1, x2, y2))
        if parsed:
            rooms_clean[str(rid)] = parsed
    return rooms_clean


def _parse_layout_edges(vals: Any, field: str, w: int, h: int, out: list[str]) -> set[str]:
    if not isinstance(vals, list):
        out.append(f"layout.{field} must be a list of edge keys")
        return set()
    seen: set[str] = set()
    for ek in vals:
        if not isinstance(ek, str):
            out.append(f"layout.{field}: {ek!r} must be an edge key 'V:x:y' or 'H:x:y'")
            continue
        try:
            d, ex, ey = parse_edge(ek)
        except Exception:
            out.append(f"layout.{field}: invalid edge key {ek!r}")
            continue
        if d not in ("V", "H"):
            out.append(f"layout.{field}: {ek!r} must start with V or H")
            continue
        if not ((0 <= ex <= w and 0 <= ey < h) if d == "V" else (0 <= ex < w and 0 <= ey <= h)):
            out.append(f"layout.{field}: {ek!r} is out of bounds for {w}x{h}")
            continue
        seen.add(ek)
    return seen


def _parse_layout_void(void_raw: Any, w: int, h: int, out: list[str]) -> set[str]:
    if not isinstance(void_raw, list):
        out.append("layout.void must be a list of 'x,y' strings")
        return set()
    clean: set[str] = set()
    for ck in void_raw:
        if not isinstance(ck, str):
            out.append(f"layout.void: {ck!r} must be an 'x,y' string")
            continue
        try:
            vx, vy = map(int, ck.split(","))
        except Exception:
            out.append(f"layout.void: invalid cell key {ck!r}")
            continue
        if not (0 <= vx < w and 0 <= vy < h):
            out.append(f"layout.void: {ck!r} is out of bounds for {w}x{h}")
            continue
        clean.add(cell_key(vx, vy))
    return clean


def _validate_layout_dict(raw: Any) -> tuple[BoardLayout, list[str]]:
    """Validate an optional quest ``layout`` dict and return ``(layout, problems)``."""
    if raw is None:
        return CLASSIC_LAYOUT, []
    if not isinstance(raw, dict):
        return CLASSIC_LAYOUT, ["layout must be an object"]
    out: list[str] = []
    w, h = raw.get("width"), raw.get("height")
    if not (isinstance(w, int) and not isinstance(w, bool) and w >= 2):
        out.append("layout.width must be an integer >= 2")
    if not (isinstance(h, int) and not isinstance(h, bool) and h >= 2):
        out.append("layout.height must be an integer >= 2")
    if out:
        return CLASSIC_LAYOUT, out
    assert isinstance(w, int) and isinstance(h, int)
    theme = raw.get("theme", "dungeon")
    if not isinstance(theme, str) or not theme.strip():
        out.append("layout.theme must be a non-empty string")
        theme = "dungeon"
    rooms_clean = _parse_layout_rooms(raw.get("rooms", {}), w, h, out)
    walls = _parse_layout_edges(raw.get("walls") or [], "walls", w, h, out)
    open_edges = _parse_layout_edges(raw.get("openEdges") or [], "openEdges", w, h, out)
    both = sorted(walls & open_edges)
    if both:
        out.append(f"layout: edge(s) cannot be in both walls and openEdges: {', '.join(both)}")
    void_clean = _parse_layout_void(raw.get("void") or [], w, h, out)
    return BoardLayout(w, h, rooms_clean, walls=walls, open_edges=open_edges, void=void_clean, theme=theme), out


class _Check:
    """What :func:`validate`'s checkers share: the quest, its layout, the problems found, the rock, the ids
    used so far and which square each piece already takes (two pieces on one square is a mistake)."""

    def __init__(self, q: dict[str, Any]):
        self.q = q
        self.layout, self.out = _validate_layout_dict(q.get("layout"))
        self.rock = set(q["rock"])
        self.ids: set[str] = set()
        self.occupied: dict[str, str] = {}

    def square(self, where: str, x: Any, y: Any, may_be_rock: bool = False) -> bool:
        """Note a square off the board, on void, or (unless ``may_be_rock``) on rock. False when off-board."""
        if not (isinstance(x, int) and isinstance(y, int) and self.layout.in_bounds(x, y)):
            self.out.append(f"{where}: {x},{y} is off the board")
            return False
        if self.layout.is_void(x, y):
            self.out.append(f"{where}: {x},{y} is void")
            return False
        if not may_be_rock and cell_key(x, y) in self.rock:
            self.out.append(f"{where}: {x},{y} is solid rock")
        return True

    def unique(self, where: str, i: str) -> None:
        if i in self.ids:
            self.out.append(f"{where}: id {i!r} is used twice")
        self.ids.add(i)

    def occupy(self, where: str, x: int, y: int) -> None:
        k = cell_key(x, y)
        if k in self.occupied:
            self.out.append(f"{where} at {k} overlaps {self.occupied[k]}")
        self.occupied[k] = where


def _check_rock_and_stairs(c: _Check) -> None:
    for k in c.rock:
        x, y = map(int, k.split(","))
        if not c.layout.in_bounds(x, y):
            c.out.append(f"rock square {k} is off the board")
    st = c.q.get("stairs")
    if st:
        for dx in (0, 1):
            for dy in (0, 1):
                c.square("stairs", st["x"] + dx, st["y"] + dy)


def _door_problem(d: dict[str, Any], rock: set[str], layout: BoardLayout) -> str | None:
    """What is wrong with one door or secret door, or None: its key must match d/x/y, and it must sit on a wall
    inside the board with something other than rock/void on at least one side."""
    if d.get("key") != f"{d.get('d')}:{d.get('x')}:{d.get('y')}":
        return f"key does not match d/x/y ({d.get('d')}:{d.get('x')}:{d.get('y')})"
    dd, x, y = parse_edge(d["key"])
    if dd not in ("V", "H"):
        return "d must be V or H"
    ax, ay, bx, by = door_cells(dd, x, y)
    if not (layout.is_playable(ax, ay) and layout.is_playable(bx, by)):
        return "on the edge of the board"
    if not layout.is_wall_edge(dd, x, y):
        return "not on a wall (both sides are the same room or corridor)"
    if cell_key(ax, ay) in rock and cell_key(bx, by) in rock:
        return "rock on both sides"
    return None


def _check_doors(c: _Check) -> None:
    for group in ("doors", "secretDoors"):
        for d in c.q.get(group, []):
            problem = _door_problem(d, c.rock, c.layout)
            if problem:
                c.out.append(f"{group[:-1]} {d.get('key')}: {problem}")


def _check_blocked(c: _Check) -> None:
    for b in c.q["blocked"]:
        c.unique("blocked", b["id"])
        if c.square(f"blocked {b['id']}", b["x"], b["y"]):
            c.occupy(f"blocked {b['id']}", b["x"], b["y"])


def _check_furniture(c: _Check) -> None:
    for f in c.q["furniture"]:
        c.unique("furniture", f["id"])
        where = f"furniture {f['id']} ({f.get('t')})"
        if f.get("t") not in FURNITURE:
            c.out.append(f"{where}: unknown type (known: {', '.join(sorted(FURNITURE))})")
        rooms = set()
        for y in range(f["y"], f["y"] + f.get("h", 1)):
            for x in range(f["x"], f["x"] + f.get("w", 1)):
                if c.square(where, x, y):
                    c.occupy(where, x, y)
                    rooms.add(c.layout.reg(x, y))
        if len(rooms) > 1 or None in rooms:
            c.out.append(f"{where}: must sit inside one room (covers {sorted(r or 'corridor' for r in rooms)})")
        if f.get("note") and f["note"] not in c.q["letters"]:
            c.out.append(f"{where}: note {f['note']!r} has no letter on the map")


def _check_monsters(c: _Check) -> None:
    for m in c.q["monsters"]:
        c.unique("monster", m["id"])
        where = f"monster {m['id']} ({m.get('t')})"
        if not is_monster_type(m.get("t")):
            c.out.append(f"{where}: unknown type (known: {', '.join(monster_types())})")
        c.out += [f"{where}: {k} must be a number" for k in (*STAT_KEYS, "maxHp")
                  if k in m and not isinstance(m.get(k), int)]
        if c.square(where, m["x"], m["y"]):
            c.occupy(where, m["x"], m["y"])


def _check_letters_and_notes(c: _Check) -> None:
    q = c.q
    for letter, pos in q["letters"].items():
        c.square(f"letter {letter}", pos[0], pos[1])
        if letter not in q["notes"]:
            c.out.append(f"letter {letter} has no note")
    monster_ids = {m["id"] for m in q["monsters"]}
    for letter, n in q["notes"].items():
        if letter not in q["letters"]:
            c.out.append(f"note {letter} has no letter on the map")
        if n.get("kind") not in NOTE_KINDS:
            c.out.append(f"note {letter}: kind must be one of {', '.join(sorted(NOTE_KINDS))}")
        if not n.get("text"):
            c.out.append(f"note {letter}: no text")
        if n.get("kind") == "monster" and n.get("monster") not in monster_ids:
            c.out.append(f"note {letter}: monster {n.get('monster')!r} is not in the monster list")


def _trap_problems(t: dict[str, Any], furniture: list[dict[str, Any]]) -> list[str]:
    """What is wrong with one trap. A square trap is a pit, spear or falling block; a trap with a note is a
    chest/furniture trap, which sits on that note's furniture (hqgm/rules/traps.py)."""
    out = []
    if t.get("note"):
        on = [f for f in furniture if f.get("note") == t["note"]
              and f["x"] <= t["x"] < f["x"] + f["w"] and f["y"] <= t["y"] < f["y"] + f["h"]]
        if not on:
            out.append(f"trap {t}: a chest trap must sit on the furniture carrying note {t['note']}")
    elif t.get("kind") not in ("pit", "spear", "block"):
        out.append(f"trap {t}: kind must be pit, spear or block (or give a note for a chest trap)")
    # Issue #40: "auto" is Quest 12's block that drops by itself once every hero has passed it.
    if "auto" in t and (t.get("kind") != "block" or t["auto"] is not True):
        out.append(f"trap {t}: auto (drops by itself once every hero has passed) is true, on a block only")
    return out


def _check_traps(c: _Check) -> None:
    for t in c.q.get("traps", []):
        c.square(f"trap {t}", t.get("x"), t.get("y"))
        c.out += _trap_problems(t, c.q.get("furniture", []))
    if c.q.get("fallingBlocks") not in (None, "hurt"):
        c.out.append('fallingBlocks: only "hurt" (Quest 13: block squares cost Body and never block)')


def _check_escape(c: _Check) -> None:
    if c.q.get("escapeTo") is not None:
        e = c.q["escapeTo"]
        c.square("escapeTo", e[0], e[1])


def _check_wandering(c: _Check) -> None:
    q = c.q
    if q["wandering"] is None:
        if not q.get("wanderingText"):
            c.out.append("wandering is null: give wanderingText, what happens instead (Quest 10's ghost)")
    elif not is_monster_type(q["wandering"]):
        c.out.append(f"wandering monster {q['wandering']!r} is not a known type")


# validate's checkers, in the order their problems are listed (the order the old single function used). The
# later ones are functions of their own (below) that return their problems.
_CHECKS: tuple[Callable[[_Check], None], ...] = (
    _check_rock_and_stairs, _check_doors, _check_blocked, _check_furniture, _check_monsters,
    _check_letters_and_notes, _check_traps, _check_escape,
    lambda c: c.out.extend(_check_teleport(c.q, c.square)),
    _check_wandering,
    lambda c: c.out.extend(_check_events(c.q, c.square, c.layout)),
    lambda c: c.out.extend(_check_rewards(c.q)),
    lambda c: c.out.extend(_check_win(c.q)),
)


def _check_teleport(q: dict[str, Any], square: Any) -> list[str]:
    """Quest 10's ``teleport`` (hqgm.rules.teleport): a square for every dice total from 2 to 12, each inside a room,
    and every door with one of the numbered squares beside it (going through it must land somewhere else)."""
    tp = q.get("teleport")
    if tp is None:
        return []
    if not isinstance(tp, dict) or set(tp) != {str(n) for n in range(2, 13)}:
        return ["teleport: give a square [x, y] for every dice total \"2\" to \"12\""]
    out: list[str] = []
    numbered = set()
    for n, p in tp.items():
        if not (isinstance(p, list) and len(p) == 2):
            out.append(f"teleport {n}: give [x, y]")
            continue
        square(f"teleport square {n}", p[0], p[1])
        numbered.add((p[0], p[1]))
    for d in q.get("doors", []):
        ax, ay, bx, by = door_cells(d["d"], d["x"], d["y"])
        if not ({(ax, ay), (bx, by)} & numbered):
            out.append(f"door {d['key']}: no teleport square beside it")
    return out


WIN_KEYS = {"killed", "carried", "carrying", "allyHome", "home", "escaped"}


def _check_win(q: dict[str, Any]) -> list[str]:
    """``win`` (one condition or a list) and ``escape``, read by hqgm.rules.ending."""
    out: list[str] = []
    if "escape" in q and not isinstance(q["escape"], bool):
        out.append("escape must be true or false")
    win = q.get("win")
    if win is None:
        return out
    ids = {m["id"] for m in q.get("monsters", [])}
    allies = {(e.get("ally") or {}).get("id") for n in (q.get("notes") or {}).values() for e in (n.get("do") or [])}
    allies |= {(n.get("ally") or {}).get("id") for n in (q.get("notes") or {}).values()}
    for c in win if isinstance(win, list) else [win]:
        if not isinstance(c, dict):
            out.append(f"win {c!r}: each condition is an object")
            continue
        if set(c) - WIN_KEYS:
            out.append(f"win {c!r}: unknown field(s) {', '.join(sorted(set(c) - WIN_KEYS))}")
        k = c.get("killed")
        if k is not None and k != "all":
            if not isinstance(k, list) or not k:
                out.append(f'win {c!r}: killed must be a list of monster ids or "all"')
            else:
                out += [f"win: killed names {m!r}, not a monster of this quest" for m in k if m not in ids]
        if c.get("carrying") is not None and not (isinstance(c["carrying"], dict) and c["carrying"].get("item")):
            out.append(f'win {c!r}: carrying must be {{"item": name, "count": n}}')
        if c.get("allyHome") is not None and c["allyHome"] not in allies:
            out.append(f"win: allyHome names {c['allyHome']!r}, not an ally a note of this quest adds")
        if "home" in c and not isinstance(c["home"], bool):
            out.append(f"win {c!r}: home must be true or false")
    return out


def _check_rewards(q: dict[str, Any]) -> list[str]:
    """``reward`` (one or a list) and ``bounty``, paid by hqgm.rules.campaign.quest_rewards."""
    out: list[str] = []
    raw = q.get("reward") or []
    ids = {m["id"] for m in q.get("monsters", [])}
    for r in raw if isinstance(raw, list) else [raw]:
        if not isinstance(r, dict) or not (r.get("gold") or r.get("title")):
            out.append(f"reward {r!r}: give gold (coins) or a title")
            continue
        if r.get("gold") is not None and (not isinstance(r["gold"], int) or r["gold"] < 0):
            out.append(f"reward {r!r}: gold must be a whole number of coins")
        unknown = set(r) - {"gold", "split", "title", "when", "condition"}
        if unknown:
            out.append(f"reward {r!r}: unknown field(s) {', '.join(sorted(unknown))}")
        when = r.get("when", "won")
        if when != "won":
            killed = when.get("killed") if isinstance(when, dict) else None
            if not killed or set(when) != {"killed"}:
                out.append(f'reward {r!r}: when must be "won" or {{"killed": [monster ids]}}')
            else:
                out += [f"reward: when killed names {k!r}, not a monster of this quest" for k in killed if k not in ids]
    bounty = q.get("bounty") or {}
    if not isinstance(bounty, dict):
        out.append("bounty must map monster types to coins")
        bounty = {}
    for t, n in bounty.items():
        if not is_monster_type(t):
            out.append(f"bounty: {t!r} is not a known monster type")
        if not isinstance(n, int) or n <= 0:
            out.append(f"bounty: {t} must pay a whole number of coins")
    return out


def _check_events(q: dict[str, Any], square: Any, layout: BoardLayout = CLASSIC_LAYOUT) -> list[str]:
    """The issue #6 vocabulary (hqgm/rules/events.py): start squares, false doors, monster fields, note
    triggers and effects, treasure that waits. Every id, letter, door and card named must exist."""
    out = _check_setup(q, square)
    quest_items = q.get("questItems") or {}
    if not isinstance(quest_items, dict):
        out.append("questItems must be an object: item name -> {\"do\": [effects]}")
        quest_items = {}
    fx = _Effects(q, square, quest_items, out)
    for letter, n in q["notes"].items():
        _check_note(q, fx, letter, n, layout)
    for name, spec in quest_items.items():
        if cards.find(name):
            out.append(f"quest item {name!r}: a card has that name; give quest items a name of their own")
        if not isinstance(spec, dict) or ("do" in spec and not isinstance(spec["do"], list)):
            out.append(f"quest item {name!r}: give an object, with a do list if using it does something")
        elif "do" in spec:
            fx.check(f"quest item {name!r}", spec["do"])
        # Without "do" it is only carried (Quest 12's Star of the West) and handed in at the quest's end.
    out += _check_equipment(q)
    for letter, n in q["notes"].items():          # after every placeMonster is known
        if n.get("when") and "killed" in n["when"]:
            for mid in n["when"]["killed"]:
                if not fx.is_monster(mid):
                    out.append(f"note {letter}: when killed {mid!r}, which is not in the monster list")
    return out


def _check_setup(q: dict[str, Any], square: Any) -> list[str]:
    """Start squares, false doors, secret doors only a note reveals, and the monsters' own fields."""
    out: list[str] = []
    starts = q.get("start")
    if starts is not None:
        if not isinstance(starts, list) or len(starts) < 4:
            out.append("start: give at least 4 squares [[x, y], ...], one per hero in party order")
        else:
            for i, p in enumerate(starts):
                square(f"start square {i + 1}", p[0], p[1])
    for d in q.get("doors", []):
        if "false" in d and not isinstance(d["false"], bool):
            out.append(f"door {d['key']}: false must be true or false")
    for d in q.get("secretDoors", []):
        if "search" in d and not isinstance(d["search"], bool):
            out.append(f"secret door {d['key']}: search must be true or false")
        if d.get("search") is False and not any(
                e.get("do") == "revealSecretDoor" and e.get("door") == d["key"]
                for n in q["notes"].values() for e in (n.get("do") or []) + ((n.get("trap") or {}).get("do") or [])):
            out.append(f"secret door {d['key']}: search is false but no note reveals it (revealSecretDoor)")
    for m in q["monsters"]:
        out += _check_monster_fields(f"monster {m['id']}", m)
    return out


def _check_note(q: dict[str, Any], fx: _Effects, letter: str, n: dict[str, Any],
                layout: BoardLayout = CLASSIC_LAYOUT) -> None:
    """One quest note: its trigger (``when``), its effects and its trap's, what it waits for, its flags."""
    out = fx.out
    where = f"note {letter}"
    when = n.get("when")
    if when is not None:
        keys = [k for k in WHEN_KINDS if k in (when or {})]
        if len(keys) != 1:
            out.append(f"{where}: when needs exactly one of {', '.join(WHEN_KINDS)}")
        elif keys[0] == "door" and when["door"] not in {d["key"] for d in q.get("doors", [])} | fx.secret:
            out.append(f"{where}: when door {when['door']!r} is not a door of this quest")
        elif keys[0] in ("revealed", "enter") and when[keys[0]] not in q["letters"]:
            out.append(f"{where}: when {keys[0]} {when[keys[0]]!r} is not a letter on the map")
        elif keys[0] in ("revealed", "enter") and not layout.reg(*q["letters"][when[keys[0]]]):
            out.append(f"{where}: letter {when[keys[0]]} is in a corridor; {keys[0]} needs a room")
    if n.get("do") is not None:
        fx.check(where, n["do"])
    trap = n.get("trap") or {}
    if trap.get("do") is not None:
        fx.check(f"{where} trap", trap["do"])
    for item in n.get("items") or []:
        # Found by a treasure search: a card (the board draws its picture) or one of the quest's own items.
        # Quest 12's staff once went out as "Wizardâ€™s Staff", its apostrophe mangled, and nobody noticed.
        if not cards.find(item) and item not in fx.quest_items:
            out.append(f"{where}: item {item!r} is not a card or a quest item (questItems)")
    for mid in (n.get("requires") or {}).get("killed", []):
        if not fx.is_monster(mid):
            out.append(f"{where}: requires killed {mid!r}, which is not in the monster list")
    if "noTreasure" in n and not isinstance(n["noTreasure"], bool):
        out.append(f"{where}: noTreasure must be true or false")
    finds_kit = any(isinstance(e, dict) and e.get("do") == "findEquipment" for e in n.get("do") or [])
    if finds_kit and letter in q["letters"] and not layout.reg(*q["letters"][letter]):
        out.append(f"{where}: findEquipment needs the letter in a room (the heroes collect it there)")


class _Effects:
    """Checks quest effect lists (``do``: hqgm/rules/events.py's EFFECTS) and remembers the monsters a
    placeMonster effect adds (the Witch Lord), so later notes may name them. Problems go into ``out``."""

    def __init__(self, q: dict[str, Any], square: Any, quest_items: dict[str, Any], out: list[str]):
        self.q, self.square, self.quest_items, self.out = q, square, quest_items, out
        self.monsters = {m["id"]: m for m in q["monsters"]}
        self.secret = {d["key"] for d in q.get("secretDoors", [])}
        self.placed: set[str] = set()

    def is_monster(self, mid: Any) -> bool:
        """On the quest's monster list, or added by a placeMonster effect checked so far."""
        return mid in self.monsters or mid in self.placed

    def check(self, where: str, ops: Any) -> None:
        out = self.out
        if not isinstance(ops, list):
            out.append(f"{where}: do must be a list of effects")
            return
        for i, e in enumerate(ops):
            w = f"{where} effect {i + 1}"
            kind = e.get("do") if isinstance(e, dict) else None
            if kind not in EFFECTS:
                out.append(f"{w}: unknown effect {kind!r} (known: {', '.join(EFFECTS)})")
            elif kind == "scroll" and not e.get("text"):
                out.append(f"{w}: a scroll needs text")
            elif kind == "addAlly":
                a = e.get("ally") or {}
                if not all(k in a for k in ("id", "name", "x", "y")):
                    out.append(f"{w}: ally needs id, name, x and y")
                else:
                    self.square(w, a["x"], a["y"])
            elif kind == "placeMonster":
                self._place_monster(w, e.get("monster") or {})
            elif kind in ("wake", "attack"):
                if e.get("monster") not in self.monsters:
                    out.append(f"{w}: monster {e.get('monster')!r} is not in the monster list")
                elif kind == "wake" and self.monsters[e["monster"]].get("statue") != "asleep":
                    out.append(f"{w}: {e['monster']} is not a sleeping statue (statue: \"asleep\")")
            elif kind == "stone" and not (isinstance(e.get("turns", 5), int) and e.get("turns", 5) > 0):
                out.append(f"{w}: stone turns must be a whole number above 0")
            elif kind == "moveFurniture":
                self._move_furniture(w, e)
            elif kind == "revealSecretDoor" and e.get("door") not in self.secret:
                out.append(f"{w}: {e.get('door')!r} is not one of the quest's secretDoors")
            elif kind == "give":
                self._give(w, e)
            elif kind == "mine" and not (isinstance(e.get("gold"), int) and e["gold"] > 0):
                out.append(f"{w}: mine needs gold, a whole number above 0")

    def _place_monster(self, w: str, m: dict[str, Any]) -> None:
        if not all(k in m for k in ("id", "t", "x", "y")):
            self.out.append(f"{w}: monster needs id, t, x and y")
            return
        if self.is_monster(m["id"]):
            self.out.append(f"{w}: monster id {m['id']!r} is already used")
        self.placed.add(m["id"])
        if not is_monster_type(m["t"]):
            self.out.append(f"{w}: unknown monster type {m['t']!r}")
        self.square(w, m["x"], m["y"])
        self.out.extend(_check_monster_fields(w, m))

    def _move_furniture(self, w: str, e: dict[str, Any]) -> None:
        if e.get("furniture") not in {f["id"] for f in self.q.get("furniture", [])}:
            self.out.append(f"{w}: furniture {e.get('furniture')!r} is not in the furniture list")
        to = e.get("to")
        if not (isinstance(to, list) and to and all(isinstance(p, list) and len(p) == 2 for p in to)):
            self.out.append(f"{w}: to must be a list of [x, y] squares")
        else:
            for p in to:
                self.square(w, p[0], p[1])

    def _give(self, w: str, e: dict[str, Any]) -> None:
        item = str(e.get("item"))
        if not (cards.find(item, "armory") or cards.find(item, "artifacts") or cards.find(item, "treasure")
                or item in self.quest_items):
            self.out.append(f"{w}: no card or quest item (questItems) named {e.get('item')!r}")
        to = e.get("to", "searcher")
        if to == "killer" and not self.is_monster(e.get("monster")):
            self.out.append(f"{w}: to \"killer\" needs the monster")
        elif to not in ("killer", "searcher") and not isinstance(to, str):
            self.out.append(f"{w}: to must be \"killer\", \"searcher\" or a hero id")


def _check_equipment(q: dict[str, Any]) -> list[str]:
    """``equipmentTaken`` (Quest 6, hqgm.rules.equipment): True (or legacy bare dice dict), plus a note that finds the kit."""
    bare = q.get("equipmentTaken")
    if not bare:
        return []
    out = []
    if not isinstance(bare, bool) and (
        not isinstance(bare, dict) or set(bare) - {"attack", "defend"}
        or not all(isinstance(v, int) and v >= 1 for v in bare.values())
    ):
        out.append('equipmentTaken must be true or {"attack": n, "defend": n}')
    if not any(isinstance(e, dict) and e.get("do") == "findEquipment"
               for n in q["notes"].values() for e in n.get("do") or []):
        out.append('equipmentTaken: no note finds the equipment again (give one {"do": "findEquipment"})')
    return out


def _check_monster_fields(where: str, m: dict[str, Any]) -> list[str]:
    out = []
    if "statue" in m and m["statue"] not in STATUE:
        out.append(f"{where}: statue must be \"asleep\" or \"awake\"")
    if "immune" in m and not (isinstance(m["immune"], list) and all(isinstance(t, str) for t in m["immune"])):
        out.append(f"{where}: immune must be a list such as [\"Fire\"] or [\"spells\"]")
    if m.get("harmedOnlyBy") and not cards.find(m["harmedOnlyBy"]):
        out.append(f"{where}: harmedOnlyBy {m['harmedOnlyBy']!r} is not a card")
    if "titled" in m and not (m["titled"] is True and m.get("name")):
        out.append(f"{where}: titled must be true, on a monster with a name (leave it out otherwise)")
    for spell, n in (m.get("spells") or {}).items():
        if not cards.find(spell, "dreadSpells"):
            out.append(f"{where}: {spell!r} is not a Dread spell")
        if not (isinstance(n, int) and n >= 1):
            out.append(f"{where}: {spell} count must be a whole number, 1 or more")
    return out


def _overlay_board_geometry(layout: BoardLayout, rock: set[str], cs: int) -> list[str]:
    w, h = layout.w, layout.h
    parts: list[str] = []
    for y in range(h):
        for x in range(w):
            if layout.is_void(x, y):
                parts.append(f'<rect x="{x * cs}" y="{y * cs}" width="{cs}" height="{cs}" fill="#1a1a1a"/>')
                continue
            fill = "#555" if cell_key(x, y) in rock else ("#efe6cf" if layout.reg(x, y) else "#cfcac0")
            parts.append(f'<rect x="{x * cs}" y="{y * cs}" width="{cs}" height="{cs}" fill="{fill}" stroke="#999" stroke-width=".5"/>')
    for room, rects in layout.rooms.items():
        if rects:
            x1, y1, _x2, _y2 = rects[0]
            parts.append(f'<text x="{x1 * cs + 3}" y="{y1 * cs + 11}" fill="#a99" font-size="10">{room}</text>')
    for y in range(h):
        for x in range(w + 1):
            if layout.is_wall_edge("V", x, y):
                parts.append(f'<line x1="{x * cs}" y1="{y * cs}" x2="{x * cs}" y2="{(y + 1) * cs}" stroke="#7e1d2a" stroke-width="3"/>')
    for y in range(h + 1):
        for x in range(w):
            if layout.is_wall_edge("H", x, y):
                parts.append(f'<line x1="{x * cs}" y1="{y * cs}" x2="{(x + 1) * cs}" y2="{y * cs}" stroke="#7e1d2a" stroke-width="3"/>')
    return parts


def overlay_svg(q: dict[str, Any], cs: int = 32) -> str:
    """The quest drawn on its board layout, for comparing with the printed or custom quest map."""
    layout = layout_from_dict(q.get("layout"))
    w, h = layout.w, layout.h
    rock = set(q.get("rock", []))
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w * cs}" height="{h * cs + 30}" '
             f'font-family="Arial, sans-serif" font-size="{cs // 3}">',
             '<rect width="100%" height="100%" fill="#fff"/>',
             f'<text x="6" y="{h * cs + 20}" font-size="14">Quest {q.get("id")}: {q.get("name", "")} '
             f'(rock shaded, doors brown, blocked X, monsters red, letters blue)</text>']
    parts.extend(_overlay_board_geometry(layout, rock, cs))
    st = q.get("stairs")
    if st:
        parts.append(f'<rect x="{st["x"] * cs + 2}" y="{st["y"] * cs + 2}" width="{2 * cs - 4}" height="{2 * cs - 4}" fill="none" stroke="#333" stroke-width="2" stroke-dasharray="4 2"/>')
        parts.append(f'<text x="{st["x"] * cs + 6}" y="{st["y"] * cs + cs}">stairs</text>')
    for f in q.get("furniture", []):
        parts.append(f'<rect x="{f["x"] * cs + 3}" y="{f["y"] * cs + 3}" width="{f.get("w", 1) * cs - 6}" height="{f.get("h", 1) * cs - 6}" fill="#8b5a2b" opacity=".8"/>')
        parts.append(f'<text x="{f["x"] * cs + 5}" y="{f["y"] * cs + cs // 2 + 4}" fill="#fff">{f.get("t", "")[:8]}</text>')
    for b in q.get("blocked", []):
        x, y = b["x"] * cs, b["y"] * cs
        parts.append(f'<path d="M{x + 4} {y + 4}L{x + cs - 4} {y + cs - 4}M{x + cs - 4} {y + 4}L{x + 4} {y + cs - 4}" stroke="#222" stroke-width="3"/>')
    for group, color in (("doors", "#8b5a2b"), ("secretDoors", "#2b6a8b")):
        for d in q.get(group, []):
            if d.get("d") == "V":
                parts.append(f'<rect x="{d["x"] * cs - 5}" y="{d["y"] * cs + 6}" width="10" height="{cs - 12}" fill="{color}"/>')
            else:
                parts.append(f'<rect x="{d["x"] * cs + 6}" y="{d["y"] * cs - 5}" width="{cs - 12}" height="10" fill="{color}"/>')
    for m in q.get("monsters", []):
        cx, cy = m["x"] * cs + cs / 2, m["y"] * cs + cs / 2
        parts.append(f'<circle cx="{cx}" cy="{cy}" r="{cs * .4}" fill="#c33"/>')
        parts.append(f'<text x="{cx}" y="{cy + 4}" fill="#fff" text-anchor="middle" font-size="{cs // 3.2:.0f}">{m["id"]}</text>')
    for letter, (x, y) in q.get("letters", {}).items():
        parts.append(f'<text x="{x * cs + cs - 9}" y="{y * cs + 12}" fill="#1d4fd1" font-weight="bold" font-size="13">{letter}</text>')
    for t in q.get("traps", []):
        parts.append(f'<text x="{t["x"] * cs + 4}" y="{t["y"] * cs + cs - 4}" fill="#d17a1d" font-weight="bold">T</text>')
    parts.append("</svg>")
    return "\n".join(parts)

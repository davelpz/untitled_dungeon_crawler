"""Seeded procedural dungeon generator (Phase 3 of issue #24).

Pure Python, deterministic from ``GenConfig.seed``, emitting standard quest JSON that passes
:func:`hqgm.quests.validate` and plays identically to hand-crafted quests.

Supports:
* Single-zone (``floors=1``) and multi-floor / multi-zone (``floors>=2``) quests.
* Three layout styles: ``"classic"`` (rooms and corridors with doors), ``"open"`` (connected halls
  with doorless ``openEdges`` archways), and ``"cavern"`` (organic silhouettes carved with ``void``
  and ``rock``).
* Themes (``"dungeon"``, ``"cavern"``, ``"crypt"``, ``"outdoor"``) and difficulty tiers
  (``"easy"``, ``"normal"``, ``"hard"``).
"""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass
from typing import Any

from .board import BoardLayout, cell_key, door_cells, edge_between, layout_from_dict, parse_edge
from .rules import zones as zones_mod

STYLES = ("classic", "open", "cavern")
THEMES = ("dungeon", "cavern", "crypt", "outdoor")
DIFFICULTIES = ("easy", "normal", "hard")
WIN_MODES = ("boss", "clear")

_THEME_TITLES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "dungeon": (("Sunken", "Iron", "Black", "Shadow", "Forsaken"), ("Keep", "Vaults", "Bastion", "Stronghold", "Halls")),
    "cavern": (("Echoing", "Deep", "Crystalline", "Fungal", "Shattered"), ("Caverns", "Grotto", "Depths", "Chasm", "Hollows")),
    "crypt": (("Whispering", "Ashen", "Cursed", "Forgotten", "Weeping"), ("Crypt", "Catacombs", "Ossuary", "Sepulcher", "Tombs")),
    "outdoor": (("Misty", "Ruined", "Briar", "Storm", "Withered"), ("Courtyard", "Ruins", "Sanctum", "Crossing", "Citadel")),
}

_MONSTER_POOLS: dict[str, dict[str, list[str]]] = {
    "easy": {
        "dungeon": ["goblin", "goblin", "orc", "skeleton"],
        "cavern": ["goblin", "goblin", "orc", "abomination"],
        "crypt": ["skeleton", "skeleton", "zombie", "goblin"],
        "outdoor": ["goblin", "orc", "skeleton", "zombie"],
    },
    "normal": {
        "dungeon": ["orc", "goblin", "abomination", "dread_warrior"],
        "cavern": ["orc", "abomination", "goblin", "gargoyle"],
        "crypt": ["skeleton", "zombie", "mummy", "dread_warrior"],
        "outdoor": ["orc", "abomination", "skeleton", "dread_warrior"],
    },
    "hard": {
        "dungeon": ["orc", "dread_warrior", "gargoyle", "dread_sorcerer"],
        "cavern": ["abomination", "dread_warrior", "gargoyle", "orc"],
        "crypt": ["mummy", "dread_warrior", "dread_sorcerer", "skeleton"],
        "outdoor": ["dread_warrior", "abomination", "gargoyle", "dread_sorcerer"],
    },
}

_BOSS_BY_THEME: dict[str, dict[str, tuple[str, str]]] = {
    "easy": {
        "dungeon": ("orc", "Grimtooth"),
        "cavern": ("abomination", "Gloomjaw"),
        "crypt": ("mummy", "Barrow Lord"),
        "outdoor": ("orc", "Briar Chief"),
    },
    "normal": {
        "dungeon": ("dread_warrior", "Captain Kael"),
        "cavern": ("gargoyle", "Cragspire"),
        "crypt": ("dread_sorcerer", "Malveth the Pale"),
        "outdoor": ("dread_warrior", "Warden Vex"),
    },
    "hard": {
        "dungeon": ("gargoyle", "Iron Colossus"),
        "cavern": ("gargoyle", "Obsidian Warden"),
        "crypt": ("dread_sorcerer", "Archlich Morvain"),
        "outdoor": ("dread_sorcerer", "Stormbinder"),
    },
}

_THEME_FURNITURE: dict[str, list[tuple[str, int, int]]] = {
    "dungeon": [("table", 2, 1), ("weapons_rack", 1, 1), ("bookcase", 1, 1), ("cupboard", 1, 1)],
    "cavern": [("chest", 1, 1), ("alchemists_bench", 1, 1), ("table", 2, 1)],
    "crypt": [("tomb", 2, 1), ("sorcerers_table", 1, 1), ("bookcase", 1, 1)],
    "outdoor": [("table", 2, 1), ("weapons_rack", 1, 1), ("chest", 1, 1)],
}

_DIFFICULTY_BUDGET = {"easy": 6, "normal": 10, "hard": 14}
_DIFFICULTY_REWARD = {"easy": 150, "normal": 250, "hard": 400}


@dataclass(frozen=True)
class GenConfig:
    """Parameters controlling procedural quest generation."""
    seed: int = 1
    width: int = 18
    height: int = 14
    room_count: int = 6
    style: str = "classic"
    theme: str = "dungeon"
    difficulty: str = "normal"
    floors: int = 1
    trap_density: float = 0.25
    treasure_density: float = 0.35
    win_mode: str = "boss"
    quest_id: int = 100
    name: str | None = None


def _validate_config(cfg: GenConfig) -> None:
    if cfg.width < 10 or cfg.height < 8:
        raise ValueError("width must be >= 10 and height must be >= 8")
    if cfg.room_count < 2:
        raise ValueError("room_count must be >= 2")
    if cfg.style not in STYLES:
        raise ValueError(f"style must be one of {STYLES}")
    if cfg.theme not in THEMES:
        raise ValueError(f"theme must be one of {THEMES}")
    if cfg.difficulty not in DIFFICULTIES:
        raise ValueError(f"difficulty must be one of {DIFFICULTIES}")
    if cfg.floors < 1:
        raise ValueError("floors must be >= 1")
    if cfg.win_mode not in WIN_MODES:
        raise ValueError(f"win_mode must be one of {WIN_MODES}")


def _rect_center(r: tuple[int, int, int, int]) -> tuple[int, int]:
    return (r[0] + r[2]) // 2, (r[1] + r[3]) // 2


def _rects_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int], pad: int) -> bool:
    return not (a[2] + pad < b[0] or b[2] + pad < a[0] or a[3] + pad < b[1] or b[3] + pad < a[1])


def _place_rooms(rng: random.Random, w: int, h: int, target: int, style: str) -> list[tuple[int, int, int, int]]:
    """Place non-overlapping rectangular rooms (at least 2, each >= 3x3)."""
    pad = 0 if style == "open" else 1
    rooms: list[tuple[int, int, int, int]] = []
    # Guarantee entry room near top-left so stairs always fit comfortably.
    rw0, rh0 = rng.randint(3, min(4, w - 4)), rng.randint(3, min(4, h - 4))
    rooms.append((1, 1, 1 + rw0 - 1, 1 + rh0 - 1))

    attempts = target * 40
    for _ in range(attempts):
        if len(rooms) >= target:
            break
        rw = rng.randint(3, min(5, max(3, w // 3)))
        rh = rng.randint(3, min(4, max(3, h // 3)))
        x1 = rng.randint(1, w - rw - 1)
        y1 = rng.randint(1, h - rh - 1)
        cand = (x1, y1, x1 + rw - 1, y1 + rh - 1)
        if not any(_rects_overlap(cand, r, pad) for r in rooms):
            rooms.append(cand)

    # Guarantee at least 2 rooms even on tight dimensions.
    if len(rooms) < 2:
        rx2 = w - 2
        ry2 = h - 2
        rooms.append((max(rooms[0][2] + 2, rx2 - 2), max(1, ry2 - 2), rx2, ry2))
    return rooms


def _carve_l_path(rng: random.Random, a: tuple[int, int], b: tuple[int, int]) -> list[tuple[int, int]]:
    """Return an L-shaped orthogonal path from ``a`` to ``b`` (inclusive)."""
    x, y = a
    cx2, cy2 = b
    path: list[tuple[int, int]] = [(x, y)]
    if rng.random() < 0.5:
        while x != cx2:
            x += 1 if cx2 > x else -1
            path.append((x, y))
        while y != cy2:
            y += 1 if cy2 > y else -1
            path.append((x, y))
    else:
        while y != cy2:
            y += 1 if cy2 > y else -1
            path.append((x, y))
        while x != cx2:
            x += 1 if cx2 > x else -1
            path.append((x, y))
    return path


def _connect_rooms(
    rng: random.Random,
    rooms: list[tuple[int, int, int, int]],
    w: int,
    h: int,
    style: str,
) -> tuple[set[tuple[int, int]], set[str], set[str]]:
    """Connect all rooms via a spanning tree plus optional loops. Returns (corridor_cells, door_edges, open_edges)."""
    n = len(rooms)
    centers = [_rect_center(r) for r in rooms]
    in_tree = {0}
    pairs: list[tuple[int, int]] = []
    while len(in_tree) < n:
        best = min(
            (abs(centers[u][0] - centers[v][0]) + abs(centers[u][1] - centers[v][1]), u, v)
            for u in sorted(in_tree) for v in range(n) if v not in in_tree
        )
        in_tree.add(best[2])
        pairs.append((best[1], best[2]))

    if n >= 4:
        u, v = rng.sample(range(n), 2)
        if (u, v) not in pairs and (v, u) not in pairs:
            pairs.append((u, v))

    reg: list[list[int | None]] = [[None] * w for _ in range(h)]
    for idx, (x1, y1, x2, y2) in enumerate(rooms):
        for y in range(y1, y2 + 1):
            for x in range(x1, x2 + 1):
                reg[y][x] = idx

    corridors: set[tuple[int, int]] = set()
    door_edges: set[str] = set()
    open_edges: set[str] = set()

    for u, v in pairs:
        path = _carve_l_path(rng, centers[u], centers[v])
        for (ax, ay), (bx, by) in zip(path, path[1:], strict=False):
            if reg[ay][ax] is None:
                corridors.add((ax, ay))
            if reg[by][bx] is None:
                corridors.add((bx, by))
            if reg[ay][ax] != reg[by][bx]:
                ek = edge_between(ax, ay, bx, by)
                if style == "open" and (reg[ay][ax] is not None and reg[by][bx] is not None or rng.random() < 0.65):
                    open_edges.add(ek)
                else:
                    door_edges.add(ek)

    door_edges -= open_edges
    return corridors, door_edges, open_edges


def _populate_rooms(
    cfg: GenConfig,
    rng: random.Random,
    floor_idx: int,
    room_rects: list[tuple[int, int, int, int]],
    occupied: set[tuple[int, int]],
    passage_adjacent: set[tuple[int, int]],
    letter_iter: list[str],
    monsters: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, list[int]], dict[str, dict[str, Any]]]:
    """Place furniture, treasure notes, and monsters across non-entry rooms."""
    furniture: list[dict[str, Any]] = []
    letters: dict[str, list[int]] = {}
    notes: dict[str, dict[str, Any]] = {}
    furn_n = 0
    mon_n = len(monsters)
    pool = _MONSTER_POOLS[cfg.difficulty][cfg.theme]
    budget = max(2, _DIFFICULTY_BUDGET[cfg.difficulty] // cfg.floors)
    furn_pool = _THEME_FURNITURE[cfg.theme]

    non_entry = list(range(1, len(room_rects)))
    rng.shuffle(non_entry)
    placed_monsters = len(monsters)

    for idx in non_entry:
        rx1, ry1, rx2, ry2 = room_rects[idx]
        free = [
            (x, y)
            for y in range(ry1, ry2 + 1)
            for x in range(rx1, rx2 + 1)
            if (x, y) not in occupied and (x, y) not in passage_adjacent
        ]
        rng.shuffle(free)

        if free and letter_iter and rng.random() < cfg.treasure_density:
            fx, fy = free.pop()
            occupied.add((fx, fy))
            furn_n += 1
            letter = letter_iter.pop(0)
            gold = rng.choice([50, 75, 100, 150])
            furniture.append({"id": f"f{floor_idx}_fn{furn_n}", "t": "chest", "x": fx, "y": fy, "w": 1, "h": 1, "note": letter})
            letters[letter] = [fx, fy]
            notes[letter] = {"kind": "treasure", "gold": gold, "text": f"Inside the chest you discover {gold} gold coins!"}
        elif free and rng.random() < 0.5:
            ft, fw, fh = rng.choice(furn_pool)
            for fx, fy in list(free):
                cells = [(fx + dx, fy + dy) for dy in range(fh) for dx in range(fw)]
                if all(rx1 <= cx <= rx2 and ry1 <= cy <= ry2 and (cx, cy) not in occupied
                       and (cx, cy) not in passage_adjacent for cx, cy in cells):
                    for cxy in cells:
                        occupied.add(cxy)
                        if cxy in free:
                            free.remove(cxy)
                    furn_n += 1
                    furniture.append({"id": f"f{floor_idx}_fn{furn_n}", "t": ft, "x": fx, "y": fy, "w": fw, "h": fh})
                    break

        want = min(len(free), max(1, budget // max(1, len(non_entry)))) if placed_monsters < budget else 0
        for _ in range(want):
            if placed_monsters >= budget or not free:
                break
            mx, my = free.pop()
            occupied.add((mx, my))
            mon_n += 1
            placed_monsters += 1
            monsters.append({"id": f"f{floor_idx}_m{mon_n}", "t": rng.choice(pool), "x": mx, "y": my})

    return furniture, letters, notes


def _build_floor(
    cfg: GenConfig,
    rng: random.Random,
    floor_idx: int,
    total_floors: int,
    letter_iter: list[str],
) -> tuple[dict[str, Any], str | None, tuple[int, int], tuple[int, int]]:
    """Generate one floor's zone dict. Returns ``(zone_dict, boss_id, entry_spot, exit_spot)``."""
    w, h = cfg.width, cfg.height
    room_rects = _place_rooms(rng, w, h, cfg.room_count, cfg.style)
    corridors, door_edges, open_edges = _connect_rooms(rng, room_rects, w, h, cfg.style)

    rooms_dict: dict[str, list[list[int]]] = {f"R{i + 1}": [list(r)] for i, r in enumerate(room_rects)}
    room_cells = {(x, y) for x1, y1, x2, y2 in room_rects for y in range(y1, y2 + 1) for x in range(x1, x2 + 1)}

    void_cells: set[str] = set()
    if cfg.style == "cavern":
        void_cells = {cell_key(x, y) for y in range(h) for x in range(w)
                      if (x, y) not in room_cells and (x, y) not in corridors}

    layout_dict: dict[str, Any] = {"width": w, "height": h, "theme": cfg.theme, "rooms": rooms_dict}
    if open_edges:
        layout_dict["openEdges"] = sorted(open_edges)
    if void_cells:
        layout_dict["void"] = sorted(void_cells)

    layout = layout_from_dict(layout_dict)
    doors: list[dict[str, Any]] = []
    for ek in sorted(door_edges):
        d, ex, ey = parse_edge(ek)
        ax, ay, bx, by = door_cells(d, ex, ey)
        if layout.is_playable(ax, ay) and layout.is_playable(bx, by) and layout.is_wall_edge(d, ex, ey):
            doors.append({"key": ek, "d": d, "x": ex, "y": ey})

    # Keep squares adjacent to doors AND openEdges free of furniture so passages are never blocked.
    occupied: set[tuple[int, int]] = set()
    passage_adjacent: set[tuple[int, int]] = set()
    for ek in [str(d_rec["key"]) for d_rec in doors] + sorted(open_edges):
        ax, ay, bx, by = door_cells(*parse_edge(ek))
        passage_adjacent.add((ax, ay))
        passage_adjacent.add((bx, by))

    ex1, ey1, _ex2, _ey2 = room_rects[0]
    for dy in (0, 1):
        for dx in (0, 1):
            occupied.add((ex1 + dx, ey1 + dy))
    entry_spot = (ex1, ey1)

    c0 = _rect_center(room_rects[0])
    goal_idx = max(range(1, len(room_rects)), key=lambda i: (
        abs(_rect_center(room_rects[i])[0] - c0[0]) + abs(_rect_center(room_rects[i])[1] - c0[1])
    ))
    exit_spot = _rect_center(room_rects[goal_idx])
    if floor_idx < total_floors:
        occupied.add(exit_spot)

    monsters: list[dict[str, Any]] = []
    boss_id: str | None = None
    if floor_idx == total_floors:
        boss_type, boss_name = _BOSS_BY_THEME[cfg.difficulty][cfg.theme]
        boss_id = f"f{floor_idx}_boss"
        occupied.add(exit_spot)
        monsters.append({"id": boss_id, "t": boss_type, "x": exit_spot[0], "y": exit_spot[1], "name": boss_name})

    furniture, letters, notes = _populate_rooms(
        cfg, rng, floor_idx, room_rects, occupied, passage_adjacent, letter_iter, monsters
    )

    corridor_candidates = [
        (x, y) for (x, y) in sorted(corridors)
        if (x, y) not in occupied and (x, y) not in passage_adjacent
    ]
    rng.shuffle(corridor_candidates)
    trap_count = min(len(corridor_candidates), int(round(len(room_rects) * cfg.trap_density)))
    traps = [{"x": tx, "y": ty, "kind": rng.choice(["pit", "spear"])} for tx, ty in corridor_candidates[:trap_count]]

    zone_dict: dict[str, Any] = {
        "name": f"Floor {floor_idx}",
        "layout": layout_dict,
        "rock": [],
        "doors": doors,
        "blocked": [],
        "furniture": furniture,
        "monsters": monsters,
        "traps": traps,
        "letters": letters,
        "notes": notes,
    }
    if floor_idx == 1:
        zone_dict["stairs"] = {"x": ex1, "y": ey1}
    return zone_dict, boss_id, entry_spot, exit_spot


def _quest_title(cfg: GenConfig, rng: random.Random) -> str:
    if cfg.name:
        return cfg.name
    adjs, nouns = _THEME_TITLES[cfg.theme]
    return f"The {rng.choice(adjs)} {rng.choice(nouns)}"


def generate_quest(cfg: GenConfig | None = None) -> dict[str, Any]:
    """Generate a complete, validated quest JSON dict from ``cfg`` (deterministic for a given seed)."""
    c = cfg or GenConfig()
    _validate_config(c)
    rng = random.Random(c.seed)
    title = _quest_title(c, rng)
    wandering = _MONSTER_POOLS[c.difficulty][c.theme][0]
    letter_iter = [chr(ord("A") + i) for i in range(26)]

    floors_data: list[tuple[dict[str, Any], str | None, tuple[int, int], tuple[int, int]]] = []
    for f_idx in range(1, c.floors + 1):
        floors_data.append(_build_floor(c, rng, f_idx, c.floors, letter_iter))

    boss_id = floors_data[-1][1]
    if c.win_mode == "boss" and boss_id:
        boss_name = next((m.get("name", "the boss") for m in floors_data[-1][0]["monsters"] if m["id"] == boss_id), "the boss")
        goal = f"Defeat {boss_name} to conquer {title}."
        win: dict[str, Any] = {"killed": [boss_id], "home": False}
    else:
        goal = f"Clear all monsters from {title}."
        win = {"killed": "all", "home": False}

    parchment = f"Brave heroes, enter {title}. {goal}"
    reward = {"gold": _DIFFICULTY_REWARD[c.difficulty], "split": True}

    if c.floors == 1:
        z0 = floors_data[0][0]
        return {
            "id": c.quest_id,
            "name": title,
            "goal": goal,
            "parchment": parchment,
            "layout": z0["layout"],
            "stairs": z0["stairs"],
            "rock": z0["rock"],
            "doors": z0["doors"],
            "blocked": z0["blocked"],
            "furniture": z0["furniture"],
            "monsters": z0["monsters"],
            "traps": z0["traps"],
            "letters": z0["letters"],
            "notes": z0["notes"],
            "wandering": wandering,
            "win": win,
            "reward": reward,
        }

    # Multi-floor quest: wire bidirectional transitions between floor_i and floor_{i+1}.
    zones_map: dict[str, dict[str, Any]] = {}
    for i, (zdict, _bid, _entry, _exit) in enumerate(floors_data):
        zid = f"floor_{i + 1}"
        zdict["transitions"] = []
        zones_map[zid] = zdict

    for i in range(c.floors - 1):
        src_id, dst_id = f"floor_{i + 1}", f"floor_{i + 2}"
        _, _, _, src_exit = floors_data[i]
        _, _, dst_entry, _ = floors_data[i + 1]
        kind = "portal" if c.theme == "crypt" else "stairs"
        dst_landing = [[dst_entry[0] + dx, dst_entry[1] + dy] for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1))]
        zones_map[src_id]["transitions"].append({
            "id": f"down_{i + 1}",
            "x": src_exit[0],
            "y": src_exit[1],
            "toZone": dst_id,
            "to": dst_landing,
            "label": f"Descend to Floor {i + 2}",
            "kind": kind,
        })
        zones_map[dst_id]["transitions"].append({
            "id": f"up_{i + 2}",
            "x": dst_entry[0],
            "y": dst_entry[1],
            "toZone": src_id,
            "to": [[src_exit[0], src_exit[1]]],
            "label": f"Ascend to Floor {i + 1}",
            "kind": kind,
        })

    return {
        "id": c.quest_id,
        "name": title,
        "goal": goal,
        "parchment": parchment,
        "startZone": "floor_1",
        "zones": zones_map,
        "wandering": wandering,
        "win": win,
        "reward": reward,
    }


def _zone_reachable(zquest: dict[str, Any], start: tuple[int, int]) -> set[tuple[int, int]]:
    """BFS over a zone treating all doors and openEdges as passable, avoiding rock/void/furniture/blocked."""
    lay: BoardLayout = layout_from_dict(zquest.get("layout"))
    door_keys = {d["key"] for d in zquest.get("doors", [])} | {d["key"] for d in zquest.get("secretDoors", [])}
    blocked: set[tuple[int, int]] = set()
    for ck in zquest.get("rock", []):
        rx, ry = map(int, ck.split(","))
        blocked.add((rx, ry))
    for b in zquest.get("blocked", []):
        blocked.add((b["x"], b["y"]))
    for f in zquest.get("furniture", []):
        for dy in range(f.get("h", 1)):
            for dx in range(f.get("w", 1)):
                blocked.add((f["x"] + dx, f["y"] + dy))

    seen = {start}
    q = deque([start])
    while q:
        x, y = q.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = x + dx, y + dy
            if (nx, ny) in seen or not lay.is_playable(nx, ny) or (nx, ny) in blocked:
                continue
            ek = edge_between(x, y, nx, ny)
            d, ex, ey = parse_edge(ek)
            if lay.is_wall_edge(d, ex, ey) and ek not in door_keys:
                continue
            seen.add((nx, ny))
            q.append((nx, ny))
    return seen


def is_solvable(quest: dict[str, Any]) -> bool:
    """True when every monster and every zone transition in ``quest`` is reachable from the starting stairs."""
    if not zones_mod.is_multi_zone(quest):
        st = quest["stairs"]
        reach = _zone_reachable(quest, (st["x"], st["y"]))
        return all((m["x"], m["y"]) in reach for m in quest.get("monsters", []))

    start_zid = zones_mod.default_zone_id(quest)
    z0 = zones_mod.active_zone_quest(quest, start_zid)  # type: ignore[arg-type]
    st = z0["stairs"]
    visited_zones: set[str] = set()
    queue: deque[tuple[str, tuple[int, int]]] = deque([(start_zid, (st["x"], st["y"]))])
    while queue:
        zid, pos = queue.popleft()
        if zid in visited_zones:
            continue
        visited_zones.add(zid)
        zq: dict[str, Any] = dict(zones_mod.active_zone_quest(quest, zid))  # type: ignore[arg-type]
        reach = _zone_reachable(zq, pos)
        mons: list[dict[str, Any]] = list(zq.get("monsters") or [])
        if not all((m["x"], m["y"]) in reach for m in mons):
            return False
        trs: list[dict[str, Any]] = list(zq.get("transitions") or [])
        for tr in trs:
            if (tr["x"], tr["y"]) not in reach:
                return False
            dst = tr["toZone"]
            if dst not in visited_zones and tr.get("to"):
                queue.append((dst, (int(tr["to"][0][0]), int(tr["to"][0][1]))))
    return visited_zones == set(quest["zones"])

"""The gameboard geometry: the classic 26 x 19 HeroQuest board preset plus data-driven :class:`BoardLayout`.

What this module owns:
* :class:`BoardLayout`: arbitrary board dimensions, named room regions, explicit internal walls,
  doorless open edges (archways), void cells, and optional visual theme;
* ``CLASSIC_LAYOUT`` and module-level ``W``, ``H``, ``ROOMS``, ``REGION``, ``in_bounds``, ``reg``,
  ``is_wall_edge`` (the classic 26 x 19 preset, used whenever a quest omits ``layout``);
* ``layout_from_dict`` and ``layout_for`` to resolve a quest or game/state's :class:`BoardLayout`;
* edge keys: ``V:x:y`` is the edge between (x-1, y) and (x, y); ``H:x:y`` is between (x, y-1) and (x, y).

What it does not own: anything quest specific (doors, furniture, monsters live in the quest file) and
anything that depends on the game state (open doors, figures). That is ``hqgm.rules``. Heroes and monster
types (names, stat cards) are data: ``hqgm.roster``.

Coordinates: x grows to the right (0..w-1), y grows downwards (0..h-1). Positions in JSON are ``"x,y"``
strings where a set is needed (``rock``, ``void``) and ``{x, y}`` objects or ``[x, y]`` pairs elsewhere.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

W, H = 26, 19

# Room letter -> list of inclusive rectangles (x1, y1, x2, y2). Room S is L-shaped, so it has two.
ROOMS: dict[str, list[tuple[int, int, int, int]]] = {
    "A": [(1, 1, 4, 3)], "B": [(5, 1, 8, 3)], "C": [(1, 4, 4, 8)], "D": [(5, 4, 8, 8)], "E": [(9, 1, 11, 5)],
    "F": [(14, 1, 16, 5)], "G": [(17, 1, 20, 4)], "H": [(21, 1, 24, 4)], "I": [(17, 5, 20, 8)], "J": [(21, 5, 24, 8)],
    "K": [(10, 7, 15, 11)],
    "L": [(1, 10, 4, 13)], "M": [(5, 10, 6, 12)], "N": [(7, 10, 8, 12)], "O": [(1, 14, 4, 17)], "P": [(5, 13, 8, 17)],
    "Q": [(9, 13, 11, 17)],
    "R": [(14, 13, 17, 17)], "S": [(17, 10, 20, 12), (18, 13, 20, 13)], "T": [(21, 10, 24, 13)], "U": [(18, 14, 20, 17)],
    "V": [(21, 14, 24, 17)],
}


def cell_key(x: int, y: int) -> str:
    return f"{x},{y}"


def edge_key(d: str, x: int, y: int) -> str:
    return f"{d}:{x}:{y}"


def edge_between(ax: int, ay: int, bx: int, by: int) -> str:
    """Key of the edge shared by two orthogonally adjacent squares."""
    if ax != bx:
        return edge_key("V", max(ax, bx), ay)
    return edge_key("H", ax, max(ay, by))


def parse_edge(key: str) -> tuple[str, int, int]:
    d, x, y = key.split(":")
    return d, int(x), int(y)


def door_cells(d: str, x: int, y: int) -> tuple[int, int, int, int]:
    """The two squares on either side of a door edge: (ax, ay, bx, by)."""
    return (x - 1, y, x, y) if d == "V" else (x, y - 1, x, y)


class BoardLayout:
    """Data-driven board geometry: dimensions, room regions, explicit walls, open edges, void cells, and theme."""

    def __init__(
        self,
        w: int,
        h: int,
        rooms: Mapping[str, list[tuple[int, int, int, int]]] | None = None,
        *,
        walls: set[str] | frozenset[str] = frozenset(),
        open_edges: set[str] | frozenset[str] = frozenset(),
        void: set[str] | frozenset[str] = frozenset(),
        theme: str = "dungeon",
    ) -> None:
        self.w = int(w)
        self.h = int(h)
        self.theme = str(theme or "dungeon")
        self.rooms: dict[str, list[tuple[int, int, int, int]]] = {
            str(k): [tuple(int(v) for v in rect) for rect in rects]  # type: ignore[misc]
            for k, rects in (rooms or {}).items()
        }
        self.walls: frozenset[str] = frozenset(walls)
        self.open_edges: frozenset[str] = frozenset(open_edges)
        self.void: frozenset[str] = frozenset(void)

        # REGION[y][x] = room id or None. Later rectangles win, matching JS. Void squares are always None.
        region: list[list[str | None]] = [[None] * self.w for _ in range(self.h)]
        for room_id, rects in self.rooms.items():
            for x1, y1, x2, y2 in rects:
                for y in range(max(0, y1), min(self.h - 1, y2) + 1):
                    for x in range(max(0, x1), min(self.w - 1, x2) + 1):
                        region[y][x] = room_id
        for ck in self.void:
            vx, vy = map(int, ck.split(","))
            if 0 <= vx < self.w and 0 <= vy < self.h:
                region[vy][vx] = None
        self.region = region

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.w and 0 <= y < self.h

    def is_void(self, x: int, y: int) -> bool:
        return cell_key(x, y) in self.void

    def is_playable(self, x: int, y: int) -> bool:
        return self.in_bounds(x, y) and not self.is_void(x, y)

    def reg(self, x: int, y: int) -> str | None:
        """Room id of a square, or None for a corridor/void/out-of-bounds square."""
        if not self.in_bounds(x, y):
            return None
        return self.region[y][x]

    def all_rooms(self) -> set[str]:
        """Every room id that occupies at least one playable square."""
        return {r for row in self.region for r in row if r is not None}

    def is_wall_edge(self, d: str, x: int, y: int) -> bool:
        """True if this edge has a wall (playable/void or board perimeter, explicit wall, or region boundary)."""
        ax, ay, bx, by = door_cells(d, x, y)
        a_play = self.is_playable(ax, ay)
        b_play = self.is_playable(bx, by)
        if not a_play and not b_play:
            return False
        if a_play != b_play:
            return True
        ek = edge_key(d, x, y)
        if ek in self.open_edges:
            return False
        if ek in self.walls:
            return True
        return self.region[ay][ax] != self.region[by][bx]

    def to_dict(self) -> dict[str, Any]:
        """Serialize the full layout to a plain JSON-compatible dict."""
        out: dict[str, Any] = {
            "width": self.w,
            "height": self.h,
            "theme": self.theme,
            "rooms": {k: [list(r) for r in rects] for k, rects in self.rooms.items()},
        }
        if self.walls:
            out["walls"] = sorted(self.walls)
        if self.open_edges:
            out["openEdges"] = sorted(self.open_edges)
        if self.void:
            out["void"] = sorted(self.void)
        return out

    def to_public_dict(
        self,
        explored_cells: set[str] | None,
        revealed_rooms: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Project this layout for a browser with fog-of-war secrecy: only explored geometry is included.

        Unrevealed rooms, unexplored internal walls, unexplored openEdges, and unexplored void cells are
        omitted. Walls separating an explored corridor square from an unrevealed room are emitted as explicit
        walls so the client renders the visible corridor wall without learning the room behind it.
        """
        if explored_cells is None:
            return self.to_dict()

        pub_rooms = {
            k: [list(r) for r in rects]
            for k, rects in self.rooms.items()
            if revealed_rooms.get(k)
        }

        def edge_touched(ek: str) -> bool:
            ax, ay, bx, by = door_cells(*parse_edge(ek))
            return cell_key(ax, ay) in explored_cells or cell_key(bx, by) in explored_cells

        def cell_near_explored(ck: str) -> bool:
            cx, cy = map(int, ck.split(","))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if cell_key(cx + dx, cy + dy) in explored_cells:
                        return True
            return False

        pub_walls: set[str] = {ek for ek in self.walls if edge_touched(ek)}
        pub_open: set[str] = {ek for ek in self.open_edges if edge_touched(ek)}
        pub_void: set[str] = {ck for ck in self.void if cell_near_explored(ck)}

        # Ensure every wall touching an explored square is preserved even when the room on the far side is hidden.
        for ck in explored_cells:
            cx, cy = map(int, ck.split(","))
            if not self.is_playable(cx, cy):
                continue
            for d, ex, ey in (("V", cx, cy), ("V", cx + 1, cy), ("H", cx, cy), ("H", cx, cy + 1)):
                if not self.is_wall_edge(d, ex, ey):
                    continue
                ax, ay, bx, by = door_cells(d, ex, ey)
                a_play = self.in_bounds(ax, ay) and cell_key(ax, ay) not in pub_void
                b_play = self.in_bounds(bx, by) and cell_key(bx, by) not in pub_void
                if a_play and b_play:
                    raw_a = self.region[ay][ax]
                    raw_b = self.region[by][bx]
                    ra = raw_a if (raw_a is not None and revealed_rooms.get(raw_a)) else None
                    rb = raw_b if (raw_b is not None and revealed_rooms.get(raw_b)) else None
                    if ra == rb:
                        pub_walls.add(edge_key(d, ex, ey))

        out: dict[str, Any] = {
            "width": self.w,
            "height": self.h,
            "theme": self.theme,
            "rooms": pub_rooms,
            "partial": True,
        }
        if pub_walls:
            out["walls"] = sorted(pub_walls)
        if pub_open:
            out["openEdges"] = sorted(pub_open)
        if pub_void:
            out["void"] = sorted(pub_void)
        return out


CLASSIC_LAYOUT = BoardLayout(W, H, ROOMS, theme="dungeon")
REGION: list[list[str | None]] = CLASSIC_LAYOUT.region


def layout_from_dict(data: Mapping[str, Any] | None) -> BoardLayout:
    """Build a :class:`BoardLayout` from a quest/board ``layout`` dict, or :data:`CLASSIC_LAYOUT` when None."""
    if not data:
        return CLASSIC_LAYOUT
    rooms_raw = data.get("rooms") or {}
    rooms: dict[str, list[tuple[int, int, int, int]]] = {
        str(k): [(int(r[0]), int(r[1]), int(r[2]), int(r[3])) for r in rects]
        for k, rects in rooms_raw.items()
    }
    return BoardLayout(
        w=int(data["width"]),
        h=int(data["height"]),
        rooms=rooms,
        walls=frozenset(data.get("walls") or ()),
        open_edges=frozenset(data.get("openEdges") or ()),
        void=frozenset(data.get("void") or ()),
        theme=str(data.get("theme") or "dungeon"),
    )


def layout_for(source: Mapping[str, Any] | None) -> BoardLayout:
    """Resolve the :class:`BoardLayout` for a quest dict or game/state dict (defaults to :data:`CLASSIC_LAYOUT`)."""
    if not source:
        return CLASSIC_LAYOUT
    if "layout" in source and isinstance(source["layout"], Mapping):
        return layout_from_dict(source["layout"])
    board = source.get("board")
    if isinstance(board, Mapping) and isinstance(board.get("layout"), Mapping):
        return layout_from_dict(board["layout"])
    return CLASSIC_LAYOUT


def in_bounds(x: int, y: int) -> bool:
    return CLASSIC_LAYOUT.in_bounds(x, y)


def reg(x: int, y: int) -> str | None:
    """Room letter of a square on the classic board, or None for a corridor square."""
    return CLASSIC_LAYOUT.reg(x, y)


def is_wall_edge(d: str, x: int, y: int) -> bool:
    """True if the classic printed board has a wall on this edge (a room boundary or the board edge)."""
    return CLASSIC_LAYOUT.is_wall_edge(d, x, y)

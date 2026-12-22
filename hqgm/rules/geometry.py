"""Walls, doors, melee reach and line of sight. Ported from web/js/board.js ("Geometry helpers").

All functions are pure. The game-state inputs are passed explicitly:
* ``doors``: ``game/state.doors``, ``{"V:5:2": "open" | "closed"}``. A door not in the dict is unknown
  to the heroes and counts as closed, which is what the printed wall does anyway.
* ``blocked``: a set of ``"x,y"`` squares that block sight (blocked-square tiles).
* ``figures``: a set of ``"x,y"`` squares holding a monster or a living hero (only for sight lines
  that figures block, such as spells).

The line-of-sight port keeps the JS arithmetic step for step (same float expressions, same order),
so the server reveals exactly what the artifact board revealed. tests/test_reveal.py checks it
against golden output recorded from board.js.
"""

from __future__ import annotations

import math

from ..board import CLASSIC_LAYOUT, BoardLayout, edge_between, edge_key, parse_edge


def edge_blocks(doors: dict[str, str], d: str, x: int, y: int, layout: BoardLayout = CLASSIC_LAYOUT) -> bool:
    """A wall that is not an open door."""
    if not layout.is_wall_edge(d, x, y):
        return False
    return doors.get(edge_key(d, x, y)) != "open"


def step_edge_blocks(doors: dict[str, str], ax: int, ay: int, bx: int, by: int,
                     layout: BoardLayout = CLASSIC_LAYOUT) -> bool:
    """Whether the edge between two orthogonally adjacent squares stops movement."""
    return edge_blocks(doors, *parse_edge(edge_between(ax, ay, bx, by)), layout=layout)


def can_melee(doors: dict[str, str], ax: int, ay: int, bx: int, by: int,
              layout: BoardLayout = CLASSIC_LAYOUT) -> bool:
    """Melee reach: orthogonally adjacent with no wall or closed door on the shared edge."""
    if abs(ax - bx) + abs(ay - by) != 1:
        return False
    return not step_edge_blocks(doors, ax, ay, bx, by, layout=layout)


def can_melee_diagonal(doors: dict[str, str], ax: int, ay: int, bx: int, by: int,
                       layout: BoardLayout = CLASSIC_LAYOUT) -> bool:
    """A long weapon (Staff, Longsword) reaches a diagonal neighbour unless both ways around the shared corner
    are walled (the same corner rule as line of sight: "touching a corner is fine")."""
    if abs(ax - bx) != 1 or abs(ay - by) != 1:
        return False
    via_a = (step_edge_blocks(doors, ax, ay, bx, ay, layout=layout)
             or step_edge_blocks(doors, bx, ay, bx, by, layout=layout))
    via_b = (step_edge_blocks(doors, ax, ay, ax, by, layout=layout)
             or step_edge_blocks(doors, ax, by, bx, by, layout=layout))
    return not (via_a and via_b)


def _sign(v: float) -> int:
    return (v > 0) - (v < 0)


def _near(v: float) -> bool:
    # JS: Math.abs(v - Math.round(v)) < 1e-9. Python's round() differs from Math.round only at exact
    # halves, where the distance is 0.5 either way, so the test gives the same answer.
    return abs(v - round(v)) < 1e-9


def los(doors: dict[str, str], blocked: set[str], ax: int, ay: int, bx: int, by: int,
        figures: set[str] | None = None, layout: BoardLayout = CLASSIC_LAYOUT) -> bool:
    """Line of sight from the centre of (ax, ay) to the centre of (bx, by).

    Blocked by walls, closed doors, and void squares. A line passing exactly through a grid corner is clear
    if at least one of the two ways around that corner is open. Blocked squares (and figures, when given)
    between the two ends block too; the end squares themselves never do.
    """
    x0, y0, x1, y1 = ax + .5, ay + .5, bx + .5, by + .5
    dx, dy = x1 - x0, y1 - y0
    sx, sy = _sign(dx), _sign(dy)

    def corner_blocked(k: int, j: int) -> bool:
        cx = k - 1 if sx > 0 else k
        cy = j - 1 if sy > 0 else j
        nx, ny = cx + sx, cy + sy
        v_a = edge_blocks(doors, "V", max(cx, nx), cy, layout=layout)
        h_a = edge_blocks(doors, "H", nx, max(cy, ny), layout=layout)
        h_b = edge_blocks(doors, "H", cx, max(cy, ny), layout=layout)
        v_b = edge_blocks(doors, "V", max(cx, nx), ny, layout=layout)
        return (v_a or h_a) and (h_b or v_b)

    for k in range(min(ax, bx) + 1, max(ax, bx) + 1):
        y = y0 + (k - x0) / dx * dy
        if _near(y):
            if corner_blocked(k, round(y)):
                return False
            continue
        if edge_blocks(doors, "V", k, math.floor(y), layout=layout):
            return False
    for k in range(min(ay, by) + 1, max(ay, by) + 1):
        x = x0 + (k - y0) / dy * dx
        if _near(x):
            continue
        if edge_blocks(doors, "H", math.floor(x), k, layout=layout):
            return False

    n = math.ceil(math.hypot(dx, dy) * 10)
    for i in range(1, n):
        px, py = x0 + dx * i / n, y0 + dy * i / n
        if _near(px) or _near(py):
            continue
        cx, cy = math.floor(px), math.floor(py)
        if (cx == ax and cy == ay) or (cx == bx and cy == by):
            continue
        if layout.is_void(cx, cy):
            return False
        key = f"{cx},{cy}"
        if key in blocked:
            return False
        if figures is not None and key in figures:
            return False
    return True

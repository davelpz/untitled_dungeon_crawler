"""Multi-floor / multi-zone quest support (Phase 2 of issue #24).

A quest JSON may define ``zones`` (named floors/regions, each with its own layout, doors, furniture,
monsters, traps, letters, notes, and ``transitions`` linking ``(zoneA, x, y)`` to ``(zoneB, x', y')``).
Single-zone quests omit ``zones`` and pay zero overhead.

Design:
* Active-zone projection (:func:`active_zone_quest`): returns a standard :class:`Quest` dict for the
  active zone so every existing rules module works unchanged.
* Active-zone state stays at the top level of ``game/state``; inactive zones are snapshotted in
  ``state["zones"][zone_id]`` (stripped by :func:`hqgm.server.browser_view` so browsers never see
  inactive zones' hidden data).
* Whole-party transitions (:func:`change_zone`): when the active hero stands on a transition square and
  activates it, the entire living party (plus living allies) moves together to the target zone,
  preserving per-zone state when returning later.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any, cast

from ..board import cell_key, layout_for
from . import Illegal
from .figures import blocked_squares, free_squares_around, living_allies, occupied
from .reveal import log, reveal_from
from .schema import GameState, PublicBoard, Quest, QuestMonster, ZoneTransition

# Per-zone keys snapshotted in state["zones"][zone_id] when leaving a zone.
ZONE_STATE_KEYS: tuple[str, ...] = (
    "board",
    "monsters",
    "furniture",
    "furnitureGone",
    "furnitureMoved",
    "blocked",
    "doors",
    "secretFound",
    "rooms",
    "seenCells",
    "traps",
    "trapsGone",
    "trapWatch",
    "trapsDisarmed",
    "looseCeiling",
    "searched",
    "mine",
)

# Quest-level fields inherited by every zone projection.
_QUEST_META_KEYS: tuple[str, ...] = (
    "id",
    "name",
    "goal",
    "parchment",
    "wandering",
    "wanderingText",
    "escape",
    "reward",
    "win",
    "equipmentTaken",
    "questItems",
    "bounty",
    "fallingBlocks",
)

# Per-zone defaults when omitted in a QuestZone definition.
_ZONE_DEFAULTS: dict[str, Any] = {
    "rock": [],
    "doors": [],
    "secretDoors": [],
    "blocked": [],
    "furniture": [],
    "monsters": [],
    "traps": [],
    "letters": {},
    "notes": {},
    "transitions": [],
}

_STAIR_OFFSETS = [(0, 0), (1, 0), (0, 1), (1, 1)]


def is_multi_zone(quest: Mapping[str, Any]) -> bool:
    """True when ``quest`` defines multiple named zones."""
    return isinstance(quest.get("zones"), Mapping) and bool(quest["zones"])


def default_zone_id(quest: Mapping[str, Any]) -> str:
    """The starting zone id for a multi-zone quest."""
    zones = quest.get("zones")
    if not isinstance(zones, Mapping) or not zones:
        raise Illegal("Quest has no zones.")
    start = quest.get("startZone")
    if isinstance(start, str) and start in zones:
        return start
    return str(next(iter(zones)))


def active_zone_quest(quest: Quest, zone_id: str | None = None) -> Quest:
    """Return a single-zone :class:`Quest` projection for ``zone_id`` (or ``quest`` itself if single-zone)."""
    if not is_multi_zone(quest):
        return quest
    zones = quest["zones"]
    zid = zone_id if (zone_id and zone_id in zones) else default_zone_id(quest)
    z = zones[zid]
    out: dict[str, Any] = {k: quest[k] for k in _QUEST_META_KEYS if k in quest}  # type: ignore[literal-required]
    for k, default in _ZONE_DEFAULTS.items():
        out[k] = z[k] if k in z else (list(default) if isinstance(default, list) else dict(default))  # type: ignore[literal-required]
    for k in ("layout", "stairs", "start", "escapeTo", "teleport"):
        if k in z:
            out[k] = z[k]  # type: ignore[literal-required]
    out["zoneId"] = zid
    out["zoneName"] = str(z.get("name") or zid)
    return cast(Quest, out)


def all_quest_monsters(quest: Quest) -> list[QuestMonster]:
    """Every monster across all zones of ``quest`` (or ``quest['monsters']`` for a single-zone quest)."""
    if not is_multi_zone(quest):
        return list(quest.get("monsters", []))
    out: list[QuestMonster] = []
    for z in quest["zones"].values():
        out.extend(z.get("monsters", []))
    return out


def public_transitions(quest: Quest) -> list[ZoneTransition]:
    """Public transition descriptors for ``game/state.board.transitions``."""
    out: list[ZoneTransition] = []
    for t in quest.get("transitions") or []:
        rec: ZoneTransition = {
            "id": str(t["id"]),
            "x": int(t["x"]),
            "y": int(t["y"]),
            "toZone": str(t["toZone"]),
            "label": str(t.get("label") or f"Go to {t['toZone']}"),
            "kind": str(t.get("kind") or "stairs"),
        }
        out.append(rec)
    return out


def available_transitions(state: GameState) -> list[ZoneTransition]:
    """Transitions in the active zone that the active hero is currently standing on."""
    if state.get("phase") != "heroes" or not state.get("active"):
        return []
    h = (state.get("heroes") or {}).get(state["active"] or "")
    if not h or not h.get("alive", True):
        return []
    hx, hy = h["x"], h["y"]
    board = state.get("board") or {}
    return [t for t in (board.get("transitions") or []) if t.get("x") == hx and t.get("y") == hy]


def _snapshot_zone(state: GameState) -> dict[str, Any]:
    """Copy the active zone's per-zone state keys for storage in ``state['zones'][zone_id]``."""
    snap: dict[str, Any] = {}
    for k in ZONE_STATE_KEYS:
        if k in state:
            snap[k] = copy.deepcopy(state[k])  # type: ignore[literal-required]
    return snap


def _clear_zone_state(state: GameState) -> None:
    """Reset per-zone keys on ``state`` before restoring or initializing another zone."""
    for k in ZONE_STATE_KEYS:
        state.pop(k, None)  # type: ignore[misc]
    state["monsters"] = {}
    state["furniture"] = {}
    state["blocked"] = {}
    state["doors"] = {}
    state["rooms"] = {}
    state["seenCells"] = []


def _restore_zone(state: GameState, snap: dict[str, Any]) -> None:
    _clear_zone_state(state)
    for k, v in snap.items():
        state[k] = copy.deepcopy(v)  # type: ignore[literal-required]


def _zone_board(zquest: Quest) -> PublicBoard:
    """Build ``PublicBoard`` for a freshly entered zone."""
    board: PublicBoard = {
        "quest": zquest["id"],
        "name": zquest["name"],
        "goal": zquest.get("goal", ""),
        "parchment": zquest.get("parchment", ""),
        "rock": list(zquest.get("rock", [])),
    }
    if zquest.get("stairs"):
        board["stairs"] = zquest["stairs"]
    if zquest.get("layout"):
        board["layout"] = zquest["layout"]
    if zquest.get("teleport"):
        board["teleport"] = True
    if zquest.get("zoneId"):
        board["zone"] = zquest["zoneId"]
        board["zoneName"] = zquest.get("zoneName") or zquest["zoneId"]
    if zquest.get("transitions"):
        board["transitions"] = public_transitions(zquest)
    return board


def _landing_spots(
    state: GameState,
    target_zquest: Quest,
    transition: ZoneTransition,
    count: int,
) -> list[tuple[int, int]]:
    """Resolve up to ``count`` playable landing squares in ``target_zquest`` for the arriving party."""
    lay = layout_for(target_zquest)
    raw: list[tuple[int, int]] = [(int(p[0]), int(p[1])) for p in (transition.get("to") or [])]
    if not raw and target_zquest.get("start"):
        raw = [(int(p[0]), int(p[1])) for p in target_zquest["start"]]
    if not raw and target_zquest.get("stairs"):
        st = target_zquest["stairs"]
        raw = [(int(st["x"]) + ox, int(st["y"]) + oy) for ox, oy in _STAIR_OFFSETS]

    blocked = blocked_squares(state, target_zquest)
    taken = {cell_key(m["x"], m["y"]) for m in (state.get("monsters") or {}).values()}
    chosen: list[tuple[int, int]] = []
    used: set[str] = set()
    for sx, sy in raw:
        ck = cell_key(sx, sy)
        if lay.is_playable(sx, sy) and ck not in blocked and ck not in taken and ck not in used:
            chosen.append((sx, sy))
            used.add(ck)
        if len(chosen) >= count:
            return chosen

    # If more heroes/allies arrive than explicit landing squares (or a square is blocked), expand nearby.
    anchor = chosen[0] if chosen else (raw[0] if raw else (0, 0))
    extras = free_squares_around(state, target_zquest, anchor[0], anchor[1], count + len(used) + 4)
    for ex, ey in extras:
        ck = cell_key(ex, ey)
        if ck not in used:
            chosen.append((ex, ey))
            used.add(ck)
        if len(chosen) >= count:
            break
    # Fallback: stack remaining figures on anchor (like the 2x2 stairway) if the room is completely full.
    while len(chosen) < count:
        chosen.append(anchor)
    return chosen


def change_zone(
    state: GameState,
    quest: Quest,
    transition_id: str,
    hero: str | None = None,
) -> dict[str, Any]:
    """Move the entire living party (and living allies) through ``transition_id`` into the destination zone."""
    if not is_multi_zone(quest):
        raise Illegal("This quest does not have multiple zones.")
    if state.get("phase") != "heroes" or not state.get("active") or not state.get("turn"):
        raise Illegal("It is not a hero's turn.")
    if state.get("pending"):
        raise Illegal("Resolve the pending defense first.")
    active = state["active"] or ""
    if hero and hero != active:
        raise Illegal(f"It is {active}'s turn, not {hero}'s.")
    h = state["heroes"][active]
    if not h.get("alive", True):
        raise Illegal("A fallen hero cannot trigger a zone transition.")

    cur_zone = state.get("zone") or default_zone_id(quest)
    cur_zquest = active_zone_quest(quest, cur_zone)
    tr = next((t for t in (cur_zquest.get("transitions") or []) if t.get("id") == transition_id), None)
    if tr is None:
        raise Illegal(f"No transition {transition_id!r} in zone {cur_zone!r}.")
    if (h["x"], h["y"]) != (int(tr["x"]), int(tr["y"])):
        raise Illegal("Stand on the stairs or portal to travel to the next zone.")
    to_zone = str(tr["toZone"])
    if to_zone not in quest["zones"]:
        raise Illegal(f"Destination zone {to_zone!r} does not exist.")

    # Save current zone state, switch active zone, and restore or initialize target zone.
    saved_zones = state.setdefault("zones", {})
    saved_zones[cur_zone] = _snapshot_zone(state)
    state["zone"] = to_zone
    target_zquest = active_zone_quest(quest, to_zone)
    if to_zone in saved_zones:
        _restore_zone(state, saved_zones[to_zone])
    else:
        _clear_zone_state(state)
        state["board"] = _zone_board(target_zquest)

    # Place all living heroes (active hero first, then remaining party in turn order) + living allies.
    living_heroes = [hid for hid in state.get("order") or [] if state["heroes"][hid].get("alive", True)]
    if active in living_heroes:
        living_heroes = [active, *[hid for hid in living_heroes if hid != active]]
    allies = living_allies(state)
    spots = _landing_spots(state, target_zquest, tr, len(living_heroes) + len(allies))
    for hid, (nx, ny) in zip(living_heroes, spots, strict=False):
        state["heroes"][hid]["x"] = nx
        state["heroes"][hid]["y"] = ny
    for ally, (nx, ny) in zip(allies, spots[len(living_heroes):], strict=False):
        ally["x"] = nx
        ally["y"] = ny

    # Cancel remaining movement & undo so a hero cannot undo a step back into the previous zone.
    turn = state["turn"]
    turn["moveLeft"] = 0
    turn["moveRoll"] = None
    turn["noUndo"] = True
    turn["sx"], turn["sy"] = h["x"], h["y"]

    # Reveal destination area around every arriving hero.
    for hid in living_heroes:
        hh = state["heroes"][hid]
        reveal_from(state, target_zquest, hh["x"], hh["y"])

    # Ensure occupied() check isn't unused; target zone's zoneName for log.
    _ = occupied
    dest_name = target_zquest.get("zoneName") or to_zone
    label = str(tr.get("label") or dest_name)
    log(state, f"The party travels to {dest_name}.")
    return {"from": cur_zone, "to": to_zone, "zoneName": dest_name, "label": label}

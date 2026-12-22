"""GM rulings and manual board adjustments: ``narrate``, ``gm_adjust``, ``trigger_event``, ``place_monster``.

Checked escape hatches for Malakor to apply rulings, place wandering/summoned monsters, narrate, and
trigger quest events. Re-exported by :mod:`hqgm.rules.zargon`.
"""

from __future__ import annotations

from typing import Any, cast

from ..board import cell_key, layout_for
from ..roster import is_monster_type, monster_name, monster_types, new_monster
from . import Illegal, equipment, events
from . import effects as fx_
from .figures import blocked_squares, fig_hp, fig_max_hp, occupied, set_fig_hp
from .reveal import find_secret_door, log, speak
from .schema import GameState, Monster, Quest
from .turns import settle

HERO_FIELDS = {
    "x": int, "y": int, "hp": int, "maxHp": int, "movement": int, "accuracy": int, "power": int,
    "evasion": int, "armor": int, "gold": int, "alive": bool, "talismanMode": str,
    "slots": dict, "spellSchools": list,
    # Legacy compat:
    "body": int, "maxBody": int, "poisonDamage": int,
}
MONSTER_FIELDS = {
    "x": int, "y": int, "hp": int, "maxHp": int, "movement": int, "accuracy": int, "power": int,
    "evasion": int, "armor": int, "name": str, "actionsPenalty": int, "movePenalty": int, "skipRound": int,
    # Legacy compat:
    "body": int, "maxBody": int,
}
TOP_FIELDS = {"won", "items", "itemsUsed", "spellsUsed", "notesTaken", "requests", "doors", "trapsDisarmed",
              "traps", "trapsGone"}
ALLY_FIELDS = {
    "x": int, "y": int, "hp": int, "body": int, "movement": int,
    "evasion": int, "armor": int, "alive": bool, "escort": str, "safe": bool,
}
REQUIRED_FIELDS = {"x", "y", "hp", "maxHp", "movement", "accuracy", "power", "evasion", "armor", "alive"}
LEAST = {
    "maxHp": 1, "maxBody": 1, "movement": 1, "power": 1, "evasion": 1, "armor": 0, "gold": 0,
    "actionsPenalty": 0, "movePenalty": 0, "poisonDamage": 0, "skipRound": 0,
}


def _card_deck(cards: dict[str, Any], name: str, deck: str | None) -> str:
    decks = [deck] if deck else [d for d, items in cards.items() if isinstance(items, list)]
    for d in decks:
        if any(c.get("name") == name for c in cards.get(d, [])):
            return d
    raise Illegal(f"No card named {name!r}{' in ' + deck if deck else ''}. Use lookup_card to find the exact name.")


def narrate(state: GameState, text: str, rev: int, now: int, cards: dict[str, Any],
            note: dict[str, Any] | None = None, card: dict[str, Any] | None = None) -> None:
    """Log line (Malakor's voice), plus optionally a parchment note and/or a card shown big on the board."""
    if not text and not note and not card:
        raise Illegal("Give text, a note or a card.")
    if text:
        log(state, text, True)
        speak(state, text, f"z{rev}", now)
    if note:
        if not note.get("text"):
            raise Illegal('note needs "text" (and optionally "title", "gold", "hero").')
        state["note"] = {"id": f"n{rev}", "title": note.get("title") or "", "text": note["text"],
                         "gold": int(note.get("gold") or 0), "hero": note.get("hero"), "ts": now}
    if card:
        name = card.get("card")
        if not name:
            raise Illegal('card needs "card" (the exact card name), optionally "deck", "hero", "caption".')
        state["reveal"] = {"id": f"r{rev}", "card": name, "deck": _card_deck(cards, name, card.get("deck")),
                           "hero": card.get("hero"), "caption": card.get("caption") or "", "ts": now}


def _check_square(state: GameState, quest: Quest, x: Any, y: Any, what: str) -> None:
    if not (isinstance(x, int) and isinstance(y, int) and layout_for(quest).is_playable(x, y)):
        raise Illegal(f"{what}: {x},{y} is not on the board.")
    if cell_key(x, y) in blocked_squares(state, quest):
        raise Illegal(f"{what}: {x},{y} is rock, a blocked square or furniture.")


def gm_adjust(state: GameState, quest: Quest, patch: dict[str, Any], reason: str) -> list[str]:
    """Apply a checked GM ruling. Returns what changed; raises Illegal for bad ids, fields, or values."""
    if not reason or not reason.strip():
        raise Illegal("Give a reason; it goes in the log so the players see why.")
    if not isinstance(patch, dict) or not patch:
        raise Illegal('patch must be an object, e.g. {"heroes": {"elf": {"hp": 5}}}.')
    unknown = set(patch) - {"heroes", "monsters", "allies"} - TOP_FIELDS
    if unknown:
        raise Illegal(f"Cannot adjust {', '.join(sorted(unknown))}. "
                      f"Allowed: heroes, monsters, allies, {', '.join(sorted(TOP_FIELDS))}.")
    for section in ("heroes", "monsters", "allies"):
        if patch.get(section) is not None and not isinstance(patch[section], dict):
            raise Illegal(f'{section} must be an object of ids, e.g. {{"{section}": {{"<id>": {{"hp": 3}}}}}}.')
    if patch.get("doors") is not None and not isinstance(patch["doors"], dict):
        raise Illegal('doors must be an object of door keys, e.g. {"doors": {"H:3:18": "open"}}.')
    changed: list[str] = []
    changed += _adjust_allies(state, quest, patch.get("allies") or {})
    changed += _adjust_heroes(state, quest, patch.get("heroes") or {})
    changed += _adjust_monsters(state, quest, patch.get("monsters") or {})
    changed += _adjust_top(state, quest, patch)
    log(state, f"Malakor rules: {reason.strip()}", True)
    settle(state)
    return changed


def _check_fields(fields: Any, allowed: dict[str, type], what: str, fid: str) -> None:
    """Validate field names, value types (rejecting bool for int), non-null requirements, and minimums."""
    if not isinstance(fields, dict):
        raise Illegal(f'{what} {fid} must be an object of fields, e.g. {{"hp": 3}}.')
    for k, v in fields.items():
        if k not in allowed:
            raise Illegal(f"{what} field {k!r} cannot be adjusted. Allowed: {', '.join(allowed)}.")
        want = allowed[k]
        if v is None:
            if k in REQUIRED_FIELDS:
                raise Illegal(f"{what} {fid}.{k} cannot be cleared: give a value.")
            continue
        if not isinstance(v, want) or (want is int and isinstance(v, bool)):
            raise Illegal(f"{what} {fid}.{k} must be {'a whole number' if want is int else want.__name__}, not {v!r}.")
        if k in LEAST and isinstance(v, int) and v < LEAST[k]:
            raise Illegal(f"{what} {fid}.{k} must be at least {LEAST[k]}, not {v}.")


def _apply_fields(record: Any, fields: dict[str, Any]) -> None:
    """Write checked fields into a figure record; None removes the field."""
    rd = cast(dict[str, Any], record)
    for k, v in fields.items():
        if v is None:
            rd.pop(k, None)
        else:
            rd[k] = v


def _sync_patched_hp(record: Any, fields: dict[str, Any]) -> int | None:
    """Clamp patched ``hp`` or ``body`` into ``[0, maxHp]`` and sync both keys; returns new HP or None."""
    key = "hp" if "hp" in fields else ("body" if "body" in fields else None)
    if key is None:
        return None
    raw = int(fields[key])
    top = fig_max_hp(record, raw)
    clamped = max(0, min(top, raw))
    set_fig_hp(record, clamped)
    return clamped


def _adjust_allies(state: GameState, quest: Quest, patch: dict[str, Any]) -> list[str]:
    changed = []
    for aid, fields in patch.items():
        a = (state.get("allies") or {}).get(aid)
        if a is None:
            raise Illegal(f"No ally {aid!r}. Allies appear with trigger_event (Quest 2's X).")
        _check_fields(fields, ALLY_FIELDS, "Ally", aid)
        if fields.get("escort") is not None and fields["escort"] not in state["heroes"]:
            raise Illegal(f"escort must be a hero: {', '.join(state['heroes'])}.")
        if "x" in fields or "y" in fields:
            _check_square(state, quest, fields.get("x", a["x"]), fields.get("y", a["y"]), f"ally {aid}")
        _apply_fields(a, fields)
        new_hp = _sync_patched_hp(a, fields)
        if new_hp is not None and "alive" not in fields:
            a["alive"] = new_hp > 0
        changed.append(f"{aid}: {fields}")
    return changed


def _adjust_heroes(state: GameState, quest: Quest, patch: dict[str, Any]) -> list[str]:
    valid_schools = {"Fire", "Water", "Earth", "Air"}
    changed = []
    for hid, fields in patch.items():
        h = state["heroes"].get(hid)
        if h is None:
            raise Illegal(f"No hero {hid!r}. Heroes: {', '.join(state['heroes'])}.")
        _check_fields(fields, HERO_FIELDS, "Hero", hid)
        if "x" in fields or "y" in fields:
            _check_square(state, quest, fields.get("x", h["x"]), fields.get("y", h["y"]), f"hero {hid}")
        if fields.get("talismanMode") is not None and fields["talismanMode"] not in ("accuracy", "power"):
            raise Illegal('Hero talismanMode must be "accuracy" or "power".')
        slots_patch = fields.get("slots")
        if slots_patch is not None:
            bad_slots = set(slots_patch) - set(equipment.ACTIVE_SLOTS)
            if bad_slots:
                raise Illegal(f"Unknown equipment slot(s): {', '.join(sorted(bad_slots))}. "
                              f"Allowed: {', '.join(equipment.ACTIVE_SLOTS)}.")
            for sk, sv in slots_patch.items():
                if sv is not None and not isinstance(sv, str):
                    raise Illegal(f"Hero {hid}.slots.{sk} must be a string or null, not {sv!r}.")
        schools_patch = fields.get("spellSchools")
        if schools_patch is not None:
            bad_schools = [s for s in schools_patch if not isinstance(s, str) or s not in valid_schools]
            if bad_schools:
                raise Illegal(f"Hero {hid}.spellSchools must be chosen from Fire, Water, Earth, Air (got {bad_schools!r}).")
        rest = {k: v for k, v in fields.items() if k != "slots"}
        if slots_patch is not None:
            merged_slots = dict(equipment.hero_slots(h))
            merged_slots.update(slots_patch)
            h["slots"] = cast(Any, merged_slots)
            equipment.sync_stats(hid, h)
        _apply_fields(h, rest)
        new_hp = _sync_patched_hp(h, fields)
        if new_hp is not None and "alive" not in fields:
            if new_hp <= 0 and h.get("alive"):
                fx_.fall(state, hid)
            h["alive"] = new_hp > 0
        changed.append(f"{hid}: {fields}")
    return changed


def _adjust_monsters(state: GameState, quest: Quest, patch: dict[str, Any]) -> list[str]:
    changed = []
    for mid, fields in patch.items():
        m = (state.get("monsters") or {}).get(mid)
        if m is None:
            raise Illegal(f"No monster {mid!r} on the board (use place_monster to add one).")
        if isinstance(fields, dict) and fields.get("__delete__") is True:
            del state["monsters"][mid]
            state.setdefault("dead", []).append(mid)
            changed.append(f"{mid} removed")
            continue
        _check_fields(fields, MONSTER_FIELDS, "Monster", mid)
        if "x" in fields or "y" in fields:
            _check_square(state, quest, fields.get("x", m["x"]), fields.get("y", m["y"]), f"monster {mid}")
        _apply_fields(m, fields)
        if fig_hp(m) <= 0:
            del state["monsters"][mid]
            state.setdefault("dead", []).append(mid)
            changed.append(f"{mid} destroyed")
        else:
            changed.append(f"{mid}: {fields}")
    return changed


def _adjust_top(state: GameState, quest: Quest, patch: dict[str, Any]) -> list[str]:
    """Top-level fields (TOP_FIELDS). Doors only open/close quest doors; secret doors are revealed first."""
    changed = []
    secret_doors = {d["key"] for d in quest.get("secretDoors", [])}
    quest_doors = {d["key"] for d in quest.get("doors", [])} | secret_doors
    for k in TOP_FIELDS & set(patch):
        v = patch[k]
        if k == "doors":
            for key, st in v.items():
                if key not in quest_doors or st not in ("open", "closed"):
                    raise Illegal(f'doors: {key!r} must be a door of this quest set to "open" or "closed".')
                if key in secret_doors:
                    find_secret_door(state, key)
                state.setdefault("doors", {})[key] = st
        else:
            cast(dict[str, Any], state)[k] = v
        changed.append(f"{k} set")
    return changed


def trigger_event(state: GameState, quest: Quest, letter: str, rev: int, now: int,
                  escort: str | None = None, fx: dict[str, Any] | None = None) -> dict[str, Any]:
    """Play a quest note's effects now (hqgm.rules.events)."""
    note = (quest.get("notes") or {}).get(letter)
    if not note or not (note.get("kind") == "event" or note.get("do") is not None):
        playable = [k for k, n in (quest.get("notes") or {}).items() if n.get("kind") == "event" or n.get("do") is not None]
        raise Illegal(f"Note {letter!r} is not an event. Events in this quest: {', '.join(playable) or 'none'}.")
    if escort is not None and escort not in state["heroes"]:
        raise Illegal(f"escort must be a hero: {', '.join(state['heroes'])}.")
    hero = escort or (state.get("active") if state.get("phase") == "heroes" else None)
    out = events.play(state, quest, letter, hero, fx or {"id": f"z{rev}", "ts": now}, rev, now)
    for e in out["effects"]:
        if e["do"] == "revealAll":
            out.update(revealed=e["revealed"], doorsOpened=e["doorsOpened"])
        elif e["do"] == "addAlly":
            out["ally"] = e["ally"]
    return out


def place_monster(state: GameState, quest: Quest, kind: str, at: list[int],
                  name: str | None = None, mid: str | None = None) -> Monster:
    """Put a monster on a free square, with the stats from its card."""
    if not is_monster_type(kind):
        raise Illegal(f"Unknown monster type {kind!r}. Types: {', '.join(monster_types())}.")
    if not (isinstance(at, (list, tuple)) and len(at) == 2):
        raise Illegal('"at" must be [x, y].')
    x, y = int(at[0]), int(at[1])
    _check_square(state, quest, x, y, "place_monster")
    if cell_key(x, y) in occupied(state):
        raise Illegal(f"{x},{y} is taken by another figure.")
    used = set(state.get("monsters") or {}) | set(state.get("dead") or []) | {m["id"] for m in quest.get("monsters", [])}
    if mid is None:
        n = 1
        while f"wm{n}" in used:
            n += 1
        mid = f"wm{n}"
    elif mid in used:
        raise Illegal(f"Monster id {mid!r} is already used.")
    m = new_monster(kind, mid, x, y, name)
    state.setdefault("monsters", {})[mid] = m
    state.setdefault("seenM", []).append(mid)
    log(state, f"{monster_name(m)} appears!", True)
    return m

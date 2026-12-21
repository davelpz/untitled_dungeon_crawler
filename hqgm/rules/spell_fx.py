"""Shared spell utilities: set-in-play validation, card reveal, board animation events, and log ordering.

Used by both :mod:`hqgm.rules.spells` (hero elemental spells) and :mod:`hqgm.rules.dread_spells`
(Malakor's Dread spells).
"""

from __future__ import annotations

from collections.abc import Iterable
from itertools import takewhile
from typing import Any

from .. import cards
from ..board import cell_key
from . import Illegal
from .figures import fig_hp, mref
from .reveal import explored, log
from .schema import GameState


def in_play_check(spell: str, deck: str, set_ids: Iterable[str] | None) -> None:
    """Refuse a spell whose card is not in the game sets being played (issue #155).

    ``set_ids`` is the campaign's enabled sets (hqgm.sets.enabled); None skips the check so unit tests
    can exercise expansion spells directly.
    """
    card = cards.find(spell, deck)
    if set_ids is None or card is None:
        return
    ids = list(set_ids)
    if cards.in_play(card, ids):
        return
    have = [c["name"] for c in cards.all_cards().get(deck, []) if cards.in_play(c, ids)]
    kind = "Dread spells" if deck == "dreadSpells" else "Spells"
    raise Illegal(f"{card['name']} (a {card.get('year')} card) is not in the game sets this campaign plays. "
                  f"{kind} in play: {', '.join(dict.fromkeys(have))}.")


def reveal_card(state: GameState, rev: int, now: int, card: str, deck: str,
                hero: str | None, caption: str) -> None:
    """Write ``game/state.reveal`` so every board flips the cast spell card."""
    state["reveal"] = {"id": f"r{rev}", "card": card, "deck": deck, "hero": hero, "caption": caption, "ts": now}


def figure_ref(state: GameState, fig_id: str | None) -> dict[str, Any] | None:
    """A hero or monster as the board's fx events name it, with its HP and life now; None if not on the board."""
    h = (state.get("heroes") or {}).get(fig_id or "")
    if h is not None and h.get("x") is not None:
        hp = fig_hp(h)
        return {"k": "h", "id": fig_id, "x": h["x"], "y": h["y"], "hp": hp, "body": hp, "alive": bool(h.get("alive"))}
    m = (state.get("monsters") or {}).get(fig_id or "")
    if m is not None:
        hp = fig_hp(m)
        return {**mref(m), "hp": hp, "body": hp, "alive": True}
    return None


def left_standing(state: GameState, tgt: dict[str, Any]) -> dict[str, Any]:
    """What became of a figure (``tgt``: as it stood before the spell): ``kill`` for a monster or ``fell``
    for a hero, and the HP it has ``left``."""
    now = figure_ref(state, tgt["id"])
    if tgt["k"] == "m":
        return {"kill": now is None, "left": now["hp"] if now else 0}
    return {"fell": tgt["alive"] and not (now or {}).get("alive"), "left": (now or {}).get("hp")}


def spell_event(state: GameState, spell: str, fx_name: str, src: dict[str, Any], tgt: dict[str, Any],
                result: dict[str, Any], line: str) -> dict[str, Any]:
    """The fx event for a cast spell, from caster and target snapshots (``src``, ``tgt``), the handler's
    ``result``, and the "casts" log line."""
    keep = ("k", "id", "t", "name", "x", "y")
    ev: dict[str, Any] = {"type": "spell", "spell": spell, "fx": fx_name, "line": line,
                          "a": {k: src[k] for k in keep if k in src}, "d": {k: tgt[k] for k in keep if k in tgt}}
    for k in ("damage", "healed", "resist", "d20", "accuracy", "hitTotal", "evasion", "crit", "hit", "d6", "rawDamage", "armor"):
        if k in result:
            ev["dmg" if k == "damage" else k] = result[k]
    if "asleep" in result or "brokenAtOnce" in result:
        ev["took"] = bool(result.get("asleep", not result.get("brokenAtOnce")))
    if "held" in result:
        ev["took"] = bool(result["held"])
    if "destroyed" in result:
        ev["item"] = result["destroyed"]
    if all(isinstance(v, int) for v in result.get("roll") or ["no"]):
        ev["roll"] = result["roll"]
    ev |= left_standing(state, tgt)
    shown = state.get("dice")
    if (ev.get("resist") or ev.get("roll")) and shown is not None:
        shown["fx"] = True
    return ev


def area_event(state: GameState, spell: str, fx_name: str, src: dict[str, Any], stood: dict[str, dict[str, Any]],
               result: dict[str, Any], line: str) -> dict[str, Any]:
    """The fx event of an area/line spell (Fireball, Firestorm, Cloud of Dread, Lightning Bolt)."""
    keep = ("k", "id", "t", "name", "x", "y")
    hits = []
    for v in result["victims"]:
        tgt = stood[v.get("hero") or v["monster"]]
        hit = {"d": {k: tgt[k] for k in keep if k in tgt}, "dmg": v.get("damage", 0)} | left_standing(state, tgt)
        if "brokenAtOnce" in v:
            hit["took"] = not v["brokenAtOnce"]
        for k in ("resist", "d20", "accuracy", "hitTotal", "evasion", "crit", "hit", "d6", "rawDamage", "armor"):
            if k in v:
                hit[k] = v[k]
        hits.append(hit)
    ev: dict[str, Any] = {"type": "spell", "spell": spell, "fx": fx_name, "line": line,
                          "a": {k: src[k] for k in keep if k in src}, "hits": hits}
    if "at" in result:
        ev["at"] = result["at"]
    if "path" in result:
        known = explored(state)
        ev["path"] = list(takewhile(lambda sq: known is None or cell_key(*sq) in known, result["path"]))
    if "area" in result:
        known = explored(state)
        ev["area"] = [sq for sq in result["area"] if known is None or cell_key(*sq) in known]
    return ev


def smoke_event(state: GameState, spell: str, fx_name: str, src: dict[str, Any], result: dict[str, Any],
                line: str) -> dict[str, Any]:
    """The fx event of a summoning or Escape (never includes Escape's private destination)."""
    ev: dict[str, Any] = {"type": "spell", "spell": spell, "fx": fx_name, "line": line,
                          "a": {k: src[k] for k in ("k", "id", "t", "name", "x", "y") if k in src}}
    if "placed" in result:
        ev |= {"placed": [mref(state["monsters"][mid]) for mid in result["placed"]], "roll": result["roll"]}
        shown = state.get("dice")
        if shown is not None:
            shown["fx"] = True
    return ev


def log_mark(state: GameState) -> dict[str, Any] | None:
    """The last log entry before a spell's handler runs (see :func:`log_before`)."""
    entries = state.get("log") or []
    return entries[-1] if entries else None


def log_before(state: GameState, mark: dict[str, Any] | None, msg: str, quiet: bool = False) -> None:
    """Log ``msg`` (the "casts" line) just after ``mark``, so it comes before lines logged by the handler."""
    log(state, msg, quiet)
    entries = state["log"]
    at = next((i for i in range(len(entries) - 2, -1, -1) if entries[i] is mark), None) if mark is not None else -1
    if at is None:
        return
    entries.insert(at + 1, entries.pop())

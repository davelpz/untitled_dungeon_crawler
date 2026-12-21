"""Read-only GM views of the game: ``situation``, ``monster_options``, ``next_step``, and automation flags.

Pure queries over ``state`` and ``quest`` (nothing is mutated here). Re-exported by :mod:`hqgm.rules.zargon`.
"""

from __future__ import annotations

from typing import Any, cast

from ..roster import monster_name
from . import Illegal
from .allies import summary_lines
from .ask import answers_questions, waiting_question
from .ending import ends_alone
from .figures import (
    The,
    blocked_squares,
    fig_hp,
    fig_max_hp,
    full_label,
    hero_name,
    in_pit,
    label,
    room_note,
    the,
)
from .movement import attack_options, doorway_squares, monster_move_speed, monster_reach
from .options import death_saves
from .schema import GameState, Monster, Quest


def skips(state: GameState, m: Monster) -> bool:
    """``skipRound`` equal to the current round means the monster does nothing."""
    return m.get("skipRound") is not None and m.get("skipRound") == state.get("round")


def monster_action_budget(state: GameState, m: Monster) -> int:
    """How many Actions monster ``m`` has this GM turn (GDD section 3.2: 2 normally, -1 per stagger)."""
    if skips(state, m) or m.get("statue") == "asleep":
        return 0
    return max(0, 2 - int(m.get("actionsPenalty") or 0))


def spells_left(state: GameState, mid: str) -> list[str]:
    """The Dread spells a quest monster with its own spell list can still cast this quest."""
    m = (state.get("monsters") or {}).get(mid) or {}
    used = (state.get("dreadUsed") or {}).get(mid) or []
    return [s for s, n in (m.get("spells") or {}).items() if used.count(s) < int(n)]


def _monster_note(quest: Quest, mid: str) -> dict[str, Any] | None:
    """The quest note about one monster (kind "monster", e.g. Quest 8's B for Balur), for the GM only."""
    for letter, n in (quest.get("notes") or {}).items():
        if n.get("kind") == "monster" and n.get("monster") == mid:
            return {"letter": letter, "text": n.get("text")}
    return None


def _note_here(state: GameState, quest: Quest, x: int, y: int) -> dict[str, Any] | None:
    """The quest note whose letter is in the same room as (x, y), for resolving a search."""
    letter, n = room_note(quest, x, y)
    if not letter or not n:
        return None
    return {"letter": letter, "kind": n.get("kind"), "text": n.get("text"),
            "taken": letter in (state.get("notesTaken") or [])}


def _monster_tactics(state: GameState, quest: Quest, mid: str, m: Monster,
                     blockers: set[str] | None = None) -> tuple[int, int, dict[str, int], list[dict[str, Any]]]:
    """Compute ``(speed, budget, reach, legal_attacks)`` for monster ``mid`` (shared by views and options)."""
    speed = monster_move_speed(m)
    budget = monster_action_budget(state, m)
    reach = monster_reach(state, quest, mid, blockers)
    attacks = attack_options(state, quest, mid, reach)
    if budget == 1:
        attacks = [o for o in attacks if o["steps"] == 0]
    elif budget == 0:
        attacks = []
    return speed, budget, reach, attacks


def monster_options(state: GameState, quest: Quest, mid: str) -> dict[str, Any]:
    """One monster's reachable squares, attack options, and doorways to hold."""
    m = (state.get("monsters") or {}).get(mid)
    if not m:
        on_board = ", ".join(state.get("monsters") or {}) or "none"
        raise Illegal(f"No monster {mid!r} on the board. Monsters on the board: {on_board}.")
    speed, budget, reach, attacks = _monster_tactics(state, quest, mid, m)
    squares = sorted(([int(k.split(",")[0]), int(k.split(",")[1]), d] for k, d in reach.items()),
                     key=lambda t: (t[2], t[0], t[1]))
    return {
        "monster": mid, "name": monster_name(m), "at": [m["x"], m["y"]],
        "movement": speed, "move": speed, "actions": budget,
        "skipsThisTurn": budget == 0,
        "attacks": attacks,
        "doorways": doorway_squares(state, reach),
        "reachable": [[x, y, d] for x, y, d in squares],
    }


def situation(state: GameState, quest: Quest) -> dict[str, Any]:
    """Compact picture of the game for the GM: heroes, monsters with attack reach, open requests, and summary."""
    heroes = [_hero_view(state, hid) for hid in state.get("order", [])]
    blockers = blocked_squares(state, quest)
    monsters = [_monster_view(state, quest, mid, blockers) for mid in (state.get("monsters") or {})]
    requests = [_request_view(state, quest, r) for r in state.get("requests") or []]
    known_traps = list((state.get("traps") or {}).values())
    nxt = next_step(state)
    lines = _summary(state, heroes, monsters, requests, known_traps, nxt)
    return {
        "summary": "\n".join(lines),
        "next": nxt,
        "quest": {"id": quest.get("id"), "name": quest.get("name"), "goal": quest.get("goal"),
                  "wandering": quest.get("wandering")},
        "rev": state.get("rev"),
        "round": state.get("round"), "phase": state.get("phase"), "active": state.get("active"),
        "zargonDone": state.get("zargonDone"), "heroes": heroes, "monsters": monsters,
        "pending": state.get("pending") or [], "requests": requests, "dead": state.get("dead") or [],
        "traps": known_traps, "allies": list((state.get("allies") or {}).values()),
    }


_HERO_EXTRAS = ("slots", "cooldowns", "effects", "carrying", "mineGold")


def _hero_view(state: GameState, hid: str) -> dict[str, Any]:
    """One hero for situation: position, GDD v1.4 attributes, and active state."""
    h = state["heroes"][hid]
    hp, max_hp = fig_hp(h), fig_max_hp(h)
    e: dict[str, Any] = {
        "id": hid, "at": [h["x"], h["y"]], "hp": hp, "maxHp": max_hp,
        "movement": int(h.get("movement") or 6), "accuracy": int(h.get("accuracy") or 0),
        "power": int(h.get("power") or 1), "evasion": int(h.get("evasion") or 10),
        "armor": int(h.get("armor") or 0), "alive": h.get("alive", True), "gold": h.get("gold", 0),
    }
    if h.get("escaped"):
        e["escaped"] = True
    if hero_name(hid, state):
        e["name"] = hero_name(hid, state)
    hd = cast(dict[str, Any], h)
    e.update({k: hd[k] for k in _HERO_EXTRAS if hd.get(k)})
    if h.get("alive", True) and in_pit(state, h["x"], h["y"]):
        e["inPit"] = True
    items = (state.get("items") or {}).get(hid)
    if items:
        e["items"] = items
    return e


def _monster_view(state: GameState, quest: Quest, mid: str, blockers: set[str]) -> dict[str, Any]:
    """One monster for situation: its GDD v1.4 stats, action budget, and whom it can attack."""
    m = state["monsters"][mid]
    hp, max_hp = fig_hp(m), fig_max_hp(m)
    speed, budget, _reach, atk_opts = _monster_tactics(state, quest, mid, m, blockers)
    e: dict[str, Any] = {
        "id": mid, "name": monster_name(m), "t": m["t"], "at": [m["x"], m["y"]],
        "hp": hp, "maxHp": max_hp, "movement": speed, "actions": budget,
        "accuracy": int(m.get("accuracy") or 0), "power": int(m.get("power") or 1),
        "evasion": int(m.get("evasion") or 10), "armor": int(m.get("armor") or 0),
        "canAttack": [{"hero": o["hero"], "from": o["from"], "steps": o["steps"]} for o in atk_opts],
    }
    if budget == 0:
        e["skipsThisTurn"] = True
    if m.get("actionsPenalty"):
        e["staggered"] = True
    if m.get("effects"):
        e["effects"] = m["effects"]
    if (state.get("dreadUsed") or {}).get(mid):
        e["dreadUsed"] = state["dreadUsed"][mid]
    left = spells_left(state, mid)
    if left:
        e["spellsLeft"] = left
    if m.get("immune"):
        e["immune"] = list(m["immune"])
    note = _monster_note(quest, mid)
    if note:
        e["questNote"] = note
    if in_pit(state, m["x"], m["y"]):
        e["inPit"] = True
    return e


def _request_view(state: GameState, quest: Quest, r: Any) -> dict[str, Any]:
    """One open request for situation, with the quest note of the room it was made in (if any)."""
    e = dict(r)
    note = _note_here(state, quest, r["x"], r["y"])
    if note:
        e["questNote"] = note
    return e


def _hero_line(state: GameState, hv: dict[str, Any]) -> str:
    return (f"{full_label(hv['id'], state)} at {hv['at'][0]},{hv['at'][1]}: HP {hv['hp']}/{hv['maxHp']}, "
            f"Eva {hv['evasion']}, Arm {hv['armor']}"
            + ("" if hv["alive"] else " (escaped: off the board, not fallen)" if hv.get("escaped") else " (fallen)")
            + (" IN A PIT" if hv.get("inPit") else "")
            + (f" [{', '.join(x['src'] + ' (' + x['kind'] + ')' for x in hv['effects'])}]" if hv.get("effects") else ""))


def _monster_line(state: GameState, mv: dict[str, Any]) -> str:
    opts = "; ".join(f"can attack {o['hero'] if o.get('ally') else label(o['hero'], state)} "
                     f"from {o['from'][0]},{o['from'][1]} ({o['steps']} steps)" for o in mv["canAttack"])
    stagger = " STAGGERED (1 Action)" if mv.get("staggered") else ""
    return (f"{mv['name']} ({mv['id']}) at {mv['at'][0]},{mv['at'][1]}: HP {mv['hp']}/{mv['maxHp']}, "
            f"Move {mv['movement']}, Acc +{mv['accuracy']}, Power {mv['power']}d6, Eva {mv['evasion']}, Arm {mv['armor']}"
            + (" SKIPS THIS TURN" if mv.get("skipsThisTurn") else stagger)
            + (f". {opts}" if opts else ". No hero in reach.")
            + (f" Dread spells left: {', '.join(mv['spellsLeft'])} (cast_spell before zargon_turn)."
               if mv.get("spellsLeft") else "")
            + (f" Quest note {mv['questNote']['letter']}: {mv['questNote']['text']}" if mv.get("questNote") else ""))


def _summary(state: GameState, heroes: list[dict[str, Any]], monsters: list[dict[str, Any]],
             requests: list[dict[str, Any]], known_traps: list[Any], nxt: dict[str, Any]) -> list[str]:
    """Plain-text summary lines for ``situation``, ending with the next step."""
    lines = [f"Round {state.get('round')}, phase {state.get('phase')}"
             + (f", {label(state['active'], state)}'s turn" if state.get("active") else "")
             + (", Malakor's turn already done" if state.get("phase") == "zargon" and state.get("zargonDone") else "")]
    lines += [_hero_line(state, hv) for hv in heroes]
    lines += [_monster_line(state, mv) for mv in monsters]
    lines += summary_lines(state)
    if known_traps:
        lines.append("Traps the heroes know: " + "; ".join(
            f"{t['kind']} at {t['x']},{t['y']}" + (" (sprung)" if t.get("sprung") else "") for t in known_traps))
    if state.get("pending"):
        lines.append(f"{len(state['pending'])} defense(s) waiting on the board.")
    for r in requests:
        qn = r.get("questNote")
        lines.append(f"Open request: {label(r['hero'], state)} {r['kind']} at {r['x']},{r['y']}"
                     + (f" (quest note {qn['letter']}{', already taken' if qn['taken'] else ''})" if qn else ""))
    for d in death_saves(state):
        lines.append(f"{The(d['hero'], state)} is at the moment of death: the board asks the players whether to save "
                     f"them ({'; '.join(c['label'] for c in d['choices'])}) or let them fall. Wait for their choice.")
    lines.append(f"Next: {nxt['do']} ({nxt['why']})")
    return lines


REQUEST_WORDS = {"treasure": "treasure search", "secret": "secret door search", "traps": "trap search",
                 "traps_and_secrets": "traps & secret doors search",
                 "spell": "spell", "other": "question", "ruling": "search that needs your ruling"}


def next_step(state: GameState) -> dict[str, str]:
    """What Malakor should do now, for the player command "go"."""
    saving = death_saves(state)
    if saving:
        return {"do": "wait", "why": f"the players decide whether to save {the(saving[0]['hero'], state)}"}
    over = state.get("questOver")
    if over and ends_alone(state):
        return {"do": "wait", "auto": "end_quest", "outcome": over["outcome"],
                "why": f"the server ends the quest by itself in a moment ({over['why']})"}
    if over and state.get("phase") != "armory":
        return {"do": "end_quest", "outcome": over["outcome"], "why": over["why"]}
    if waiting_question(state):
        return {"do": "wait", "auto": "answer", "why": "the server has Malakor answer a question by itself in a moment"}
    skip = state.get("phase") == "zargon" and state.get("autoZargon")
    open_ = [r for r in state.get("requests") or [] if not (skip and r["kind"] == "other")]
    if open_:
        r = open_[0]
        return {"do": "resolve", "why": f"{the(r['hero'], state)}'s {REQUEST_WORDS.get(r['kind'], r['kind'])} is waiting"}
    phase = state.get("phase")
    if phase == "armory":
        return {"do": "wait", "why": "between quests: the players shop at the armory and start the next quest from "
                                    "the board's quest book (load_quest only if they ask you to)"}
    if state.get("pending"):
        return {"do": "wait", "why": "the players roll Defend on the board first"}
    if phase == "zargon":
        if state.get("zargonDone"):
            return {"do": "wait", "why": "Malakor's turn is done; the next round starts on the board"}
        if state.get("autoZargon"):
            return {"do": "wait", "auto": "zargon_turn",
                    "why": 'the server plays the monsters by itself in a moment (Settings, Who plays Malakor: "The table")'}
        return {"do": "zargon_turn", "why": "it is Malakor's turn"}
    active = state.get("active")
    return {"do": "wait", "why": f"it is {the(active, state)}'s turn" if active else "nothing to do yet"}


def does_alone(state: GameState) -> str | None:
    """What the server should do for Malakor by itself now, or None."""
    if not state.get("autoZargon") and state.get("ending") is None:
        return None
    return next_step(state).get("auto")


def board_notes(state: GameState) -> dict[str, bool]:
    """For the board's texts: whether the server plays monsters or answers questions automatically."""
    return {"zargonPlays": plays_alone(state), "zargonAnswers": answers_questions(state)}


def plays_alone(state: GameState) -> bool:
    """Is it Malakor's turn and the server's to play automatically?"""
    return bool(state.get("autoZargon")) and next_step(state).get("auto") == "zargon_turn"

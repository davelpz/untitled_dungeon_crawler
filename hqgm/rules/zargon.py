"""Zargon's side of the rules: what Claude needs to see, and the checked actions Claude takes (M5).

* :func:`situation`: a compact picture of the game for Claude (heroes, revealed monsters, defenses and
  requests waiting) plus, per monster, whom it can attack this turn and from where. Includes private
  facts the players do not see (which quest note is in the searcher's room), because Claude is the GM.
* :func:`monster_options`: one monster's reachable squares, attack squares and doorways to hold.
* :func:`zargon_turn`: a whole Zargon turn in one call. Every move and attack is checked in order
  against the board as it is after the earlier monsters moved; if any is illegal, nothing is applied.
* :func:`begin_turn` and :class:`TurnInPlay`: the same turn one action at a time, for the built-in Zargon
  (hqgm.rules.tactics), who decides each monster after seeing what the one before did.
* :func:`narrate`: a log line, optionally a parchment ``note`` or a card ``reveal``.
* :func:`gm_adjust`: the escape hatch for rulings: a checked partial update of heroes, monsters and a few
  flags, logged with Claude's reason.
* :func:`place_monster`: put a monster on the board (wandering monster, summons).

Pure functions over ``state`` (mutated in place where an action changes it) and ``quest``. Dice come from
hqgm.dice. ``fx`` = {"id", "ts"} and ``now`` (epoch ms) are passed in by the caller.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, cast

from ..board import cell_key, in_bounds, reg
from ..roster import is_monster_type, monster_name, monster_types, new_monster
from . import Illegal, combat, events
from . import effects as fx_
from .allies import summary_lines
from .allies import target as ally_target
from .ask import answers_questions, waiting_question
from .ending import ends_alone
from .figures import The, blocked_squares, full_label, hero_name, in_pit, label, mref, occupied, the
from .geometry import can_melee
from .movement import attack_options, doorway_squares, monster_move_speed, monster_reach, monster_route
from .options import death_saves
from .reveal import explored, find_secret_door, log, speak
from .schema import GameState, Monster, Quest
from .spells import cast_dread_spell, log_before
from .turns import settle


def _skips(state: GameState, m: Monster) -> bool:
    """``skipRound`` equal to the current round means the monster does nothing."""
    return m.get("skipRound") is not None and m.get("skipRound") == state.get("round")


def monster_action_budget(state: GameState, m: Monster) -> int:
    """How many Actions monster ``m`` has this GM turn (GDD section 3.2: 2 normally, -1 per stagger)."""
    if _skips(state, m) or m.get("statue") == "asleep":
        return 0
    return max(0, 2 - int(m.get("actionsPenalty") or 0))


# ----- looking -----

def spells_left(state: GameState, mid: str) -> list[str]:
    """The Dread spells a quest monster with its own spell list can still cast this quest (each as often as its
    list says, less what ``dreadUsed`` holds). Empty for a monster without a list."""
    m = (state.get("monsters") or {}).get(mid) or {}
    used = (state.get("dreadUsed") or {}).get(mid) or []
    return [s for s, n in (m.get("spells") or {}).items() if used.count(s) < int(n)]


def _monster_note(quest: Quest, mid: str) -> dict[str, Any] | None:
    """The quest note about one monster (kind "monster", e.g. Quest 8's B for Balur), for Claude only."""
    for letter, n in (quest.get("notes") or {}).items():
        if n.get("kind") == "monster" and n.get("monster") == mid:
            return {"letter": letter, "text": n.get("text")}
    return None


def _note_here(state: GameState, quest: Quest, x: int, y: int) -> dict[str, Any] | None:
    """The quest note whose letter is in the same room as (x, y), for resolving a search."""
    room = reg(x, y)
    if not room:
        return None
    for letter, (lx, ly) in (quest.get("letters") or {}).items():
        if reg(lx, ly) == room and letter in (quest.get("notes") or {}):
            n = quest["notes"][letter]
            return {"letter": letter, "kind": n.get("kind"), "text": n.get("text"),
                    "taken": letter in (state.get("notesTaken") or [])}
    return None


def monster_options(state: GameState, quest: Quest, mid: str) -> dict[str, Any]:
    m = (state.get("monsters") or {}).get(mid)
    if not m:
        on_board = ", ".join(state.get("monsters") or {}) or "none"
        raise Illegal(f"No monster {mid!r} on the board. Monsters on the board: {on_board}.")
    speed = monster_move_speed(m)
    budget = monster_action_budget(state, m)
    reach = monster_reach(state, quest, mid)
    squares = sorted(([int(k.split(',')[0]), int(k.split(',')[1]), d] for k, d in reach.items()),
                     key=lambda t: (t[2], t[0], t[1]))
    attacks = attack_options(state, quest, mid, reach)
    if budget == 1:
        attacks = [o for o in attacks if o["steps"] == 0]
    elif budget == 0:
        attacks = []
    return {
        "monster": mid, "name": monster_name(m), "at": [m["x"], m["y"]],
        "movement": speed, "move": speed, "actions": budget,
        "skipsThisTurn": budget == 0,
        "attacks": attacks,
        "doorways": doorway_squares(state, reach),
        "reachable": [[x, y, d] for x, y, d in squares],
    }


def situation(state: GameState, quest: Quest) -> dict[str, Any]:
    """Everything Claude needs for a ZT or a resolve, without the full state blob.

    One builder per section (issue #128: this was one function with 55 branches): the heroes, the monsters with
    whom each can attack, the open requests with the quest note of their room, and the summary lines Claude reads
    first, which end with the next step."""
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
        # rev: what a tool's expect_rev compares with, to retry safely after a call whose reply was lost (#118).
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
    hp = int(h["hp"]) if "hp" in h else int(h.get("body") or 0)
    max_hp = int(h["maxHp"]) if "maxHp" in h else int(h.get("maxBody") or hp)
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


def _monster_view(state: GameState, quest: Quest, mid: str, blockers: Any) -> dict[str, Any]:
    """One monster for situation: its GDD v1.4 stats, actions budget, and whom it can attack."""
    m = state["monsters"][mid]
    hp = int(m["hp"]) if "hp" in m else int(m.get("body") or 0)
    max_hp = int(m["maxHp"]) if "maxHp" in m else int(m.get("maxBody") or hp)
    speed = monster_move_speed(m)
    budget = monster_action_budget(state, m)
    reach = monster_reach(state, quest, mid, blockers)
    atk_opts = attack_options(state, quest, mid, reach)
    if budget == 1:
        atk_opts = [o for o in atk_opts if o["steps"] == 0]
    elif budget == 0:
        atk_opts = []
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
    """The lines situation's ``summary`` is made of, in the order Claude reads them; the last is the next step."""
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
    """What Zargon should do now, for the player command "go" (one word instead of ZT and resolve): ``do`` is
    "resolve" (a request is open: a search, a trap check, a question), "zargon_turn" (Zargon's phase and the
    monsters have not moved yet), "end_quest" (the quest is won or lost, hqgm.rules.ending; with ``outcome``)
    or "wait" (nothing for Zargon: a hero's turn, defenses to roll on the board,
    between quests), with ``why`` in a few words for the players. Requests come first: they arise during a
    hero's turn, and that hero waits on them."""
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
    # A question nobody could answer keeps nobody waiting when the server plays the monsters (it stays open for "go").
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
            # ``auto`` names what the server is about to do by itself (plays_alone); for Claude it is a "wait".
            return {"do": "wait", "auto": "zargon_turn",
                    "why": 'the server plays the monsters by itself in a moment (Settings, Who plays Malakor: "The table")'}
        return {"do": "zargon_turn", "why": "it is Malakor's turn"}
    active = state.get("active")
    return {"do": "wait", "why": f"it is {the(active, state)}'s turn" if active else "nothing to do yet"}


def does_alone(state: GameState) -> str | None:
    """What the server should do for Zargon by itself now: "zargon_turn", "end_quest" (the players pressed End the
    quest, or it ends by itself: hqgm.rules.ending.ends_alone), "answer" (a question) or None. hqgm.auto_zargon does
    it. An old save may lack parts, so a state that cannot have anything to do is not looked into."""
    if not state.get("autoZargon") and state.get("ending") is None:
        return None
    return next_step(state).get("auto")


def board_notes(state: GameState) -> dict[str, bool]:
    """For the board's texts: whether the server plays the monsters in a moment, and whether a question is answered
    here or waits for "go" in Claude."""
    return {"zargonPlays": plays_alone(state), "zargonAnswers": answers_questions(state)}


def plays_alone(state: GameState) -> bool:
    """Is it Zargon's turn and the server's to play (the campaign's setting "Zargon plays by himself",
    ``autoZargon``)? hqgm.auto_zargon then plays it, and the board says so instead of asking for "go".
    The setting is read first: with it off, nothing else about the state matters (a very old save may lack parts)."""
    return bool(state.get("autoZargon")) and next_step(state).get("auto") == "zargon_turn"


# ----- acting -----

def zargon_turn(state: GameState, quest: Quest, actions: list[dict[str, Any]],
                narration: str, fx: dict[str, Any], set_ids: list[str] | None = None) -> dict[str, Any]:
    """Run Zargon's whole turn. ``actions`` = [{"monster", "to"?: [x, y], "attack"?: hero}], in order.

    Monsters not listed stay put and do not attack. Raises Illegal (naming the action) on the first
    illegal step; the caller then keeps the old state, so nothing is applied.
    Returns a summary of what happened for Claude to narrate.
    """
    _check_turn(state)
    if not isinstance(actions, list):
        raise Illegal('actions must be a list like [{"monster": "or2", "to": [8, 9], "attack": "elf"}].')
    turn = begin_turn(state, quest, fx, set_ids)
    for a in actions:
        turn.act(a)
    return turn.finish(narration)


def _check_turn(state: GameState) -> None:
    """Refuse a Zargon turn that is not due."""
    if state.get("phase") != "zargon":
        raise Illegal(f"It is not Malakor's turn (phase is {state.get('phase')!r}). Wait until the heroes end their turns.")
    if state.get("zargonDone"):
        raise Illegal("Malakor's turn is already done this round.")


def begin_turn(state: GameState, quest: Quest, fx: dict[str, Any], set_ids: list[str] | None = None) -> TurnInPlay:
    """Start Zargon's turn: the sleeping monsters try to wake before anything moves (M6 effects). Then call
    ``act`` once per monster that does something, and ``finish``. Raises Illegal when it is not his turn.
    ``set_ids``: the campaign's game sets, for the spells cast in the turn (issue #155)."""
    _check_turn(state)
    asleep = {mid for mid, m in (state.get("monsters") or {}).items() if not fx_.monster_wakes(state, m)}
    entries = state.get("log") or []
    mark = entries[-1] if entries else None
    return TurnInPlay(state, quest, fx, blocked_squares(state, quest), asleep, set_ids=set_ids, log_mark=mark)


@dataclass
class TurnInPlay:
    """GM's turn in progress (:func:`begin_turn`): enforces 2 Actions per monster (max 1 Attack) and
    resolves d20+d6 attacks immediately against passive Evasion and Armor."""

    state: GameState
    quest: Quest
    fx: dict[str, Any]
    blockers: set[str]
    asleep: set[str]
    seen: set[str] = field(default_factory=set)
    events: list[dict[str, Any]] = field(default_factory=list)
    results: list[dict[str, Any]] = field(default_factory=list)
    last_dice: dict[str, Any] | None = None
    set_ids: list[str] | None = None
    log_mark: dict[str, Any] | None = None

    def can_act(self, mid: str) -> bool:
        m = self.state["monsters"][mid]
        return mid not in self.asleep and monster_action_budget(self.state, m) > 0

    def act(self, a: Any) -> None:
        """One monster's turn (GDD section 3.2): up to 2 Actions (1 if staggered), max 1 Attack.
        Supports Move+Attack (``to`` + ``attack``), Attack+Move (``attack`` + ``afterTo``),
        Move+Move (``to`` up to 2*movement with no attack/cast), or Move+Cast."""
        state = self.state
        n = len(self.seen) + 1
        where = f"action {n}"
        mid = a.get("monster") if isinstance(a, dict) else None
        m = (state.get("monsters") or {}).get(str(mid))
        if not m or mid is None:
            on_board = ", ".join(state.get("monsters") or {}) or "none"
            raise Illegal(f"{where}: no monster {mid!r} on the board. On the board: {on_board}.")
        if mid in self.seen:
            raise Illegal(f"{where}: {mid} already acted this turn.")
        self.seen.add(mid)
        where = f"action {n} ({monster_name(m)} {mid})"
        to, after_to, target, spell = a.get("to"), a.get("afterTo"), a.get("attack"), a.get("cast")
        budget = monster_action_budget(state, m)
        _check_may_act(state, m, mid in self.asleep, to, after_to, target, spell, budget, where)

        speed = monster_move_speed(m)
        moving_before = to is not None and list(to) != [m["x"], m["y"]]
        moving_after = after_to is not None
        actions_used = (1 if (target or spell) else 0) + (1 if moving_after else 0)
        max_before = speed * 2 if (moving_before and actions_used == 0 and budget >= 2) else speed

        steps = self.move(mid, m, to, where, max_steps=max_before) if moving_before else 0
        move_actions = 0 if steps == 0 else (2 if steps > speed else 1)
        if move_actions + actions_used > budget:
            raise Illegal(f"{where}: only has {budget} Action{'s' if budget != 1 else ''} this turn.")

        res: dict[str, Any] = {"monster": mid, "to": [m["x"], m["y"]], "steps": steps}
        if m.get("statue") == "awake" and (steps or target or spell or moving_after):
            del m["statue"]
        if spell:
            res["cast"] = self.cast(mid, spell, where)
        if target:
            res.update(self.attack(mid, m, target, where))
        if moving_after and list(after_to) != [m["x"], m["y"]]:
            after_steps = self.move(mid, m, after_to, where, max_steps=speed)
            res["afterTo"] = [m["x"], m["y"]]
            res["steps"] = steps + after_steps
        self.results.append(res)

    def move(self, mid: str, m: Monster, to: Any, where: str, *, max_steps: int | None = None) -> int:
        """Move ``m`` to ``to`` within ``max_steps`` (default: 1 Move action). Returns squares moved."""
        state, quest = self.state, self.quest
        if not (isinstance(to, (list, tuple)) and len(to) == 2):
            raise Illegal(f'{where}: "to" must be [x, y].')
        limit = monster_move_speed(m) if max_steps is None else max_steps
        reach = monster_reach(state, quest, mid, self.blockers, max_steps=limit)
        k = cell_key(int(to[0]), int(to[1]))
        if k not in reach:
            raise Illegal(f"{where}: cannot reach {to[0]},{to[1]} within {limit} squares (walls, closed doors, "
                          f"furniture and figures block). Call monster_options('{mid}') for reachable squares.")
        route = monster_route(state, quest, mid, (int(to[0]), int(to[1])), self.blockers, max_steps=limit)
        known = explored(state)
        move_ev: dict[str, Any] = {"type": "move", "a": mref(m)}
        if route and (known is None or all(cell_key(x, y) in known for x, y in route)):
            move_ev["path"] = route
        m["x"], m["y"] = int(to[0]), int(to[1])
        move_ev["to"] = [m["x"], m["y"]]
        self.events.append(move_ev)
        return reach[k]

    def cast(self, mid: str, spell: Any, where: str) -> dict[str, Any]:
        if not isinstance(spell, dict) or not spell.get("spell"):
            raise Illegal(f'{where}: "cast" must be like {{"spell": "Fear", "target": "elf"}}.')
        out = cast_dread_spell(self.state, self.quest, mid, spell["spell"], spell.get("target"), self.fx,
                               direction=spell.get("direction"), adjacent_casters=int(spell.get("adjacent_casters") or 0),
                               item=spell.get("item"), in_turn=True, set_ids=self.set_ids)
        if out.get("needs_ruling"):
            raise Illegal(f"{where}: {out['needs_ruling']}")
        if out.get("questMonsters") is not None:
            raise Illegal(f"{where}: cast Escape with cast_spell, not inside zargon_turn.")
        ev = out.pop("fxEvent", None)
        if ev:
            self.events.append(ev)
        return out

    def attack(self, mid: str, m: Monster, target: str, where: str) -> dict[str, Any]:
        """``m`` attacks an adjacent hero or ally immediately (d20+d6 vs passive Evasion & Armor)."""
        state = self.state
        ally = ally_target(state, target)
        h = state["heroes"].get(target) or ally
        if not h:
            raise Illegal(f"{where}: no hero or ally {target!r}.")
        if not h.get("alive", True):
            raise Illegal(f"{where}: {h['name'] if ally else the(target, state)} has already fallen.")
        if not ally and (why := fx_.stone_block(state, target)):
            raise Illegal(f"{where}: {why} Attack someone else or leave the attack out.")
        if not can_melee(state.get("doors") or {}, m["x"], m["y"], h["x"], h["y"]):
            raise Illegal(f"{where}: {h['name'] if ally else the(target, state)} at {h['x']},{h['y']} is not next to "
                          f"{m['x']},{m['y']} (or a wall or closed door is between them).")
        res, ev, _line = combat.resolve_monster_attack(state, mid, target, is_ally=bool(ally))
        self.events.append(ev)
        self.last_dice = {
            "label": f"{monster_name(m)} attacks",
            "d20": res["d20"], "accuracy": res["accuracy"], "hitTotal": res["hitTotal"],
            "evasion": res["evasion"], "crit": res["crit"], "hit": res["hit"],
            "d6": res["d6"], "dmg": res["damage"],
        }
        return res

    def finish(self, narration: str) -> dict[str, Any]:
        """Finish the GM turn: clear 1-turn monster debuffs (Tempest, Shield Bash, Frost Dart), log narration,
        and advance to the next round (unless a hero at 0 HP is choosing a death save)."""
        state, fx = self.state, self.fx
        for m in (state.get("monsters") or {}).values():
            if _skips(state, m):
                del m["skipRound"]
            m.pop("actionsPenalty", None)
            m.pop("movePenalty", None)
        if narration:
            log_before(state, self.log_mark, narration, True)
            speak(state, narration, fx["id"], fx["ts"])
        if self.events:
            state["fx"] = {"id": fx["id"], "ts": fx["ts"], "ev": self.events}
        if self.last_dice is not None:
            state["dice"] = self.last_dice
        state["zargonDone"] = True
        next_round = False if death_saves(state) else settle(state)
        return {"results": self.results, "defensesWaiting": [], "nextRoundStarted": next_round}


def _check_may_act(
    state: GameState,
    m: Monster,
    asleep: bool,
    to: Any,
    after_to: Any,
    target: Any,
    spell: Any,
    budget: int,
    where: str,
) -> None:
    """Validate monster action legality: max 1 Attack, no Attack+Cast, obey stagger/sleep/statue."""
    moves = bool(to and list(to) != [m["x"], m["y"]]) or bool(after_to)
    if target and spell:
        raise Illegal(f"{where}: a monster attacks or casts a spell, not both.")
    if after_to and not (target or spell):
        raise Illegal(f"{where}: afterTo is only used after an attack or spell (use to for Move + Move).")
    if budget <= 0 and (moves or target or spell):
        raise Illegal(f"{where}: has no Actions left this turn (asleep, statue, or skips turn).")
    if asleep and (moves or target):
        raise Illegal(f"{where}: it is asleep and cannot move or attack; leave it out.")
    if m.get("statue") == "asleep" and (moves or target or spell):
        raise Illegal(f"{where}: it is still a stone statue and cannot act until the quest wakes it; leave it out.")
    if target and m.get("castRound") == state.get("round"):
        raise Illegal(f"{where}: it cast a Dread spell this turn instead of attacking (it may still move).")
    if budget == 1 and moves and (target or spell):
        raise Illegal(f"{where}: is staggered and only has 1 Action this turn (may Move or Attack, not both).")


def _card_deck(cards: dict[str, Any], name: str, deck: str | None) -> str:
    decks = [deck] if deck else [d for d, items in cards.items() if isinstance(items, list)]
    for d in decks:
        if any(c.get("name") == name for c in cards.get(d, [])):
            return d
    raise Illegal(f"No card named {name!r}{' in ' + deck if deck else ''}. Use lookup_card to find the exact name.")


def narrate(state: GameState, text: str, rev: int, now: int, cards: dict[str, Any],
            note: dict[str, Any] | None = None, card: dict[str, Any] | None = None) -> None:
    """Log line (Zargon voice), plus optionally a parchment note and/or a card shown big on the board.

    Every key of ``note`` / ``reveal`` is written, so nothing is left over from the previous one (deep merge
    keeps old keys; see reference section 3).
    """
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


def _check_square(state: GameState, quest: Quest, x: Any, y: Any, what: str) -> None:
    if not (isinstance(x, int) and isinstance(y, int) and in_bounds(x, y)):
        raise Illegal(f"{what}: {x},{y} is not on the board.")
    if cell_key(x, y) in blocked_squares(state, quest):
        raise Illegal(f"{what}: {x},{y} is rock, a blocked square or furniture.")


def gm_adjust(state: GameState, quest: Quest, patch: dict[str, Any], reason: str) -> list[str]:
    """Apply a GM ruling. Returns what changed. Raises Illegal for unknown ids, fields or bad values.

    * ``heroes``: {id: {field: value}} with fields from HERO_FIELDS. Setting body without alive also sets
      alive (0 fells the hero, above 0 revives). Body is kept between 0 and maxBody.
    * ``monsters``: {id: {field: value}} for monsters on the board, or {id: {"__delete__": true}} to remove
      one (it is listed in ``dead``). Body 0 or less also removes it.
    * ``allies``: {id: {field: value}} with fields from ALLY_FIELDS, e.g. a new ``escort`` when the old one fell.
    * top level: won, items, itemsUsed, spellsUsed, notesTaken, requests, doors (doors only as "open" or
      "closed" for doors that exist in the quest; to open a door with its reveal use open_door instead).
    """
    if not reason or not reason.strip():
        raise Illegal("Give a reason; it goes in the log so the players see why.")
    if not isinstance(patch, dict) or not patch:
        raise Illegal('patch must be an object, e.g. {"heroes": {"elf": {"body": 5}}}.')
    unknown = set(patch) - {"heroes", "monsters", "allies"} - TOP_FIELDS
    if unknown:
        raise Illegal(f"Cannot adjust {', '.join(sorted(unknown))}. "
                      f"Allowed: heroes, monsters, allies, {', '.join(sorted(TOP_FIELDS))}.")
    for section in ("heroes", "monsters", "allies"):
        if patch.get(section) is not None and not isinstance(patch[section], dict):
            raise Illegal(f'{section} must be an object of ids, e.g. {{"{section}": {{"<id>": {{"body": 3}}}}}}.')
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
    """Every field of a gm_adjust patch must be one ``allowed`` names, with a value of its type (or None,
    which removes the field, except a field in REQUIRED_FIELDS), and a number no less than LEAST allows.
    ``what`` is "Hero", "Monster" or "Ally" for the message.

    True and False are not numbers here, although Python counts them as int: Body True was stored as is
    (issue #119)."""
    if not isinstance(fields, dict):
        raise Illegal(f'{what} {fid} must be an object of fields, e.g. {{"body": 3}}.')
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
    """Write checked fields into a hero or monster record; None removes the field."""
    rd = cast(dict[str, Any], record)       # field names from the patch, checked by _check_fields
    for k, v in fields.items():
        if v is None:
            rd.pop(k, None)
        else:
            rd[k] = v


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
        _apply_fields(a, fields)                # null removes a field, as for heroes (was stored as None)
        if "hp" in fields:
            top = int(a["maxHp"]) if "maxHp" in a else int(a.get("maxBody") or a["hp"])
            a["hp"] = max(0, min(top, a["hp"]))
            if "body" in a:
                a["body"] = a["hp"]
            if "alive" not in fields:
                a["alive"] = a["hp"] > 0
        elif "body" in fields:
            top = int(a["maxBody"]) if "maxBody" in a else int(a.get("maxHp") or a["body"])
            a["body"] = max(0, min(top, a["body"]))
            if "hp" in a:
                a["hp"] = a["body"]
            if "alive" not in fields:
                a["alive"] = a["body"] > 0
        changed.append(f"{aid}: {fields}")
    return changed


def _adjust_heroes(state: GameState, quest: Quest, patch: dict[str, Any]) -> list[str]:
    from . import equipment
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
        if "hp" in fields:
            top = int(h["maxHp"]) if "maxHp" in h else int(h.get("maxBody") or h["hp"])
            h["hp"] = max(0, min(top, h["hp"]))
            if "body" in h:
                h["body"] = h["hp"]
            if "alive" not in fields:
                if h["hp"] <= 0 and h.get("alive"):
                    fx_.fall(state, hid)
                h["alive"] = h["hp"] > 0
        elif "body" in fields:
            top = int(h["maxHp"]) if "maxHp" in h else int(h.get("maxBody") or h["body"])
            clamped = max(0, min(top, h["body"]))
            h["body"] = clamped
            h["hp"] = clamped
            if "alive" not in fields:
                if h["body"] <= 0 and h.get("alive"):
                    fx_.fall(state, hid)
                h["alive"] = h["body"] > 0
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
        mhp = int(m["hp"]) if "hp" in m else int(m.get("body") or 0)
        if mhp <= 0:
            del state["monsters"][mid]
            state.setdefault("dead", []).append(mid)
            changed.append(f"{mid} destroyed")
        else:
            changed.append(f"{mid}: {fields}")
    return changed


def _adjust_top(state: GameState, quest: Quest, patch: dict[str, Any]) -> list[str]:
    """The top-level fields (TOP_FIELDS). Doors only open or close a door the quest has; a secret door set
    this way is found first."""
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
                    find_secret_door(state, key)        # Zargon reveals a secret door by hand: still stone
                state.setdefault("doors", {})[key] = st
        else:
            cast(dict[str, Any], state)[k] = v   # one of TOP_FIELDS
        changed.append(f"{k} set")
    return changed


def trigger_event(state: GameState, quest: Quest, letter: str, rev: int, now: int,
                  escort: str | None = None, fx: dict[str, Any] | None = None) -> dict[str, Any]:
    """Play a quest note's effects now (hqgm.rules.events), for a moment the quest leaves to Zargon or to
    replay one the server did not catch. ``escort``: the hero the note concerns (default: the hero whose turn
    it is), who moves an ally it adds (Quest 2: whoever opened Sir Ragnar's cell).

    Notes with a ``when`` play by themselves after the action that makes them true (events.check)."""
    note = (quest.get("notes") or {}).get(letter)
    if not note or not (note.get("kind") == "event" or note.get("do") is not None):
        playable = [k for k, n in (quest.get("notes") or {}).items() if n.get("kind") == "event" or n.get("do") is not None]
        raise Illegal(f"Note {letter!r} is not an event. Events in this quest: {', '.join(playable) or 'none'}.")
    if escort is not None and escort not in state["heroes"]:
        raise Illegal(f"escort must be a hero: {', '.join(state['heroes'])}.")
    hero = escort or (state.get("active") if state.get("phase") == "heroes" else None)
    out = events.play(state, quest, letter, hero, fx or {"id": f"z{rev}", "ts": now}, rev, now)
    # The older result shape, which Claude's instructions and the tests read.
    for e in out["effects"]:
        if e["do"] == "revealAll":
            out.update(revealed=e["revealed"], doorsOpened=e["doorsOpened"])
        elif e["do"] == "addAlly":
            out["ally"] = e["ally"]
    return out


def place_monster(state: GameState, quest: Quest, kind: str, at: list[int],
                  name: str | None = None, mid: str | None = None) -> Monster:
    """Put a monster on a free square, with the stats from its card (quest stats if the quest has that type)."""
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

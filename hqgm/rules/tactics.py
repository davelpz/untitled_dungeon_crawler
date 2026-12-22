"""The built-in Zargon: how the monsters play a turn by themselves, without Claude (issue #105, step 1).

:func:`play_turn` plays a whole Zargon turn on ``state``. It decides for one monster at a time, looking at the
board as the earlier monsters left it, and hands each decision to the same checked turn Claude's zargon_turn uses
(hqgm.rules.zargon.TurnInPlay). So it can make no move Claude could not make, and the board animates it the same way.

The tactics are the table's default, on purpose no cleverer than that:

* a monster attacks the hero Zargon has a grudge against (``favour``) if it can reach them, otherwise the weakest
  hero in reach;
* with nobody in reach it walks towards that hero, or the nearest one, and stops on a square the heroes have
  explored, so a figure never vanishes into the fog;
* a quest monster with Dread spells (Grak, Balur, the Witch Lord) casts them in the order the quest lists them when
  a hero is in sight, flees with Escape once it is wounded or cornered, and otherwise waits for the heroes to come;
* statues still asleep, sleeping monsters and those missing a turn do nothing.

What it does not own: whether a move, attack or spell is legal and what it does (hqgm.rules.zargon, movement,
spells), or when the turn is played (hqgm.auto_zargon). Nothing here names a monster or a spell in code: what a spell
needs comes from its card in data/cards.json (``target``, ``hitsMonsters``, ``flees``).

``state`` is mutated in place; ``quest`` is only read. Dice are rolled by the rules it calls (hqgm.dice).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from typing import Any, cast

from .. import cards
from ..board import cell_key, layout_for
from . import effects as fx_
from .brief import Wish
from .figures import ORTHOGONAL, ally_squares, blocked_squares, can_see, fig_hp, fig_max_hp, hero_squares, living_allies
from .geometry import can_melee, step_edge_blocks
from .movement import attack_options, monster_move_speed, monster_reach
from .reveal import explored
from .schema import GameState, Monster, Quest
from .spells import cast_dread_spell
from .zargon import TurnInPlay, begin_turn, monster_action_budget, spells_left

FAR = 10_000        # farther than any walk on the board: a monster that cannot get to a hero


def play_turn(state: GameState, quest: Quest, fx: dict[str, Any], favour: str | None = None,
              narration: str = "", wish: Wish | None = None, set_ids: list[str] | None = None) -> dict[str, Any]:
    """Play Zargon's whole turn. ``favour``: the hero he wants hurt most (None: nobody in particular). ``wish``: the
    Dread spell he would like cast; its monster tries it first, and picks for itself when it is not worth casting.

    Returns what zargon_turn returns. When a monster cast Escape the result also holds ``questMonsters``, the
    quest map's new monster list, which the caller must store (as the cast_spell tool does). Raises Illegal when
    it is not Zargon's turn. ``set_ids``: the campaign's game sets (issue #155)."""
    turn = begin_turn(state, quest, fx, set_ids)
    quest_monsters = None
    for mid in _order(turn):
        m = (state.get("monsters") or {}).get(mid)
        if m is None or not turn.can_act(mid):       # a Firestorm earlier this turn may have burned it
            continue
        fled = _flee(turn, mid, m)
        if fled is not None:
            quest_monsters = fled
            quest = cast(Quest, {**quest, "monsters": fled})
            turn.quest = quest
            continue
        action = decide(state, quest, mid, favour, turn.blockers, wish if wish and wish.monster == mid else None)
        if action:
            turn.act(action)
    out = turn.finish(narration)
    return out if quest_monsters is None else out | {"questMonsters": quest_monsters}


def decide(state: GameState, quest: Quest, mid: str, favour: str | None = None,
           blockers: set[str] | None = None, wish: Wish | None = None) -> dict[str, Any] | None:
    """What monster ``mid`` does on its GM turn (GDD section 3.2: 2 Actions, max 1 Attack; 1 Action if staggered)."""
    m = state["monsters"][mid]
    budget = monster_action_budget(state, m)
    if budget <= 0:
        return None
    has_cast = m.get("castRound") == state.get("round")
    waiting = spells_left(state, mid)
    if waiting and not has_cast:
        spell = None
        if wish and wish.spell in waiting:
            spell = _pick_spell(state, quest, mid, m, [wish.spell], wish.target or favour)
        spell = spell or _pick_spell(state, quest, mid, m, waiting, favour)
        if spell:
            return {"monster": mid, "cast": spell}

    speed = monster_move_speed(m)
    reach = monster_reach(state, quest, mid, blockers, max_steps=speed)
    if not has_cast:
        options = [o for o in attack_options(state, quest, mid, reach) if not fx_.stone_block(state, o["hero"])]
        if budget == 1:
            # Staggered (1 Action): may only Attack if already adjacent (0 steps).
            options = [o for o in options if o["steps"] == 0]
        if options:
            pick = next((o for o in options if o["hero"] == favour), options[0])
            action: dict[str, Any] = {"monster": mid, "attack": pick["hero"]}
            if pick["steps"] > 0:
                action["to"] = pick["from"]
            return action
    if waiting:
        return None
    # No hero in attack range: advance (2 Move actions if not staggered, 1 Move action if staggered).
    advance_reach = monster_reach(state, quest, mid, blockers, max_steps=speed * budget)
    to = _advance(state, quest, m, advance_reach, favour, blockers)
    return {"monster": mid, "to": to} if to else None


# ----- who goes first -----

def _order(turn: TurnInPlay) -> list[str]:
    """The monsters in the order they act: spellcasters first (a Firestorm or a summoning before the others crowd
    in), then those nearest to a hero, so the ones behind can follow into the squares they leave."""
    state, quest = turn.state, turn.quest
    field = _distances(state, quest, _targets(state, None), turn.blockers)

    def key(mid: str) -> tuple[bool, int, str]:
        m = state["monsters"][mid]
        return (not spells_left(state, mid), field.get(cell_key(m["x"], m["y"]), FAR), mid)
    return sorted(state.get("monsters") or {}, key=key)


# ----- walking -----

def _targets(state: GameState, favour: str | None) -> list[tuple[int, int]]:
    """The squares the monsters walk towards: the favoured hero's alone, or with no favourite on the board those of
    every living hero and ally. A hero turned to stone cannot be harmed, so nobody walks to them."""
    heroes = {hid: (h["x"], h["y"]) for hid, h in state["heroes"].items()
              if h.get("alive", True) and not fx_.stone_block(state, hid)}
    if favour is not None and favour in heroes:
        return [heroes[favour]]
    return [*heroes.values(), *((a["x"], a["y"]) for a in living_allies(state))]


def _distances(state: GameState, quest: Quest, targets: Iterable[tuple[int, int]],
               blockers: set[str] | None = None, around_heroes: bool = True) -> dict[str, int]:
    """How many steps every square is from the nearest of ``targets``, as a monster walks (no walls or closed doors,
    nothing in ``blockers``). Other monsters are left out of it: they move too. ``around_heroes`` False also walks
    through heroes, for a monster queueing behind one who fills a corridor."""
    layout = layout_for(quest)
    doors = state.get("doors") or {}
    blocked = set(blockers if blockers is not None else blocked_squares(state, quest))
    if around_heroes:
        blocked |= hero_squares(state) | ally_squares(state)
    queue = deque(targets)
    dist = {cell_key(x, y): 0 for x, y in queue}
    while queue:
        x, y = queue.popleft()
        for dx, dy in ORTHOGONAL:
            nx, ny = x + dx, y + dy
            k = cell_key(nx, ny)
            if (not layout.is_playable(nx, ny) or k in dist or k in blocked
                    or step_edge_blocks(doors, x, y, nx, ny, layout=layout)):
                continue
            dist[k] = dist[cell_key(x, y)] + 1
            queue.append((nx, ny))
    return dist


def _advance(state: GameState, quest: Quest, m: Monster, reach: dict[str, int], favour: str | None,
             blockers: set[str] | None) -> list[int] | None:
    """The reachable square that brings ``m`` closest to its target, or None when it cannot get any closer. First
    the favoured hero, then anybody; first a way around the heroes, then up behind them."""
    here = cell_key(m["x"], m["y"])
    known = explored(state)
    squares = [k for k in reach if known is None or k in known]
    wanted = [_targets(state, favour)] + ([_targets(state, None)] if favour else [])
    for targets in wanted:
        for around in (True, False):
            field = _distances(state, quest, targets, blockers, around)
            if here not in field or not squares:
                continue                                     # no way there (a closed door): try the next idea
            # Closest to the target, then the shortest walk; the key itself only makes the choice repeatable.
            best = min((field.get(k, FAR), reach[k], k) for k in squares)
            if best[0] < field[here]:
                x, y = best[2].split(",")
                return [int(x), int(y)]
    return None


# ----- Dread spells -----

def _flee(turn: TurnInPlay, mid: str, m: Monster) -> list[Any] | None:
    """Cast Escape for a wounded or cornered monster that has it: the quest map's new monster list, or None when it
    did not flee. Apart from the turn's other actions, because the caster leaves the board and the quest map changes
    with it (TurnInPlay.cast refuses it for that reason)."""
    state, quest = turn.state, turn.quest
    spell = next((s for s in spells_left(state, mid) if cards.flag(s, "flees", "dreadSpells")), None)
    if spell is None or m.get("castRound") == state.get("round") or not quest.get("escapeTo"):
        return None
    layout = layout_for(quest)
    doors = state.get("doors") or {}
    cornered = any(h.get("alive", True) and can_melee(doors, m["x"], m["y"], h["x"], h["y"], layout=layout)
                   for h in state["heroes"].values())
    if fig_hp(m) >= fig_max_hp(m) and not cornered:
        return None
    out = cast_dread_spell(state, quest, mid, spell, None, turn.fx, in_turn=True, set_ids=turn.set_ids)
    moved: list[Any] | None = out.pop("questMonsters", None)     # None: no free square to flee to, nothing changed
    ev = out.pop("fxEvent", None)                                # the board's smoke, in its place in the turn
    if ev:
        turn.events.append(ev)
    if moved is not None:
        turn.results.append({"monster": mid, "cast": out})
    return moved


def _pick_spell(state: GameState, quest: Quest, mid: str, m: Monster, names: list[str],
                favour: str | None) -> dict[str, Any] | None:
    """The first spell in ``names`` (the order the quest lists them) worth casting now, as zargon_turn's ``cast``."""
    seen = [hid for hid, h in state["heroes"].items()
            if h.get("alive", True) and not fx_.stone_block(state, hid)
            and can_see(state, quest, (m["x"], m["y"]), (h["x"], h["y"]), viewer_side="monster")]
    seen.sort(key=lambda hid: (hid != favour, fig_hp(state["heroes"][hid]), hid))
    for name in names:
        card = cards.find(name, "dreadSpells") or {}
        if card.get("flees"):
            continue                                         # only to flee (_flee)
        target = card.get("target")
        if target == "hero":
            # Never the same spell on a hero still under it: two Fears are no worse than one.
            hero = next((h for h in seen if not _under(state, h, name)), None)
            if hero:
                return {"spell": name, "target": hero}
        elif target == "self" and seen:
            return {"spell": name}                           # a summoning, once there is somebody to fight
        elif target == "room" and _worth_the_room(state, mid, m, card):
            return {"spell": name}
    return None                                              # "direction" (Lightning Bolt): no quest monster has it


def _under(state: GameState, hid: str, spell: str) -> bool:
    """Is this hero already under an effect of this spell?"""
    return any(cards.norm(str(e.get("src"))) == cards.norm(spell) for e in fx_.effects(state["heroes"][hid]))


def _worth_the_room(state: GameState, mid: str, m: Monster, card: dict[str, Any]) -> bool:
    """Is a spell on the caster's whole room worth it: more heroes in the room than monsters it would burn too?"""
    layout = layout_for(state)
    room = layout.reg(m["x"], m["y"])
    if not room:
        return False
    heroes = sum(1 for hid, h in state["heroes"].items() if h.get("alive", True) and layout.reg(h["x"], h["y"]) == room
                 and not fx_.stone_block(state, hid) and not _under(state, hid, card["name"]))
    friends = sum(1 for oid, o in state["monsters"].items() if oid != mid and layout.reg(o["x"], o["y"]) == room)
    return heroes > (friends if card.get("hitsMonsters") else 0)

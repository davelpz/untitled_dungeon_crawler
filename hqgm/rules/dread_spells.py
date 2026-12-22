"""Malakor's Dread spells: cast by spellcasting monsters on Malakor's turn.

Each card is one handler registered with ``@dread_spell("Name")`` in :data:`DREAD_SPELLS`.
:func:`cast_dread_spell` runs the shared turn/use checks, invokes the handler, records ``dreadUsed`` /
``castRound``, writes the card reveal and animation event, and logs the cast line before handler lines.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from .. import cards, dice
from ..board import cell_key, layout_for
from ..roster import The_monster, monster_name, new_monster, the_monster
from . import Illegal, combat, equipment, fx_rev
from . import effects as fx_
from .figures import The, can_see, free_squares_around, occupied, the
from .geometry import edge_blocks
from .reveal import QUEST_MONSTER_FIELDS, log, visible_corridor
from .schema import GameState, Hero, Monster, Quest
from .spell_fx import area_event, figure_ref, in_play_check, log_before, log_mark, reveal_card, smoke_event, spell_event
from .turns import end_turn

DIRECTIONS = {"N": (0, -1), "S": (0, 1), "E": (1, 0), "W": (-1, 0), "NE": (1, -1), "NW": (-1, -1), "SE": (1, 1), "SW": (-1, 1)}


@dataclass
class DreadCast:
    """One Dread spell being cast by a monster, handed to its handler."""
    state: GameState
    quest: Quest
    caster: str
    m: Monster
    spell: str
    card: dict[str, Any]
    target: str | None
    direction: str | None
    adjacent_casters: int
    item: str | None
    caption: str = ""
    result: dict[str, Any] = field(default_factory=dict)

    @property
    def me(self) -> tuple[int, int]:
        return self.m["x"], self.m["y"]

    def hero_target(self) -> tuple[str, Hero]:
        """The target hero: living, and in sight when the card needs line of sight."""
        t = self.state["heroes"].get(self.target or "")
        if not t or not t.get("alive"):
            raise Illegal(f"{self.spell} needs a living hero as the target.")
        if self.card.get("lineOfSight") and not can_see(self.state, self.quest, self.me, (t["x"], t["y"]),
                                                        viewer_side="monster"):
            raise Illegal(f"{The_monster(self.m)} cannot see {the(self.target, self.state)}.")
        return str(self.target), t


DreadHandler = Callable[[DreadCast], "dict[str, Any] | None"]
DREAD_SPELLS: dict[str, DreadHandler] = {}


def dread_spell(*names: str) -> Callable[[DreadHandler], DreadHandler]:
    """Register the decorated function as the handler for the Dread spell card(s) ``names``."""
    def deco(fn: DreadHandler) -> DreadHandler:
        for n in names:
            DREAD_SPELLS[cards.norm(n)] = fn
        return fn
    return deco


def _dread_event(c: DreadCast, src: dict[str, Any] | None, tgt: dict[str, Any] | None,
                 stood: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """The board's event for the Dread spell just cast, or None for one without an animation."""
    fx_name = cards.fx_of(c.spell, "dreadSpells")
    line = f"{c.caption}."
    if not fx_name or not src:
        return None
    if "victims" in c.result:
        return area_event(c.state, c.spell, fx_name, src, stood, c.result, line)
    if "placed" in c.result or c.result.get("escaped"):
        return smoke_event(c.state, c.spell, fx_name, src, c.result, line)
    return spell_event(c.state, c.spell, fx_name, src, tgt, c.result, line) if tgt else None


def cast_dread_spell(state: GameState, quest: Quest, caster: str, spell: str, target: str | None,
                     fx: dict[str, Any], *, direction: str | None = None, adjacent_casters: int = 0,
                     item: str | None = None, in_turn: bool = False,
                     set_ids: Iterable[str] | None = None) -> dict[str, Any]:
    """Cast a Dread spell by monster ``caster``. ``target`` is a hero id for targeted spells.

    ``in_turn`` is set by zargon_turn (move, then cast): the turn checks there are already done.
    Escape changes the quest map too: the result then holds ``questMonsters`` for the caller to store.
    """
    m = (state.get("monsters") or {}).get(caster)
    if not m:
        raise Illegal(f"No monster {caster!r} on the board casts spells here.")
    card = cards.find(spell, "dreadSpells")
    if not card:
        listed = [c["name"] for c in cards.all_cards()["dreadSpells"] if set_ids is None or cards.in_play(c, set_ids)]
        raise Illegal(f"{spell!r} is not a Dread spell. Dread spells: {', '.join(dict.fromkeys(listed))}.")
    in_play_check(spell, "dreadSpells", set_ids)
    if not in_turn and (state.get("phase") != "zargon" or state.get("zargonDone")):
        raise Illegal("Dread spells are cast on Malakor's turn, before zargon_turn ends it.")
    if (fx_.has(m, "sleep") or m.get("skipRound") == state.get("round")
            or m.get("statue") == "asleep" or int(m.get("actionsPenalty") or 0) >= 2):
        raise Illegal(f"{The_monster(m)} cannot act this turn.")
    if m.get("castRound") == state.get("round"):
        raise Illegal(f"{The_monster(m)} already cast a spell this turn.")
    used = (state.get("dreadUsed") or {}).get(caster, []).count(spell)
    known = m.get("spells")
    if known is not None:
        allowed = next((n for s_, n in known.items() if cards.norm(s_) == cards.norm(spell)), 0)
        if not allowed:
            raise Illegal(f"{The_monster(m)} does not know {spell}. It knows: {', '.join(known)}.")
        if used >= allowed:
            times = "once" if allowed == 1 else f"{allowed} times"
            raise Illegal(f"{The_monster(m)} has already cast {spell} {times} this quest.")
    elif used:
        raise Illegal(f"{The_monster(m)} has already cast {spell} this quest.")

    if target and (why := fx_.stone_block(state, target)):
        raise Illegal(f"{why} Cast {spell} on someone else.")
    handler = DREAD_SPELLS.get(cards.norm(spell))
    if handler is None:
        return {"needs_ruling": f"{spell} is not handled by the server yet. Apply it with gm_adjust."}
    c = DreadCast(state, quest, caster, m, spell, card, target, direction, adjacent_casters, item,
                  caption=f"{monster_name(m)} casts {spell}", result={"spell": spell, "caster": caster})
    src, tgt = figure_ref(state, caster), figure_ref(state, target)
    stood = {i: ref for i in [*state["heroes"], *(state.get("monsters") or {})] if (ref := figure_ref(state, i))}
    mark = log_mark(state)
    early = handler(c)
    if early is not None:
        return early

    state.setdefault("dreadUsed", {}).setdefault(caster, []).append(spell)
    if caster in (state.get("monsters") or {}):
        state["monsters"][caster]["castRound"] = state.get("round")
    reveal_card(state, fx_rev(fx), fx["ts"], spell, "dreadSpells", None, c.caption)
    ev = _dread_event(c, src, tgt, stood)
    if ev:
        if in_turn:
            c.result["fxEvent"] = ev
        else:
            state["fx"] = {"id": fx["id"], "ts": fx["ts"], "ev": [ev]}
    log_before(state, mark, f"{c.caption}.", True)
    if state.get("phase") == "heroes" and state.get("active") and not state["heroes"][state["active"] or ""].get("alive"):
        end_turn(state)
    return c.result


def _dread_effect(kind: str, break_at_once: bool = False) -> DreadHandler:
    """A Dread spell that puts one lasting effect on a hero."""
    def run(c: DreadCast) -> None:
        tid, t = c.hero_target()
        fx_.add(t, kind, c.spell)
        log(c.state, f"{c.spell} grips {the(tid, c.state)}.", True)
        if break_at_once:
            c.result["brokenAtOnce"] = fx_.try_break(c.state, tid, kind)
        c.caption += f" on {the(tid, c.state)}"
        c.result["target"] = tid
    return run


dread_spell("Fear")(_dread_effect("fear"))
dread_spell("Tempest")(_dread_effect("actionsPenalty"))
dread_spell("Sleep")(_dread_effect("sleep", break_at_once=True))
dread_spell("Command")(_dread_effect("commanded", break_at_once=True))


@dread_spell("Rust")
def _rust(c: DreadCast) -> None:
    state = c.state
    tid, t = c.hero_target()
    main = equipment.hero_slots(t).get("mainHand")
    sword = main if (main and cards.flag(main, "rusts", "armory")) else None
    if not sword:
        raise Illegal(f"{The(tid, state)} has no metal sword to rust (artifacts are immune).")
    slots = equipment.hero_slots(t)
    slots["mainHand"] = None
    t["slots"] = slots
    equipment.sync_stats(tid, t)
    state.setdefault("lostItems", {}).setdefault(tid, []).append(sword)
    log(state, f"{The(tid, state)}'s {sword} rusts away!", True)
    c.result.update(target=tid, destroyed=sword)
    c.caption += f" on {the(tid, state)}"


@dread_spell("Escape")
def _escape(c: DreadCast) -> dict[str, Any] | None:
    if not c.quest.get("escapeTo"):
        return {"needs_ruling": "Escape sends the caster to a secret place marked on the quest map, and this quest's "
                "data has no escapeTo. Decide where it goes (add \"escapeTo\": [x, y] to the quest file), or "
                "gm_adjust it (__delete__ until it returns)."}
    state, m, caster = c.state, c.m, c.caster
    x, y = c.quest["escapeTo"]
    keep = ("id", "t", "hp", "maxHp", "movement", "accuracy", "power", "evasion", "armor", *QUEST_MONSTER_FIELDS)
    entry: dict[str, Any] = {k: v for k, v in m.items() if k in keep and v is not None}
    entry.update(x=int(x), y=int(y))
    if m.get("name"):
        entry["name"] = m["name"]
    layout = layout_for(c.quest)
    room = layout.reg(int(x), int(y))
    if room and (state.get("rooms") or {}).get(room):
        if cell_key(int(x), int(y)) in occupied(state):
            near = free_squares_around(state, c.quest, int(x), int(y), 1)
            if not near:
                return {"needs_ruling": f"The escape square ({x}, {y}) and every square near it are taken. Decide "
                        "where the caster goes and gm_adjust it there."}
            x, y = near[0]
        entry.update(x=int(x), y=int(y))
        m["x"], m["y"] = int(x), int(y)
        log(state, f"{The_monster(m)} vanishes, and appears again across the dungeon!", True)
    else:
        del state["monsters"][caster]
        state["seenM"] = [s_ for s_ in (state.get("seenM") or []) if s_ != caster]
        log(state, f"{The_monster(m)} vanishes!", True)
    qmons = [q for q in c.quest.get("monsters", []) if q["id"] != caster] + [entry]
    c.result.update(questMonsters=qmons, escaped=True, to=[int(x), int(y)])
    return None


@dread_spell("Ball of Flame")
def _dread_ball_of_flame(c: DreadCast) -> None:
    tid, t = c.hero_target()
    st = equipment.effective_stats(tid, t)
    evasion = 1 if (fx_.cannot_defend(t) or t.get("mineGold")) else st["evasion"]
    m_acc = int(c.m["accuracy"]) if c.m.get("accuracy") is not None else 3
    res = combat.resolve_strike(m_acc, 2, evasion, st["armor"], ignores_armor=True)
    c.state["dice"] = {
        "label": f"{monster_name(c.m)} casts Ball of Flame",
        "d20": res["d20"], "accuracy": res["accuracy"], "hitTotal": res["hitTotal"],
        "evasion": res["evasion"], "crit": res["crit"], "hit": res["hit"],
        "d6": res["d6"], "dmg": res["damage"],
    }
    if res["hit"]:
        raw_txt = dice.format_roll(res["d6"])
        t_arm = res.get("targetArmor", st["armor"])
        why = (f"Ball of Flame ({res['d20']}+{res['accuracy']}={res['hitTotal']} "
               f"vs Evasion {res['evasion']}, rolled {raw_txt} (ignores {t_arm} Armor) = {res['damage']} dmg)")
        dmg = fx_.damage_hero(c.state, tid, int(res["damage"]), why)
    else:
        dmg = 0
        log(c.state, f"Ball of Flame misses {the(tid, c.state)} "
                     f"(rolls {res['d20']}+{res['accuracy']}={res['hitTotal']} vs Evasion {res['evasion']}).", True)
    c.result.update({**res, "target": tid, "damage": dmg})
    c.caption += f" at {the(tid, c.state)}"


@dread_spell("Firestorm")
def _firestorm(c: DreadCast) -> None:
    state = c.state
    layout = layout_for(c.quest)
    room = layout.reg(*c.me)
    if not room:
        raise Illegal("Firestorm is not used in corridors.")
    hit = []
    for hid, t in state["heroes"].items():
        if t.get("alive") and layout.reg(t["x"], t["y"]) == room:
            d6 = dice.roll_d6(3)
            raw = sum(d6)
            why = f"Firestorm (rolled {dice.format_roll(d6)}, ignores Armor = {raw} dmg)"
            hit.append({"hero": hid, "d6": d6, "damage": fx_.damage_hero(state, hid, raw, why)})
    for mid, o in list((state.get("monsters") or {}).items()):
        if mid != c.caster and layout.reg(o["x"], o["y"]) == room:
            d6 = dice.roll_d6(3)
            raw = sum(d6)
            why = f"Firestorm (rolled {dice.format_roll(d6)}, ignores Armor = {raw} dmg)"
            dmg = fx_.damage_monster(state, mid, raw, why, spell=c.spell)
            hit.append({"monster": mid, "d6": d6, "damage": dmg})
    c.result["victims"] = hit


@dread_spell("Cloud of Dread")
def _cloud_of_dread(c: DreadCast) -> None:
    state = c.state
    layout = layout_for(c.quest)
    room = layout.reg(*c.me)
    area = None if room else visible_corridor(state, c.quest, *c.me)
    c.result["area"] = ([[x, y] for y in range(layout.h) for x in range(layout.w) if layout.reg(x, y) == room] if room
                        else sorted([int(n) for n in k.split(",")] for k in area or ()))
    caught = []
    for hid, t in state["heroes"].items():
        if not t.get("alive"):
            continue
        if room:
            inside = layout.reg(t["x"], t["y"]) == room
        else:
            inside = not layout.reg(t["x"], t["y"]) and cell_key(t["x"], t["y"]) in (area or set())
        if inside:
            fx_.add(t, "paralyzed", c.spell)
            caught.append({"hero": hid, "brokenAtOnce": fx_.try_break(state, hid, "paralyzed")})
    c.result["victims"] = caught


def _summon_around(state: GameState, quest: Quest, m: Monster, kinds: list[str]) -> list[str]:
    squares = free_squares_around(state, quest, m["x"], m["y"], len(kinds))
    used = set(state.get("monsters") or {}) | set(state.get("dead") or []) | {q["id"] for q in quest.get("monsters", [])}
    ids = []
    for kind, (x, y) in zip(kinds, squares, strict=False):
        n = 1
        while f"sm{n}" in used:
            n += 1
        mid = f"sm{n}"
        used.add(mid)
        state["monsters"][mid] = new_monster(kind, mid, x, y)
        state.setdefault("seenM", []).append(mid)
        ids.append(mid)
    return ids


def _summon(kinds_for_roll: Callable[[int], list[str]]) -> DreadHandler:
    """A summoning: 1 red die picks the monsters (``kinds_for_roll``), placed on the free squares nearest
    the caster."""
    def run(c: DreadCast) -> None:
        roll = dice.roll_red(1)
        kinds = kinds_for_roll(roll[0])
        ids = _summon_around(c.state, c.quest, c.m, kinds)
        c.state["dice"] = {"label": c.spell, "red": roll}
        log(c.state, f"{c.spell} (rolls {roll[0]}): {len(ids)} monster(s) appear around {the_monster(c.m)}.", True)
        c.result.update(roll=roll, placed=ids, short=len(kinds) - len(ids))
    return run


dread_spell("Summon Undead")(_summon(lambda r: (["skeleton"] * 4) if r <= 2
                                     else (["skeleton"] * 3 + ["zombie"] * 2) if r <= 4
                                     else (["zombie"] * 2 + ["mummy"] * 2)))
dread_spell("Summon Orcs")(_summon(lambda r: ["orc"] * (4 if r <= 3 else 5 if r <= 5 else 6)))


@dread_spell("Lightning Bolt")
def _lightning_bolt(c: DreadCast) -> None:
    state = c.state
    if c.direction not in DIRECTIONS:
        raise Illegal(f"Lightning Bolt needs a direction: {', '.join(DIRECTIONS)}.")
    layout = layout_for(c.quest)
    dx, dy = DIRECTIONS[c.direction]
    doors = state.get("doors") or {}
    x, y = c.me
    path, struck = [], []
    while True:
        nx, ny = x + dx, y + dy
        if not layout.is_playable(nx, ny):
            break
        if dx == 0 or dy == 0:
            blocked = (edge_blocks(doors, "V", max(x, nx), y, layout=layout) if dx
                       else edge_blocks(doors, "H", x, max(y, ny), layout=layout))
        else:
            way_a = (edge_blocks(doors, "V", max(x, nx), y, layout=layout)
                     or edge_blocks(doors, "H", nx, max(y, ny), layout=layout))
            way_b = (edge_blocks(doors, "H", x, max(y, ny), layout=layout)
                     or edge_blocks(doors, "V", max(x, nx), ny, layout=layout))
            blocked = way_a and way_b
        if blocked:
            break
        x, y = nx, ny
        path.append([x, y])
        for hid, t in state["heroes"].items():
            if t.get("alive") and (t["x"], t["y"]) == (x, y):
                d6 = dice.roll_d6(2)
                raw = sum(d6)
                why = f"Lightning Bolt (rolled {dice.format_roll(d6)}, ignores Armor = {raw} dmg)"
                struck.append({"hero": hid, "d6": d6, "damage": fx_.damage_hero(state, hid, raw, why)})
        for mid, o in list((state.get("monsters") or {}).items()):
            if (o["x"], o["y"]) == (x, y):
                d6 = dice.roll_d6(2)
                raw = sum(d6)
                why = f"Lightning Bolt (rolled {dice.format_roll(d6)}, ignores Armor = {raw} dmg)"
                struck.append({"monster": mid, "d6": d6, "damage": fx_.damage_monster(state, mid, raw, why, spell=c.spell)})
    c.result.update(path=path, victims=struck)
    c.caption += f" to the {c.direction}"

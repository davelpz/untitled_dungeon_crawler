"""Hero elemental spells (docs/GDD.md section 12) and public spell facade.

Each hero spell is registered with ``@hero_spell("Name")`` in :data:`HERO_SPELLS` and invoked via
:func:`cast_hero_spell` (costs 1 Action, sets its cooldown timer, writes the card reveal and board
animation event). Malakor's Dread spells live in :mod:`hqgm.rules.dread_spells` and shared animation /
log helpers live in :mod:`hqgm.rules.spell_fx`; both are re-exported here so existing callers keep one
import path.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from .. import cards, dice
from ..board import cell_key, layout_for
from ..roster import The_monster, has_ability, monster_name, spell_schools, the_monster
from . import Illegal, combat, equipment, fx_rev, turns
from . import effects as fx_
from .dread_spells import DIRECTIONS, DREAD_SPELLS, DreadCast, DreadHandler, cast_dread_spell, dread_spell
from .figures import ORTHOGONAL, The, blocked_squares, can_see, label, occupied, the
from .geometry import step_edge_blocks
from .reveal import log
from .schema import GameState, Hero, Monster, Quest
from .spell_fx import area_event, figure_ref, in_play_check, log_before, log_mark, reveal_card, spell_event

__all__ = [
    "DIRECTIONS",
    "DREAD_SPELLS",
    "HERO_SPELLS",
    "DreadCast",
    "DreadHandler",
    "HeroCast",
    "HeroHandler",
    "cast_dread_spell",
    "cast_hero_spell",
    "dread_spell",
    "hero_spell",
    "in_play_check",
    "log_before",
    "school_of",
]


def school_of(spell: str) -> str | None:
    c = cards.find(spell, "spells")
    return c.get("school") if c else None


@dataclass
class HeroCast:
    """One hero spell being cast, handed to its handler. The handler changes ``state``, may add to ``caption``
    and ``result``, and raises Illegal when the card says no (before changing anything)."""
    state: GameState
    quest: Quest
    caster: str
    spell: str
    target: str | None
    fx: dict[str, Any]
    door: str | None
    at_death: bool
    caption: str = ""
    result: dict[str, Any] = field(default_factory=dict)
    animated: bool = False

    @property
    def h(self) -> Hero:
        return self.state["heroes"][self.caster]

    @property
    def me(self) -> tuple[int, int]:
        return self.h["x"], self.h["y"]

    def hero_target(self) -> tuple[str, Hero]:
        """The target hero: living and in the caster's Line of Sight (allies don't block LoS)."""
        t = self.state["heroes"].get(self.target or "")
        if not t:
            raise Illegal(f"{self.spell} needs a hero as the target.")
        if not t.get("alive"):
            raise Illegal(f"{The(self.target, self.state)} has fallen.")
        if not can_see(self.state, self.quest, self.me, (t["x"], t["y"]), viewer_side="hero"):
            raise Illegal(f"{The(self.caster, self.state)} cannot see {the(self.target, self.state)}.")
        return str(self.target), t

    def monster_target(self) -> tuple[str, Monster]:
        """The target monster: on the board and in the caster's Line of Sight."""
        m = (self.state.get("monsters") or {}).get(self.target or "")
        if not m:
            raise Illegal(f"{self.spell} needs a monster on the board as the target.")
        if not can_see(self.state, self.quest, self.me, (m["x"], m["y"]), viewer_side="hero"):
            raise Illegal(f"{The(self.caster, self.state)} cannot see {the_monster(m)}.")
        blocked = fx_.immune(m, spell=self.spell)
        if blocked:
            raise Illegal(blocked)
        return str(self.target), m


HeroHandler = Callable[[HeroCast], "dict[str, Any] | None"]
HERO_SPELLS: dict[str, HeroHandler] = {}


def hero_spell(*names: str) -> Callable[[HeroHandler], HeroHandler]:
    """Register the decorated function as the handler for the hero spell card(s) ``names``."""
    def deco(fn: HeroHandler) -> HeroHandler:
        for n in names:
            HERO_SPELLS[cards.norm(n)] = fn
        return fn
    return deco


def cast_hero_spell(state: GameState, quest: Quest, caster: str, spell: str, target: str | None,
                    fx: dict[str, Any], *, door: str | None = None, at_death: bool = False,
                    set_ids: Iterable[str] | None = None) -> dict[str, Any]:
    """Cast a cooldown-based hero spell (docs/GDD.md section 12). Costs 1 Action and sets the spell's
    cooldown timer (ticked down at turn start, reset to 0 when out of combat)."""
    h = state["heroes"].get(caster)
    if h is None:
        raise Illegal(f"No hero {caster!r}.")
    in_play_check(spell, "spells", set_ids)
    card = cards.find(spell, "spells")
    if card is None:
        raise Illegal(f"{spell!r} is not a hero spell. Hero spells: {', '.join(cards.names('spells'))}.")
    _may_know(state, h, caster, spell)
    _cooldown_ready(state, h, caster, spell)
    _own_turn_check(state, h, caster)

    handler = HERO_SPELLS.get(cards.norm(spell))
    if handler is None:
        return {"needs_ruling": f"{spell} is not handled by the server yet. Apply it with gm_adjust."}
    c = HeroCast(state, quest, caster, spell, target, fx, door, at_death,
                 caption=f"{The(caster, state)} casts {spell}", result={"spell": spell, "caster": caster})
    fx_name = cards.fx_of(spell, "spells")
    src, tgt = figure_ref(state, caster), figure_ref(state, target)
    stood = {i: ref for i in [*state["heroes"], *(state.get("monsters") or {})] if (ref := figure_ref(state, i))}
    mark = log_mark(state)
    early = handler(c)
    if early is not None:
        return early

    # Set spell cooldown (Spell Ring artifact reduces cooldown by 1, min 1):
    cd = int(card.get("cooldown") or 1)
    if equipment.hero_slots(h).get("accessory") == "Spell Ring":
        cd = max(1, cd - 1)
    h.setdefault("cooldowns", {})[spell] = cd
    c.result["cooldown"] = cd

    reveal_card(state, fx_rev(fx), fx["ts"], spell, "spells", caster, c.caption)
    if fx_name and src and not c.animated:
        if "victims" in c.result:
            ev = area_event(state, spell, fx_name, src, stood, c.result, f"{c.caption}.")
            state["fx"] = {"id": fx["id"], "ts": fx["ts"], "ev": [ev]}
        elif tgt:
            state["fx"] = {"id": fx["id"], "ts": fx["ts"],
                           "ev": [spell_event(state, spell, fx_name, src, tgt, c.result, f"{c.caption}.")]}
    log_before(state, mark, f"{c.caption}.")

    turn = state["turn"]
    turn["spellsCast"] = (turn.get("spellsCast") or []) + [spell]
    turns.spend_action(state)
    return c.result


def _may_know(state: GameState, h: Hero, caster: str, spell: str) -> None:
    school = school_of(spell)
    if school is None:
        raise Illegal(f"{spell!r} is not a hero spell. Hero spells: {', '.join(cards.names('spells'))}.")
    known_schools = list(h.get("spellSchools") or spell_schools(caster))
    if school not in known_schools:
        raise Illegal(f"{The(caster, state)} does not know {school} spells.")
    if (why := equipment.spell_block(h, caster)):
        raise Illegal(why)


def _cooldown_ready(state: GameState, h: Hero, caster: str, spell: str) -> None:
    left = int((h.get("cooldowns") or {}).get(spell) or 0)
    if left > 0:
        raise Illegal(f"{spell} is on cooldown ({left} turn{'' if left == 1 else 's'} remaining).")


def _own_turn_check(state: GameState, h: Hero, caster: str) -> None:
    if not h.get("alive"):
        raise Illegal(f"{The(caster, state)} has fallen.")
    if state.get("phase") != "heroes" or state.get("active") != caster:
        raise Illegal(f"Spells are cast on the caster's own turn (it is not {the(caster, state)}'s turn).")
    if state.get("pending"):
        raise Illegal("Resolve the pending defense first.")
    if fx_.disabled(h):
        raise Illegal(f"{The(caster, state)} {fx_.disabled(h)}.")
    turns.require_action(state)


def _spell_accuracy_and_power(c: HeroCast, base_power: int, *, accuracy_bonus: int = 0) -> tuple[int, int]:
    """Offensive spell Accuracy & Power: hero base+gear Accuracy + Arcane Focus (+1 if not moved) + Arcane Talisman."""
    st = equipment.effective_stats(c.caster, c.h)
    acc = st["accuracy"] + accuracy_bonus
    pwr = base_power
    if has_ability(c.caster, "Arcane Focus") and not (c.state.get("turn") or {}).get("movedThisTurn"):
        acc += 1
    t_acc, t_pwr = equipment.talisman_bonus(c.h)
    return acc + t_acc, pwr + t_pwr


def _spell_strike_monster(
    c: HeroCast,
    mid: str,
    m: Monster,
    base_power: int,
    *,
    accuracy_bonus: int = 0,
    ignores_armor: bool = True,
) -> dict[str, Any]:
    """Resolve an offensive spell Hit Check + Damage Check against monster ``mid``."""
    acc, pwr = _spell_accuracy_and_power(c, base_power, accuracy_bonus=accuracy_bonus)
    eva = int(m["evasion"]) if m.get("evasion") is not None else 10
    arm = int(m["armor"]) if m.get("armor") is not None else 0
    res = combat.resolve_strike(acc, pwr, eva, arm, ignores_armor=ignores_armor)
    c.state["dice"] = {
        "label": f"{label(c.caster, c.state)} casts {c.spell}",
        "d20": res["d20"], "accuracy": res["accuracy"], "hitTotal": res["hitTotal"],
        "evasion": res["evasion"], "crit": res["crit"], "hit": res["hit"],
        "d6": res["d6"], "dmg": res["damage"],
    }
    if not res["hit"]:
        log(c.state, f"{c.spell} misses {the_monster(m)} (rolls {res['d20']}+{res['accuracy']}={res['hitTotal']} "
                     f"vs Evasion {res['evasion']}).", True)
        return {**res, "damage": 0}
    raw_txt = dice.format_roll(res["d6"])
    crit_txt = " CRIT!" if res["crit"] else ""
    t_arm = res.get("targetArmor", arm)
    armor_txt = f" (ignores {t_arm} Armor)" if res["ignoresArmor"] else f" - {res['armor']} Armor"
    dmg = fx_.damage_monster(
        c.state, mid, int(res["damage"]),
        f"{c.spell} ({res['d20']}+{res['accuracy']}={res['hitTotal']} vs Evasion {res['evasion']}{crit_txt}, "
        f"rolled {raw_txt}{armor_txt} = {res['damage']} dmg)",
        by=c.caster, spell=c.spell,
    )
    return {**res, "damage": dmg}


def _push_away(state: GameState, quest: Quest, caster_pos: tuple[int, int], m: Monster, squares: int) -> list[int]:
    """Push monster ``m`` up to ``squares`` directly away from ``caster_pos``, stopping on walls/obstacles/figures."""
    cx, cy = caster_pos
    dx, dy = m["x"] - cx, m["y"] - cy
    step_x = (1 if dx > 0 else -1) if abs(dx) >= abs(dy) and dx != 0 else 0
    step_y = (1 if dy > 0 else -1) if abs(dy) > abs(dx) and dy != 0 else 0
    if step_x == 0 and step_y == 0:
        return [m["x"], m["y"]]
    layout = layout_for(quest)
    doors = state.get("doors") or {}
    blocked = blocked_squares(state, quest)
    for _ in range(squares):
        nx, ny = m["x"] + step_x, m["y"] + step_y
        k = cell_key(nx, ny)
        if not layout.is_playable(nx, ny) or k in blocked or step_edge_blocks(doors, m["x"], m["y"], nx, ny, layout=layout):
            break
        if k in (occupied(state) - {cell_key(m["x"], m["y"])}):
            break
        m["x"], m["y"] = nx, ny
    return [m["x"], m["y"]]


# ----- 12 Starter Elemental Spells (GDD section 12.2) -----

@hero_spell("Firebolt")
def _firebolt(c: HeroCast) -> None:
    mid, m = c.monster_target()
    res = _spell_strike_monster(c, mid, m, base_power=2, ignores_armor=True)
    c.caption += f" at {the_monster(m)}"
    c.result.update(target=mid, **res)


@hero_spell("Courage")
def _courage(c: HeroCast) -> None:
    tid, t = c.hero_target()
    fx_.add(t, "courage", c.spell, accuracy=1, power=1, breakNoLos=True)
    log(c.state, f"Courage empowers {the(tid, c.state)} (+1 Accuracy, +1d6 melee Power while monsters are in LoS).", True)
    c.caption += f" on {the(tid, c.state)}" if tid != c.caster else ""
    c.result["target"] = tid


@hero_spell("Fireball")
def _fireball(c: HeroCast) -> None:
    """Ranged 3d6 fire attack (ignores Armor) against target monster AND all orthogonally adjacent figures."""
    mid, m = c.monster_target()
    layout = layout_for(c.quest)
    tx, ty = m["x"], m["y"]
    doors = c.state.get("doors") or {}
    blast_squares = {(tx, ty)}
    for dx, dy in ORTHOGONAL:
        nx, ny = tx + dx, ty + dy
        if layout.is_playable(nx, ny) and not step_edge_blocks(doors, tx, ty, nx, ny, layout=layout):
            blast_squares.add((nx, ny))

    victims: list[dict[str, Any]] = []
    for oid, om in list((c.state.get("monsters") or {}).items()):
        if (om["x"], om["y"]) in blast_squares:
            if fx_.immune(om, spell=c.spell):
                log(c.state, f"{monster_name(om)} is immune to Fireball.", True)
                continue
            res = _spell_strike_monster(c, oid, om, base_power=3, ignores_armor=True)
            victims.append({"monster": oid, **res})
    acc, pwr = _spell_accuracy_and_power(c, base_power=3)
    for hid, th in (c.state.get("heroes") or {}).items():
        if th.get("alive") and (th["x"], th["y"]) in blast_squares:
            st = equipment.effective_stats(hid, th)
            res = combat.resolve_strike(acc, pwr, st["evasion"], st["armor"], ignores_armor=True)
            if res["hit"]:
                raw_txt = dice.format_roll(res["d6"])
                t_arm = res.get("targetArmor", st["armor"])
                why = (f"Fireball blast ({res['d20']}+{res['accuracy']}={res['hitTotal']} "
                       f"vs Evasion {res['evasion']}, rolled {raw_txt} (ignores {t_arm} Armor) = {res['damage']} dmg)")
                dmg = fx_.damage_hero(c.state, hid, int(res["damage"]), why)
            else:
                dmg = 0
                log(c.state, f"Fireball blast misses {the(hid, c.state)} "
                             f"(rolls {res['d20']}+{res['accuracy']}={res['hitTotal']} vs Evasion {res['evasion']}).", True)
            victims.append({"hero": hid, **res, "damage": dmg})
    c.caption += f" at {the_monster(m)}"
    c.result.update(target=mid, at=[tx, ty], victims=victims)


@hero_spell("Frost Dart")
def _frost_dart(c: HeroCast) -> None:
    mid, m = c.monster_target()
    res = _spell_strike_monster(c, mid, m, base_power=1, ignores_armor=True)
    if res["hit"] and mid in (c.state.get("monsters") or {}):
        m["movePenalty"] = int(m.get("movePenalty") or 0) + 2
        log(c.state, f"{The_monster(m)} is chilled (-2 Movement on its next turn).", True)
    c.caption += f" at {the_monster(m)}"
    c.result.update(target=mid, **res)


@hero_spell("Veil of Mist")
def _veil_of_mist(c: HeroCast) -> None:
    tid, t = c.hero_target()
    fx_.add(t, "veilOfMist", c.spell)
    log(c.state, f"Veil of Mist shrouds {the(tid, c.state)} (may move through enemies this turn).", True)
    c.caption += f" on {the(tid, c.state)}" if tid != c.caster else ""
    c.result["target"] = tid


@hero_spell("Water of Healing")
def _water_of_healing(c: HeroCast) -> None:
    tid, _ = c.hero_target()
    healed = fx_.heal_hero(c.state, tid, 4, c.spell)
    c.caption += f" on {the(tid, c.state)}" if tid != c.caster else ""
    c.result.update(target=tid, healed=healed)


@hero_spell("Stone Fist")
def _stone_fist(c: HeroCast) -> None:
    """Melee or short-range (2 squares) physical strike: 2d6 physical damage with +2 Accuracy (mitigated by Armor)."""
    mid, m = c.monster_target()
    dist = abs(m["x"] - c.h["x"]) + abs(m["y"] - c.h["y"])
    if dist > 2:
        raise Illegal(f"Stone Fist has a maximum range of 2 squares ({the_monster(m)} is {dist} squares away).")
    res = _spell_strike_monster(c, mid, m, base_power=2, accuracy_bonus=2, ignores_armor=False)
    c.caption += f" at {the_monster(m)}"
    c.result.update(target=mid, **res)


@hero_spell("Rock Skin")
def _rock_skin(c: HeroCast) -> None:
    tid, t = c.hero_target()
    fx_.add(t, "rockSkin", c.spell, n=2)
    equipment.sync_stats(tid, t)
    log(c.state, f"Rock Skin hardens {the(tid, c.state)} (+2 Armor until next damage taken).", True)
    c.caption += f" on {the(tid, c.state)}" if tid != c.caster else ""
    c.result["target"] = tid


@hero_spell("Pass Through Rock")
def _pass_through_rock(c: HeroCast) -> None:
    tid, t = c.hero_target()
    fx_.add(t, "passThroughRock", c.spell)
    log(c.state, f"Pass Through Rock lets {the(tid, c.state)} move through walls on their next Move action.", True)
    c.caption += f" on {the(tid, c.state)}" if tid != c.caster else ""
    c.result["target"] = tid


@hero_spell("Wind Blast")
def _wind_blast(c: HeroCast) -> None:
    mid, m = c.monster_target()
    res = _spell_strike_monster(c, mid, m, base_power=1, ignores_armor=True)
    if res["hit"] and mid in (c.state.get("monsters") or {}):
        before = [m["x"], m["y"]]
        after = _push_away(c.state, c.quest, c.me, m, 2)
        res["pushedTo"] = after
        if after != before:
            log(c.state, f"Wind Blast hurls {the_monster(m)} back to ({after[0]}, {after[1]})!", True)
    c.caption += f" at {the_monster(m)}"
    c.result.update(target=mid, **res)


@hero_spell("Swift Wind")
def _swift_wind(c: HeroCast) -> None:
    tid, t = c.hero_target()
    fx_.add(t, "moveMult", c.spell, mult=2)
    log(c.state, f"Swift Wind doubles {the(tid, c.state)}'s Movement for their next Move action.", True)
    c.caption += f" on {the(tid, c.state)}" if tid != c.caster else ""
    c.result["target"] = tid


@hero_spell("Tempest")
def _tempest(c: HeroCast) -> None:
    mid, m = c.monster_target()
    m["actionsPenalty"] = int(m.get("actionsPenalty") or 0) + 1
    log(c.state, f"Tempest batters {the_monster(m)}: it loses 1 Action on its next turn.", True)
    c.caption += f" on {the_monster(m)}"
    c.result["target"] = mid

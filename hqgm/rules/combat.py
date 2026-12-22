"""Core d20 + d6 combat resolution loop (docs/GDD.md sections 4, 9, 13, 14).

Every weapon strike, monster attack, and offensive spell resolves through :func:`resolve_strike`:
1. **Hit Check (d20):** ``1d20 + Accuracy >= Evasion``. Natural 20 always hits regardless of Evasion.
2. **Damage Check (d6s):** ``sum(roll_d6(Power)) - Armor`` (minimum 1 damage on any hit). Natural 20
   (or an armor-ignoring spell/ability) bypasses Armor completely.

Because defense is passive (Evasion + static Armor), both hero and monster attacks resolve immediately:
there is no ``pending`` defense queue. If a hero drops to 0 HP, they enter ``dying`` so they may
immediately drink a Potion of Healing to survive (GDD section 3.3).
"""

from __future__ import annotations

from typing import Any

from .. import cards, dice
from ..board import layout_for
from ..roster import has_ability, has_tag, monster_name, the_monster
from . import Illegal, equipment, turns
from . import effects as fx_
from .allies import fall as ally_fall
from .figures import The, can_see, fig_hp, label, mref, set_fig_hp, the
from .geometry import can_melee, can_melee_diagonal
from .reveal import log
from .schema import GameState, Hero, Monster, Quest
from .turns import end_turn

FISTS = "fists"


def _weapon_card(name: str | None) -> dict[str, Any]:
    return {} if (not name or name == FISTS) else equipment.item_card(name)


def resolve_strike(
    accuracy: int,
    power: int,
    evasion: int,
    armor: int,
    *,
    ignores_armor: bool = False,
) -> dict[str, Any]:
    """Pure GDD section 4 combat check: d20 Hit Check -> d6 Damage Check."""
    d20 = dice.roll_d20()
    crit = d20 == 20
    hit_total = d20 + accuracy
    hit = crit or (hit_total >= evasion)
    if not hit:
        return {
            "d20": d20,
            "accuracy": accuracy,
            "hitTotal": hit_total,
            "evasion": evasion,
            "crit": False,
            "hit": False,
            "d6": [],
            "power": max(1, power),
            "rawDamage": 0,
            "armor": max(0, armor),
            "ignoresArmor": ignores_armor,
            "damage": 0,
        }
    dice_n = max(1, power)
    d6 = dice.roll_d6(dice_n)
    raw = sum(d6)
    bypass = crit or ignores_armor
    mitigated = 0 if bypass else max(0, armor)
    dmg = max(1, raw - mitigated)
    return {
        "d20": d20,
        "accuracy": accuracy,
        "hitTotal": hit_total,
        "evasion": evasion,
        "crit": crit,
        "hit": True,
        "d6": d6,
        "power": dice_n,
        "rawDamage": raw,
        "armor": mitigated,
        "targetArmor": max(0, armor),
        "ignoresArmor": bypass,
        "damage": dmg,
    }


def _int(val: int | None, default: int) -> int:
    return default if val is None else int(val)


def _has_adjacent_monster(state: GameState, hid: str, *, exclude: str | None = None) -> bool:
    layout = layout_for(state)
    h = state["heroes"][hid]
    doors = state.get("doors") or {}
    return any(
        mid != exclude and can_melee(doors, h["x"], h["y"], m["x"], m["y"], layout=layout)
        for mid, m in (state.get("monsters") or {}).items()
    )


def _attack_profile(
    state: GameState,
    hid: str,
    m: Monster,
    weapon: str | None,
    quest: Quest | None,
    *,
    melee_only: bool = False,
) -> tuple[str, int, int, bool]:
    """Validate reach and return ``(weapon_used, accuracy, power, is_ranged)``."""
    h = state["heroes"][hid]
    doors = state.get("doors") or {}
    main = equipment.hero_slots(h).get("mainHand")
    thrown_away = list(h.get("thrownWeapons") or [])

    if weapon is None:
        used = main if (main and main not in thrown_away) else FISTS
    elif weapon == FISTS:
        used = FISTS
    else:
        if weapon != main:
            raise Illegal(f"{The(hid, state)} does not have {weapon} equipped in Main Hand (equip it first for 1 Action).")
        if weapon in thrown_away:
            raise Illegal(f"{The(hid, state)}'s {weapon} was thrown and will be recovered once out of combat.")
        used = weapon

    layout = layout_for(quest or state)
    card = _weapon_card(used)
    beside = can_melee(doors, h["x"], h["y"], m["x"], m["y"], layout=layout)
    diag = bool(card.get("diagonal")) and can_melee_diagonal(doors, h["x"], h["y"], m["x"], m["y"], layout=layout)
    can_see_target = can_see(state, quest or {}, (h["x"], h["y"]), (m["x"], m["y"]), viewer_side="hero")

    ranged = False
    if melee_only:
        if card.get("ranged"):
            raise Illegal(f"{used} is a ranged weapon; this ability requires a melee attack.")
        if not (beside or diag):
            raise Illegal("Move next to the monster first for a melee attack.")
    elif card.get("ranged"):
        if not can_see_target:
            raise Illegal(f"{The(hid, state)} does not have Line of Sight to {the_monster(m)}.")
        ranged = True
    elif beside or diag:
        ranged = False
    elif card.get("thrown"):
        if not can_see_target:
            raise Illegal(f"{The(hid, state)} does not have Line of Sight to {the_monster(m)}.")
        ranged = True
    else:
        raise Illegal(f"Cannot reach {the_monster(m)} with {used}: move adjacent first.")

    st = equipment.effective_stats(hid, h)
    acc = st["accuracy"]
    pwr = st["power"]
    if used == FISTS and main and main not in thrown_away and not equipment.taken(h):
        mcard = _weapon_card(main)
        acc -= int(mcard.get("accuracy") or 0)
        pwr = max(1, pwr - int(mcard.get("power") or 0))

    for tag, n in (card.get("powerVs") or {}).items():
        if has_tag(m["t"], tag):
            pwr += max(0, int(n) - int(card.get("power") or 0))

    return used, acc, pwr, ranged


def _apply_hero_attack_modifiers(h: Hero, acc: int, pwr: int, ranged: bool) -> tuple[int, int]:
    """Apply Courage, Potion of Strength (powerBonus), and Fear modifiers to a hero's strike."""
    if not ranged:
        for e in fx_.get(h, "courage"):
            acc += int(e.get("accuracy") or 1)
            pwr += int(e.get("power") or 1)
    for e in fx_.remove(h, "powerBonus"):
        pwr += int(e.get("n") or 2)
    if fx_.has(h, "fear"):
        acc -= 2
        pwr = max(1, pwr - 1)
    return acc, pwr


def _spend_attack_action(state: GameState, *, free_action: bool, use_free_attacks: bool) -> None:
    """Consume a free attack or an Action and lock move undo."""
    turn = state["turn"]
    if not free_action:
        if use_free_attacks and int(turn.get("freeAttacks") or 0) > 0:
            turn["freeAttacks"] = int(turn["freeAttacks"]) - 1
            turns.clear_move_undo(state)
        else:
            turns.spend_action(state)
    else:
        turns.clear_move_undo(state)


def _record_hero_attack_fx(
    state: GameState,
    hid: str,
    h: Hero,
    m: Monster,
    fx: dict[str, Any],
    *,
    used: str,
    source_label: str | None,
    ranged: bool,
    res: dict[str, Any],
    dmg: int,
    killed: bool,
    after_hp: int,
) -> dict[str, Any]:
    """Write ``state['fx']`` and ``state['dice']`` for a hero attack and return the attack fx event."""
    a_ref: dict[str, Any] = {"k": "h", "id": hid, "x": h["x"], "y": h["y"]}
    if ranged:
        a_ref["ranged"] = True
    ev: dict[str, Any] = {
        "type": "attack",
        "a": a_ref,
        "d": mref(m),
        "weapon": used,
        "source": source_label or used,
        "d20": res["d20"],
        "accuracy": res["accuracy"],
        "hitTotal": res["hitTotal"],
        "evasion": res["evasion"],
        "crit": res["crit"],
        "hit": res["hit"],
        "d6": res["d6"],
        "rawDamage": res["rawDamage"],
        "armor": res["armor"],
        "dmg": dmg,
        "kill": killed,
        "left": after_hp,
    }
    state["fx"] = {"id": fx["id"], "ts": fx["ts"], "ev": [ev]}
    state["dice"] = {
        "label": f"{label(hid, state)} ({source_label})" if source_label else f"{label(hid, state)} attacks",
        "d20": res["d20"],
        "accuracy": res["accuracy"],
        "hitTotal": res["hitTotal"],
        "evasion": res["evasion"],
        "crit": res["crit"],
        "hit": res["hit"],
        "d6": res["d6"],
        "dmg": dmg,
    }
    return ev


def _apply_hero_attack_outcome(
    state: GameState,
    hid: str,
    mid: str,
    m: Monster,
    ev: dict[str, Any],
    *,
    source_label: str | None,
    res: dict[str, Any],
    dmg: int,
    killed: bool,
    after_hp: int,
    on_hit_stagger: bool,
) -> None:
    """Apply HP loss / kill / stagger on monster ``mid`` and log the hero's attack roll."""
    who = label(hid, state)
    name = monster_name(m)
    tag = f" with {source_label}" if source_label else ""
    if not res["hit"]:
        log(state, f"{who} attacks {name}{tag}: rolls {res['d20']}+{res['accuracy']}={res['hitTotal']} "
                   f"vs Evasion {res['evasion']} \u2014 Miss!")
        return
    set_fig_hp(m, after_hp)
    crit_txt = " CRITICAL HIT!" if res["crit"] else ""
    t_arm = res.get("targetArmor", res["armor"])
    armor_txt = f" (ignores {t_arm} Armor)" if res["ignoresArmor"] else f" - {res['armor']} Armor"
    raw_txt = dice.format_roll(res["d6"])
    msg = (f"{who} attacks {name}{tag}: rolls {res['d20']}+{res['accuracy']}={res['hitTotal']} "
           f"vs Evasion {res['evasion']}{crit_txt} \u2014 Hit for {raw_txt}{armor_txt} = {dmg} dmg.")
    if killed:
        fx_.record_kill(state, mid, m, hid)
        msg += f" {name} is destroyed!"
    elif m.get("statue"):
        msg += " It is stone: no damage."
    else:
        msg += f" ({after_hp} HP left)."
        if on_hit_stagger:
            m["actionsPenalty"] = int(m.get("actionsPenalty") or 0) + 1
            ev["staggered"] = True
            msg += f" {name} is staggered (-1 Action next turn)!"
    log(state, msg)


def attack(
    state: GameState,
    hid: str,
    mid: str,
    fx: dict[str, Any],
    weapon: str | None = None,
    quest: Quest | None = None,
    *,
    accuracy_bonus: int = 0,
    power_bonus: int = 0,
    ignores_armor: bool = False,
    melee_only: bool = False,
    on_hit_stagger: bool = False,
    source_label: str | None = None,
    free_action: bool = False,
    use_free_attacks: bool = True,
) -> dict[str, Any]:
    """Active hero ``hid`` makes a weapon attack against monster ``mid`` (GDD section 4)."""
    turn = state["turn"]
    h = state["heroes"][hid]
    if h.get("mineGold"):
        raise Illegal("Carrying the mine's gold, a hero may not attack. Put it down first.")
    m = (state.get("monsters") or {}).get(mid)
    if not m:
        raise Illegal("There is no such monster on the board.")

    use_free = free_action or (use_free_attacks and int(turn.get("freeAttacks") or 0) > 0)
    if not use_free:
        turns.require_action(state)

    used, acc, pwr, ranged = _attack_profile(state, hid, m, weapon, quest, melee_only=melee_only)
    if blocked := fx_.immune(m, weapon=used):
        raise Illegal(blocked)

    acc, pwr = _apply_hero_attack_modifiers(h, acc + accuracy_bonus, pwr + power_bonus, ranged)
    evasion, armor = _int(m.get("evasion"), 10), _int(m.get("armor"), 0)
    w_card = _weapon_card(used)
    used_items = (state.get("itemsUsed") or {}).get(hid, [])
    phantom_pierce = (
        not ignores_armor
        and bool(w_card.get("ignoresArmorOnce"))
        and armor > 0
        and cards.norm(used) not in {cards.norm(i) for i in used_items}
    )
    res = resolve_strike(acc, pwr, evasion, armor, ignores_armor=ignores_armor or phantom_pierce)
    if phantom_pierce and res["hit"]:
        state.setdefault("itemsUsed", {}).setdefault(hid, []).append(used)

    if ranged and w_card.get("thrown"):
        h.setdefault("thrownWeapons", []).append(used)
        equipment.sync_stats(hid, h)

    _spend_attack_action(state, free_action=free_action, use_free_attacks=use_free_attacks)

    dmg = 0 if m.get("statue") else int(res["damage"])
    after_hp = max(0, fig_hp(m) - dmg)
    killed = res["hit"] and dmg > 0 and after_hp <= 0

    ev = _record_hero_attack_fx(
        state, hid, h, m, fx,
        used=used, source_label=source_label, ranged=ranged,
        res=res, dmg=dmg, killed=killed, after_hp=after_hp,
    )
    _apply_hero_attack_outcome(
        state, hid, mid, m, ev,
        source_label=source_label, res=res, dmg=dmg, killed=killed,
        after_hp=after_hp, on_hit_stagger=on_hit_stagger,
    )
    triggers = _apply_post_attack_triggers(state, hid, mid, m, used, ranged, killed)
    if triggers:
        ev["triggers"] = triggers
    return {**res, "damage": dmg, "killed": killed, "weapon": used, "ranged": ranged}


def _apply_post_attack_triggers(
    state: GameState,
    hid: str,
    mid: str,
    m: Monster,
    used: str,
    ranged: bool,
    killed: bool,
) -> list[dict[str, str]]:
    """Apply 0-turn triggered hero abilities (Cleave, Nimble Step) and Orc's Bane bonus attack.
    Returns UI trigger callouts ``[{"name": "CLEAVE!", "sub": "..."}]`` for floating text & toast."""
    turn = state["turn"]
    who = label(hid, state)
    triggered = turn.setdefault("usedTriggered", [])
    out: list[dict[str, str]] = []
    if killed and not ranged and has_ability(hid, "Cleave") and "Cleave" not in triggered:
        if _has_adjacent_monster(state, hid, exclude=mid):
            triggered.append("Cleave")
            turn["freeAttacks"] = int(turn.get("freeAttacks") or 0) + 1
            out.append({"name": "CLEAVE!", "sub": f"{who} gains 1 free melee attack!"})
            log(state, f"Cleave! {who} gains 1 free melee attack against another adjacent enemy.", True)
    if has_ability(hid, "Nimble Step") and "Nimble Step" not in triggered:
        triggered.append("Nimble Step")
        turn["freeSteps"] = int(turn.get("freeSteps") or 0) + 2
        out.append({"name": "NIMBLE STEP!", "sub": f"{who} may move up to 2 squares free!"})
        log(state, f"Nimble Step: {who} may move up to 2 squares for free.", True)
    vs = _weapon_card(used).get("twiceVs")
    if vs and has_tag(m["t"], vs) and not turn.get("twiceUsed"):
        turn["twiceUsed"] = True
        turn["freeAttacks"] = int(turn.get("freeAttacks") or 0) + 1
        out.append({"name": f"{used.upper()}!", "sub": f"{who} gains 1 free bonus attack!"})
        log(state, f"{used}: {who} gains 1 free bonus attack!", True)
    return out


def _resolve_ally_strike(
    state: GameState, target: str, m_acc: int, m_pow: int,
) -> tuple[dict[str, Any], int, int, bool, dict[str, Any], str]:
    """Roll a monster strike against an ally and compute HP left (ally_fall runs after logging)."""
    a = state["allies"][target]
    res = resolve_strike(m_acc, m_pow, _int(a.get("evasion"), 10), _int(a.get("armor"), 1))
    dmg = int(res["damage"])
    left = max(0, fig_hp(a) - dmg)
    set_fig_hp(a, left)
    fell = res["hit"] and left <= 0
    d_ref: dict[str, Any] = {"k": "a", "id": target, "name": a["name"], "x": a["x"], "y": a["y"]}
    return res, dmg, left, fell, d_ref, a["name"]


def _resolve_hero_strike(
    state: GameState, target: str, m_acc: int, m_pow: int,
) -> tuple[dict[str, Any], int, int, bool, dict[str, Any], str]:
    """Roll a monster strike against a hero (HP mutation runs after logging via effects.damage_hero)."""
    h = state["heroes"][target]
    if fx_.stone(h):
        res: dict[str, Any] = {
            "d20": 0, "accuracy": m_acc, "hitTotal": 0, "evasion": 99, "crit": False, "hit": False,
            "d6": [], "power": m_pow, "rawDamage": 0, "armor": 0, "ignoresArmor": False, "damage": 0,
        }
        dmg, left, fell = 0, fig_hp(h), False
    else:
        st = equipment.effective_stats(target, h)
        evasion = 1 if (fx_.cannot_defend(h) or h.get("mineGold")) else st["evasion"]
        armor = 0 if (fx_.cannot_defend(h) or h.get("mineGold")) else st["armor"]
        res = resolve_strike(m_acc, m_pow, evasion, armor)
        cur_hp = fig_hp(h)
        dmg = min(int(res["damage"]), cur_hp) if res["hit"] else 0
        left = max(0, cur_hp - dmg)
        fell = res["hit"] and dmg > 0 and left <= 0 and bool(h.get("alive", True))
    d_ref: dict[str, Any] = {"k": "h", "id": target, "x": h["x"], "y": h["y"]}
    return res, dmg, left, fell, d_ref, the(target, state)


def _format_monster_attack_log(
    state: GameState, m_name: str, target: str, target_label: str, *,
    is_ally: bool, res: dict[str, Any], dmg: int, left: int, fell: bool,
) -> str:
    if not res["hit"]:
        return (f"{m_name} attacks {target_label}: rolls {res['d20']}+{res['accuracy']}={res['hitTotal']} "
                f"vs Evasion {res['evasion']} \u2014 Miss!")
    crit_txt = " CRITICAL HIT!" if res["crit"] else ""
    t_arm = res.get("targetArmor", res["armor"])
    armor_txt = f" (ignores {t_arm} Armor)" if res["ignoresArmor"] else f" - {res['armor']} Armor"
    raw_txt = dice.format_roll(res["d6"])
    line = (f"{m_name} attacks {target_label}: rolls {res['d20']}+{res['accuracy']}={res['hitTotal']} "
            f"vs Evasion {res['evasion']}{crit_txt} \u2014 Hit for {raw_txt}{armor_txt} = {dmg} dmg ({left} HP left).")
    if fell and not is_ally:
        line += f" {The(target, state)} has fallen!"
    return line


def resolve_monster_attack(
    state: GameState,
    mid: str,
    target: str,
    *,
    is_ally: bool = False,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """Resolve one monster melee attack immediately against hero/ally ``target`` (passive Evasion & Armor).

    Returns ``(result_dict, fx_event, log_line)``. Mutates target HP / alive / Rock Skin / dying.
    """
    m = state["monsters"][mid]
    m_acc, m_pow, m_name = _int(m.get("accuracy"), 1), _int(m.get("power"), 2), monster_name(m)
    res, dmg, left, fell, d_ref, target_label = (
        _resolve_ally_strike(state, target, m_acc, m_pow)
        if is_ally else _resolve_hero_strike(state, target, m_acc, m_pow)
    )
    line = _format_monster_attack_log(
        state, m_name, target, target_label, is_ally=is_ally, res=res, dmg=dmg, left=left, fell=fell,
    )
    log(state, line, True)

    # Apply HP loss / Rock Skin / fall AFTER logging the attack so secondary log lines appear chronologically after it.
    if is_ally:
        if fell:
            ally_fall(state, state["allies"][target])
    elif res["hit"] and dmg > 0:
        dmg = fx_.damage_hero(state, target, dmg, f"{m_name}'s attack", log_hit=False)
        left = fig_hp(state["heroes"][target])
        fell = not state["heroes"][target].get("alive", True)

    ev: dict[str, Any] = {
        "type": "mattack",
        "a": mref(m),
        "d": d_ref,
        "d20": res["d20"],
        "accuracy": res["accuracy"],
        "hitTotal": res["hitTotal"],
        "evasion": res["evasion"],
        "crit": res["crit"],
        "hit": res["hit"],
        "d6": res["d6"],
        "rawDamage": res["rawDamage"],
        "armor": res["armor"],
        "dmg": dmg,
        "fell": fell,
        "left": left,
    }
    return {**res, "attack": target, "damage": dmg, "fell": fell, "left": left}, ev, line


def attack_now(state: GameState, mid: str, hid: str, fx: dict[str, Any], tag: str = "w") -> dict[str, Any]:
    """Monster ``mid`` makes 1 immediate free attack against hero ``hid`` (Wandering Monster, waking statue)."""
    res, ev, _line = resolve_monster_attack(state, mid, hid, is_ally=False)
    state["fx"] = {"id": fx["id"], "ts": fx["ts"], "ev": [ev]}
    state["dice"] = {
        "label": f"{monster_name(state['monsters'][mid])} attacks",
        "d20": res["d20"],
        "accuracy": res["accuracy"],
        "hitTotal": res["hitTotal"],
        "evasion": res["evasion"],
        "crit": res["crit"],
        "hit": res["hit"],
        "d6": res["d6"],
        "dmg": res["damage"],
    }
    if state.get("phase") == "heroes" and state.get("active") == hid and not state["heroes"][hid].get("alive"):
        end_turn(state)
    return res

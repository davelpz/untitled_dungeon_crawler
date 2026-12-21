"""The campaign: what the heroes carry from one quest to the next, and the armory between quests (M7).

Rulebook (2021), "What happens between quests?" (p.22) and "A Trip to the Armory" (p.13):
* starting Body and Mind come back and all spells return once a quest is over;
* heroes keep the treasure they found (gold, potions, artifacts) and take it into the next quest;
* between quests they may buy any number of weapons and armor from the armory with their gold; the
  items are always in stock;
* a hero may own several weapons but attacks with one at a time;
* a dead hero is out for the rest of the quest and may be renamed and played as a new character next quest.
  Their armor, weapons and treasure can be picked up by another hero in the same room; otherwise the
  monsters claim them and they leave the game (an artifact the monsters steal turns up as treasure early in
  the next quest);
* a quest's final reward is split among the heroes.

The quest's rewards are data (issue #39), paid by :func:`end_quest` to the heroes still alive:
    "reward": {"gold": 180, "split": true, "when": {"killed": ["ulag"]}, "condition": "Ulag is destroyed"}
or a list of them. ``gold`` goes to each surviving hero, or with ``split`` is divided evenly among them
(rounded down); ``title`` gives each of them a title instead (Quest 14: "Champion"). ``when`` says when it is
earned: "won" (the default: the quest's goal done, as end_quest's outcome says; Quests 2, 4, 7, 12) or
{"killed": [monster ids]} (all of them destroyed, whatever the outcome; Quests 3, 8). ``condition`` is the
Quest Book's wording, for Claude. ``"bounty": {"goblin": 10, "orc": 20}`` (Quest 11) pays the hero who
destroyed each monster of those types (game/state ``killedBy`` and ``killedType``), if they survive. A
monster Zargon removes by hand has no killer and earns no bounty.

The ``campaign`` document:
    {"party": [hero ids in turn order],
     "heroes": {id: {"name", "gold", "items": [...], "weapons": [...], "weapon": <in use>, "armor": [...]}},
     "completed": [quest ids], "lostArtifacts": [...], "history": [{quest, outcome, round}]}
``party`` is who plays, in turn order (a new campaign takes :func:`hqgm.roster.default_party`; a campaign
saved before it had one plays its ``heroes`` in their stored order). ``weapons`` are the weapons a hero
owns, ``weapon`` the one in use, ``armor`` the armor pieces worn (one per slot: armor, helmet, shield,
bracers). Everything else they carry is in ``items`` (potions, tool kit,
artifacts such as the Talisman of Lore, which work while carried).

:func:`hero_stats` turns that into the numbers the game uses: attack = the weapon's dice (1 without a weapon,
Dave's Rust ruling), defend = the character card's dice plus armor bonuses (no shield with a Battle Axe or a
Staff), Body and Mind plus artifact bonuses, plate mail limits movement to 1 red die, and long weapons
attack diagonally.

Heroes carry every weapon they own into a quest (game/state heroes[id].weapons) and pick one per attack
(hqgm.rules.combat: crossbow shots, thrown daggers and handaxes, bare hands). Not modelled yet (Claude rules
on them): the special powers of Phantom Blade and Fortune's Longsword. Orc's Bane's second attack against an orc
(cards.json ``twiceVs``) and the Spirit Blade's fourth die against undead (``attackVs``) are in hqgm.rules.combat.
"""

from __future__ import annotations

import copy
from typing import Any, cast

from .. import cards, roster, sets
from . import CAMPAIGN_SCHEMA, Illegal, equipment
from .ending import survivors
from .figures import The, label, the
from .schema import Campaign, CampaignHero, EquipmentSlots, GameState, Hero, Quest

ELEMENTAL_SCHOOLS = ("Fire", "Water", "Earth", "Air")
ARMOR_SLOTS = equipment.ARMOR_SLOTS


def _card(name: str) -> dict[str, Any]:
    c = cards.find(name, "armory") or cards.find(name, "artifacts")
    if not c:
        raise Illegal(f"No armory or artifact card named {name!r}.")
    return c


def quest_rewards(state: GameState, quest: Quest, outcome: str) -> dict[str, Any]:
    """What the quest file's ``reward`` and ``bounty`` (see the module docstring) pay at its end: ``gold``
    {hero: coins}, ``titles`` {hero: [titles]} and ``lines`` (what to tell the players), for the heroes still
    alive. Pure: :func:`end_quest` applies it."""
    alive = survivors(state)                  # on the board, or escaped by the stairs (hqgm.rules.ending)
    gold: dict[str, int] = {}
    titles: dict[str, list[str]] = {}
    lines: list[str] = []
    raw = quest.get("reward") or []
    dead = set(state.get("dead") or [])
    for r in raw if isinstance(raw, list) else [raw]:
        when = r.get("when", "won")
        met = outcome == "won" if isinstance(when, str) else all(m in dead for m in when.get("killed", []))
        why = f" ({r['condition']})" if r.get("condition") else ""
        if not met or not alive:
            if r.get("gold") or r.get("title"):
                lines.append(f"No reward{why}: not earned.")
            continue
        if r.get("gold"):
            each = int(r["gold"]) // len(alive) if r.get("split") else int(r["gold"])
            for h in alive:
                gold[h] = gold.get(h, 0) + each
            lines.append(f"Reward{why}: {each} gold to each hero" + (f" ({r['gold']} shared)" if r.get("split") else "") + ".")
        if r.get("title"):
            for h in alive:
                titles.setdefault(h, []).append(str(r["title"]))
            lines.append(f"Every surviving hero is named {r['title']}{why}.")
    bounty = quest.get("bounty") or {}
    if bounty:
        types = {m["id"]: m["t"] for m in quest.get("monsters", [])}       # saves from before killedType
        kinds = state.get("killedType") or {}
        earned: dict[str, int] = {}
        for mid, hid in (state.get("killedBy") or {}).items():
            pay = int(bounty.get(kinds.get(mid) or types.get(mid, ""), 0))
            if pay and hid in alive:
                earned[hid] = earned.get(hid, 0) + pay
        for hid, n in earned.items():
            gold[hid] = gold.get(hid, 0) + n
            lines.append(f"Bounty: {the(hid, state)} earns {n} gold for the monsters they destroyed.")
    return {"gold": gold, "titles": titles, "lines": lines}


def fresh_hero(hid: str) -> CampaignHero:
    """A hero at Quest 1 start (GDD section 14.2): 0 Gold, basic starting gear in active slots, empty Backpack."""
    gear = roster.hero_starting_gear(hid)
    slots: EquipmentSlots = {
        "mainHand": gear.get("mainHand"),
        "offHand": gear.get("offHand"),
        "body": gear.get("body"),
        "accessory": gear.get("accessory"),
    }
    return {
        "name": None,
        "gold": 0,
        "slots": slots,
        "backpack": [],
        "items": [],
        "talismanMode": "accuracy",
        "spellSchools": roster.spell_schools(hid),
    }


def new_campaign(quest_book: str = sets.BASE, hero_sets: list[str] | None = None,
                 party: list[str] | None = None, names: dict[str, str] | None = None) -> Campaign:
    """A campaign at its start: which quest book is played, which sets the party may come from (issue #66),
    and the party in turn order (default: the first heroes of those sets), each with their starting kit and
    the name the players gave them, if any (``names``, hero id -> name; issue #98, checked by
    :func:`names_refusal`)."""
    hero_sets = list(hero_sets or [quest_book])
    party_ = list(party or roster.default_party(hero_sets))
    heroes = {h: fresh_hero(h) for h in party_}
    for h, name in (names or {}).items():
        if h in heroes:
            heroes[h]["name"] = clean_name(name)
    return {"questBook": quest_book, "heroSets": hero_sets, "party": party_,
            "heroes": heroes, "completed": [], "lostArtifacts": [],
            "history": [], "schemaVersion": CAMPAIGN_SCHEMA}


# ----- hero names (issue #98) -----
# A hero may have a name the players gave them, chosen on the New campaign screen and changed in the armory
# between quests. It lives on the campaign's hero (campaign.heroes[hid].name) and is copied into game/state at
# the start of each quest (apply_to_state); figures.label() shows it in every message. A new character after a
# death starts without one (fresh_hero), as they are someone new.

NAME_MAX = 20


def clean_name(name: Any) -> str | None:
    """A name as stored: trimmed, inner spaces squeezed; None for no name."""
    if not isinstance(name, str):
        return None
    name = " ".join(name.split())
    return name or None


def name_refusal(hid: str, name: Any, others: dict[str, str | None]) -> str | None:
    """Why ``name`` cannot be ``hid``'s name (None: it can, or it is empty, which clears it). ``others``: the
    other heroes' names in the party. Up to 20 letters, digits, spaces, apostrophes, hyphens and dots; not a
    hero type ("Elf"), so a message never reads as if it were about another hero; not another hero's name."""
    if name is not None and not isinstance(name, str):
        return "A hero's name must be text."
    name = clean_name(name)
    if name is None:
        return None
    if len(name) > NAME_MAX:
        return f"A hero's name is at most {NAME_MAX} letters long."
    if not all(ch.isalnum() or ch in " '-." for ch in name):
        return "A hero's name may use letters, digits, spaces, apostrophes, hyphens and dots."
    types = {roster.hero(h)["label"].lower(): h for h in roster.hero_ids()}
    if name.lower() in types and types[name.lower()] != hid:
        return f"{name!r} is a hero type; choose another name."
    taken = next((o for h, o in others.items() if h != hid and o and name.lower() == o.lower()), None)
    if taken:
        return f"Another hero is already called {taken}."
    return None


def names_refusal(party: list[str], names: Any) -> str | None:
    """Why a new campaign's ``names`` (hero id -> name) cannot be used, or None."""
    if names is None:
        return None
    if not isinstance(names, dict):
        return "names must map hero ids to names."
    stray = [h for h in names if h not in party]
    if stray:
        return f"{', '.join(map(str, stray))} is not in the party."
    cleaned = {h: clean_name(n) if isinstance(n, str) else None for h, n in names.items()}
    for h, n in names.items():
        why = name_refusal(h, n, cleaned)
        if why:
            return why
    return None


def rename(campaign: Campaign, hid: str, name: Any) -> str:
    """The armory's rename (between quests): give ``hid`` a new name, or none. Returns the log line."""
    ch = campaign["heroes"].get(hid)
    if ch is None:
        raise Illegal(f"{hid!r} is not in the party.")
    others = {h: c.get("name") for h, c in campaign["heroes"].items()}
    why = name_refusal(hid, name, others)
    if why:
        raise Illegal(why)
    was = label(hid, campaign)
    ch["name"] = clean_name(name)
    if ch["name"] is None:
        return f"{was} goes by {roster.hero(hid)['label']} again."
    return f"{was} is now called {ch['name']}." if was != ch["name"] else f"{was} keeps the name."


PARTY_MIN, PARTY_MAX = 1, 4      # heroes in a party, each type at most once
CARD_STATS = roster.STAT_KEYS    # hp, movement, accuracy, power, evasion, armor


def new_campaign_options() -> dict[str, Any]:
    """What the New campaign screen may offer (issue #68), so the board offers only what :func:`party_refusal`
    accepts: the quest books (title, quests transcribed), every set with heroes (each hero with the stats on its
    character card), the party size, and the defaults. Built from the data alone; nothing secret."""
    books = [{"id": b, "title": sets.quest_book_title(b), "quests": sets.quest_count(b)} for b in sets.quest_books()]
    hero_sets = []
    for sid in sets.ids():
        hs = sets.heroes([sid])
        if hs:
            hero_sets.append({"id": sid, "title": sets.get(sid)["title"],
                              "heroes": [{"id": h, **{k: roster.hero(h).get(k) for k in ("label", "role", *CARD_STATS)}}
                                         for h in hs]})
    return {"books": books, "heroSets": hero_sets, "party": {"min": PARTY_MIN, "max": PARTY_MAX},
            "nameMax": NAME_MAX,               # a hero's name, optional (issue #98; name_refusal checks the rest)
            "default": {"questBook": sets.BASE, "heroSets": [sets.BASE], "party": roster.default_party([sets.BASE])}}


def quest_book_status(campaign: Campaign | None, size: int, ready: list[int]) -> dict[str, Any]:
    """Where the party stands in its quest book (issue #69): each quest's status, the next quest and any lost
    quest that must be replayed. ``size``: the quests in the printed book; ``ready``: those transcribed.

    A quest must be won to unlock the next quest in the book. If the party fails or abandons a quest, that
    quest is marked "lost" (playable again) and subsequent quests remain "locked". Statuses: "done" (won),
    "next", "lost" (may be replayed), "locked", and "missing" (not transcribed yet)."""
    c = campaign or {}
    done = set(c.get("completed") or [])
    history = list(c.get("history") or [])
    lost = {int(h["quest"]) for h in history if h.get("outcome") != "won" and h.get("quest") is not None} - done
    nxt = max(done, default=0) + 1
    quests = []
    for n in range(1, size + 1):
        status = "done" if n in done else "lost" if n in lost else "next" if n == nxt else "locked"
        if n not in ready and status != "done":
            status = "missing"
        quests.append({"n": n, "status": status})
    next_q = nxt if (nxt in ready and nxt not in lost) else None
    return {"quests": quests, "next": next_q,
            "replay": sorted(n for n in lost if n in ready), "finished": nxt > size}


def quest_start_refusal(campaign: Campaign | None, phase: str | None, n: Any, size: int, ready: list[int]) -> str | None:
    """Why the board may not start quest ``n`` now (None: it may): only between quests, and only the next quest
    of the book or one the party lost (:func:`quest_book_status`). Claude's load_quest is not held to this."""
    if phase not in ("armory", "over"):
        return "A quest is in progress. It has to end (Claude ends it) before the next one starts."
    status = quest_book_status(campaign, size, ready)
    allowed = ([status["next"]] if status["next"] else []) + status["replay"]
    if not isinstance(n, int) or n not in allowed:
        what = (f"quest {', '.join(map(str, allowed))}" if allowed
                else "no quest (the book is done, or the next one is not ready yet)")
        return f"Quest {n} cannot be started now. The quest book offers {what}."
    return None


def party_refusal(quest_book: Any, hero_sets: Any, party: Any) -> str | None:
    """Why a new campaign's choices cannot be played (None: they can): a quest book that is a set with one,
    hero sets that exist, and 1 to 4 different heroes from those sets (Dave, 9 Dec 2026)."""
    if quest_book not in sets.quest_books():
        return f"questBook must be one of {', '.join(sets.quest_books())}, not {quest_book!r}."
    if not isinstance(hero_sets, list) or not hero_sets or not all(sets.is_set(s) for s in hero_sets):
        return f"heroSets must be a list of sets from {', '.join(sets.ids())}."
    if party is None:
        return None
    if not isinstance(party, list) or not PARTY_MIN <= len(party) <= PARTY_MAX or len(set(party)) != len(party):
        return f"party must be {PARTY_MIN} to {PARTY_MAX} different heroes, in turn order."
    allowed = sets.heroes(hero_sets)
    stray = [h for h in party if h not in allowed]
    if stray:
        return f"{', '.join(map(str, stray))} is not a hero of {', '.join(hero_sets)}. Heroes: {', '.join(allowed)}."
    return None


def party(campaign: Campaign | None) -> list[str]:
    """Who plays, in turn order. No campaign yet: the default party."""
    if not campaign:
        return roster.default_party()
    return list(campaign.get("party") or campaign["heroes"])


def _slots_of(ch: CampaignHero) -> EquipmentSlots:
    raw = ch.get("slots") or {}
    return {
        "mainHand": raw.get("mainHand"),
        "offHand": raw.get("offHand"),
        "body": raw.get("body"),
        "accessory": raw.get("accessory"),
    }


def _backpack_of(ch: CampaignHero) -> list[str]:
    if "backpack" in ch:
        return list(ch.get("backpack") or [])
    return list(ch.get("items") or [])


def hero_stats(hid: str, ch: CampaignHero) -> Hero:
    """Compute a Hero record (HP + 5 attributes + slots) from character card and equipped gear."""
    out: Hero = {
        "slots": _slots_of(ch),
        "talismanMode": ch.get("talismanMode", "accuracy"),
        "spellSchools": list(ch.get("spellSchools") or roster.spell_schools(hid)),
        "abilities": roster.hero_abilities(hid),
        "cooldowns": {},
        "thrownWeapons": [],
    }
    equipment.sync_stats(hid, out, full_heal=True)
    return out


def apply_to_state(state: GameState, quest: Quest, campaign: Campaign) -> None:
    """Put the campaign heroes (stats, slots, backpack, spell schools, gold, names) into a fresh game/state."""
    state["items"] = {}
    for hid, h in state["heroes"].items():
        ch = campaign["heroes"].get(hid) or fresh_hero(hid)
        h.pop("taken", None)
        h.pop("diagonal", None)
        h.update(hero_stats(hid, ch))
        h["gold"] = int(ch.get("gold") or 0)
        h["alive"] = True
        if ch.get("name"):
            h["name"] = ch["name"]
        else:
            h.pop("name", None)
        if ch.get("titles"):
            h["titles"] = list(ch["titles"])
        h.pop("escaped", None)
        bag = _backpack_of(ch)
        if bag:
            state["items"][hid] = bag
    if state.get("phase") == "heroes":
        equipment.take(state, quest)


def carried_treasure(campaign: Campaign) -> dict[str, int]:
    """Treasure-deck cards the heroes carry into the next quest (they stay out of the deck)."""
    deck_names = set(cards.names("treasure"))
    out: dict[str, int] = {}
    for ch in campaign["heroes"].values():
        for it in _backpack_of(ch):
            if it in deck_names:
                out[it] = out.get(it, 0) + 1
    return out


def end_quest(campaign: Campaign, state: GameState, quest: Quest, outcome: str,
              reward_each: int = 0, give: dict[str, str | None] | None = None) -> dict[str, Any]:
    """Close the quest into the campaign. Returns a summary. ``campaign`` is mutated.

    ``outcome``: "won" (goal reached and back at the stairway), "abandoned" (returned early) or "failed".
    ``reward_each``: extra gold for every surviving hero, on top of the quest file's ``reward`` and ``bounty``
    (:func:`quest_rewards`), which are paid here by themselves; normally 0.
    ``give``: for each dead hero, the living hero in their room who picks up their things; leave a dead hero
    out (or null) and the monsters claim everything (artifacts go to ``lostArtifacts``).

    In three steps (issue #128: this was one function with 41 branches): every hero's things go home
    (:func:`_bring_home`), each fallen hero's things pass to an heir or the monsters (:func:`_hand_on`), and the
    survivors are paid (:func:`_pay`).
    """
    if outcome not in ("won", "abandoned", "failed"):
        raise Illegal('outcome must be "won", "abandoned" or "failed".')
    give = give or {}
    summary: dict[str, Any] = {"quest": quest["id"], "outcome": outcome, "heroes": {}}
    order = list(state["heroes"])
    dead = [h for h in order if h not in survivors(state)]
    for hid in order:
        _bring_home(campaign, state, quest, hid)
    for hid in dead:
        summary["heroes"][hid] = _hand_on(campaign, state, hid, give.get(hid))
        campaign["heroes"][hid] = fresh_hero(hid)       # a new character next quest
    _pay(campaign, state, quest, outcome, reward_each, [h for h in order if h not in dead], summary)
    if outcome == "won" and quest["id"] not in campaign["completed"]:
        campaign["completed"].append(quest["id"])
    campaign["history"].append({"quest": quest["id"], "outcome": outcome, "round": state.get("round")})
    return summary


def _bring_home(campaign: Campaign, state: GameState, quest: Quest, hid: str) -> None:
    """Copy what hero ``hid`` ends the quest with into their campaign record: gold, active slots, backpack."""
    sh = state["heroes"][hid]
    ch = campaign["heroes"].setdefault(hid, fresh_hero(hid))
    ch["gold"] = int(sh.get("gold") or 0)
    own = equipment.kit(state, hid)
    bag = list(own["backpack"])
    # Restore once-per-quest relics (e.g. Rod of Telekinesis) from itemsUsed so they carry into the next quest.
    for used_item in (state.get("itemsUsed") or {}).get(hid, []):
        if cards.flag(used_item, "oncePerQuest"):
            bag.append(used_item)
    if sh.get("carrying") in bag:
        bag.remove(sh["carrying"])
    tokens = {n for n, spec in (quest.get("questItems") or {}).items() if "do" not in spec}
    bag = [i for i in bag if i not in tokens]
    slots: EquipmentSlots = dict(own["slots"])  # type: ignore[assignment]
    for name in (state.get("lostItems") or {}).get(hid, []):
        for s in equipment.ACTIVE_SLOTS:
            if slots.get(s) == name:
                slots[s] = None  # type: ignore[literal-required]
                break
        else:
            if name in bag:
                bag.remove(name)
    ch["slots"] = slots
    ch["backpack"] = bag
    ch["items"] = list(bag)
    ch["talismanMode"] = own.get("talismanMode", "accuracy")
    if sh.get("spellSchools"):
        ch["spellSchools"] = list(sh["spellSchools"])


def _hand_on(campaign: Campaign, state: GameState, hid: str, heir: str | None) -> dict[str, Any]:
    """A fallen hero's gear and gold go to ``heir``'s Backpack, or monsters claim them (artifacts -> lostArtifacts)."""
    ch = campaign["heroes"][hid]
    slots = _slots_of(ch)
    slots_d = cast(dict[str, str | None], slots)
    equipped = [str(slots_d[s]) for s in equipment.ACTIVE_SLOTS if slots_d.get(s)]
    things = equipped + _backpack_of(ch)
    if not heir:
        stolen = [t for t in things if cards.find(t, "artifacts")]
        campaign["lostArtifacts"] = campaign.get("lostArtifacts", []) + stolen
        return {"died": True, "claimedByMonsters": things, "gold": ch["gold"], "artifactsToReturn": stolen}
    if heir not in survivors(state):
        raise Illegal(f"{heir!r} cannot pick up {the(hid, state)}'s things (not a living hero).")
    hh = campaign["heroes"][heir]
    hh["gold"] = int(hh.get("gold") or 0) + int(ch.get("gold") or 0)
    bag = _backpack_of(hh) + things
    hh["backpack"] = bag
    hh["items"] = list(bag)
    return {"died": True, "pickedUpBy": heir, "things": things, "gold": ch["gold"]}


def _pay(campaign: Campaign, state: GameState, quest: Quest, outcome: str, reward_each: int,
         living: list[str], summary: dict[str, Any]) -> None:
    """Pay the quest's rewards and titles (:func:`quest_rewards`) and Zargon's ``reward_each`` to every hero in
    ``living``, and write their lines of the summary."""
    paid = quest_rewards(state, quest, outcome)
    summary["rewards"] = list(paid["lines"])
    if reward_each:
        summary["rewards"].append(f"Malakor adds {int(reward_each)} gold to each surviving hero.")
    for hid in living:
        ch = campaign["heroes"][hid]
        ch["gold"] += int(reward_each) + paid["gold"].get(hid, 0)
        for t in paid["titles"].get(hid, []):
            if t not in ch.setdefault("titles", []):
                ch["titles"].append(t)
        summary["heroes"][hid] = {"gold": ch["gold"], "items": ch["items"]}
        if ch.get("titles"):
            summary["heroes"][hid]["titles"] = ch["titles"]


ENDING_EYEBROW = {"won": "Victory!", "abandoned": "The heroes turn back", "failed": "The quest is lost"}
ENDING_TEXT = {"won": "The quest is done. The heroes return to the stairway in triumph.",
               "abandoned": "The heroes turned back before the quest was done.",
               "failed": "None of the heroes came back from this quest."}


def ending_note(quest: Quest, outcome: str, summary: dict[str, Any], epilogue: str | None,
                note_id: str, ts: int, names: GameState | None = None) -> dict[str, Any]:
    """The scroll every board shows when a quest ends (game/state.note, kind "ending"): the outcome, Claude's
    closing words (``epilogue``; the Quest Book has no ending text, so they are Claude's own, else a plain line
    for the outcome) and ``lines``: what the quest paid (:func:`quest_rewards`) and what became of the fallen.
    Everything on it is public: nothing from the quest's notes. ``names``: the game/state the heroes' names
    come from (issue #98)."""
    lines = list(summary.get("rewards") or [])
    for hid, h in (summary.get("heroes") or {}).items():
        if h.get("pickedUpBy"):
            lines.append(f"{The(hid, names)} fell. {The(h['pickedUpBy'], names)} carries their things home.")
        elif h.get("died"):
            lines.append(f"{The(hid, names)} fell, and the monsters claimed everything they carried.")
    return {"id": note_id, "kind": "ending", "outcome": outcome, "eyebrow": ENDING_EYEBROW[outcome],
            "title": f"Quest {quest['id']}: {quest['name']}",
            "text": (epilogue or "").strip() or ENDING_TEXT[outcome], "lines": lines,
            "gold": 0, "hero": None, "ts": ts}


def to_armory(state: GameState, quest: Quest, campaign: Campaign) -> None:
    """game/state between quests: phase "armory", heroes restored (stats from the campaign)."""
    state["phase"], state["active"], state["pending"], state["requests"] = "armory", None, [], []
    state["zargonDone"], state["dice"] = False, None
    state.pop("questOver", None)
    state.pop("ending", None)
    state["turn"] = None  # type: ignore[typeddict-item]  # null between hero turns (schema.GameState.turn)
    apply_to_state(state, quest, campaign)
    for h in state["heroes"].values():
        h.pop("effects", None)


def buy(campaign: Campaign, hid: str, item: str) -> str:
    """Buy one Armory or Alchemist Shop item (GDD section 14.3). Active-slot gear auto-equips if that slot
    is empty and compatible with 2-Hand rules; otherwise goes into the hero's uncapped Backpack."""
    in_play = sets.enabled(campaign)
    c = next((x for x in cards.all_cards().get("armory", []) if x["name"] == item and cards.in_play(x, in_play)), None)
    if not c:
        raise Illegal(f"The armory has no {item!r}.")
    ch = campaign["heroes"][hid]
    cost = int(c.get("cost") or 0)
    if hid in (c.get("notFor") or []):
        raise Illegal(f"{The(hid, campaign)} may not use {item}.")
    if ch["gold"] < cost:
        raise Illegal(f"{item} costs {cost} gold; {the(hid, campaign)} has {ch['gold']}.")
    bag = _backpack_of(ch)
    if item == "Toolkit" and "Toolkit" in bag:
        raise Illegal(f"{The(hid, campaign)} already owns a Toolkit.")

    slot = c.get("slot")
    slots = _slots_of(ch)
    auto_equipped = False
    if slot in equipment.ACTIVE_SLOTS and not slots.get(slot):
        blocked_2h = (
            (slot == "mainHand" and equipment.is_two_handed(item) and bool(slots.get("offHand")))
            or (slot == "offHand" and equipment.is_two_handed(slots.get("mainHand")))
        )
        if not blocked_2h:
            slots[slot] = item  # type: ignore[literal-required]
            ch["slots"] = slots
            auto_equipped = True
    if not auto_equipped:
        bag.append(item)
        ch["backpack"] = bag
        ch["items"] = list(bag)
    ch["gold"] -= cost
    where = f" and equips it ({slot})" if auto_equipped else " (added to Backpack)"
    return f"{The(hid, campaign)} buys {item} for {cost} gold{where} ({ch['gold']} left)."


def equip(campaign: Campaign, hid: str, item: str) -> str:
    """Equip ``item`` from the hero's Backpack into its active slot between quests (free in Armory).
    Handles 2-Hand / Off-Hand swaps automatically."""
    ch = campaign["heroes"][hid]
    c = _card(item)
    if hid in (c.get("notFor") or []):
        raise Illegal(f"{The(hid, campaign)} may not use {item}.")
    slot = c.get("slot")
    if slot not in equipment.ACTIVE_SLOTS:
        raise Illegal(f"{item} cannot be equipped in an active slot.")
    bag = _backpack_of(ch)
    if item not in bag:
        raise Illegal(f"{The(hid, campaign)} does not have {item} in their Backpack.")
    slots = _slots_of(ch)
    slots_d = cast(dict[str, str | None], slots)
    displaced: list[str] = []
    bag.remove(item)
    if slots_d.get(slot):
        displaced.append(str(slots_d[slot]))
    slots_d[slot] = item
    if slot == "mainHand" and equipment.is_two_handed(item) and slots.get("offHand"):
        displaced.append(str(slots["offHand"]))
        slots["offHand"] = None
    elif slot == "offHand" and equipment.is_two_handed(slots.get("mainHand")):
        displaced.append(str(slots["mainHand"]))
        slots["mainHand"] = None
    bag.extend(displaced)
    ch["slots"] = slots
    ch["backpack"] = bag
    ch["items"] = list(bag)
    tail = f" (moved {', '.join(displaced)} to Backpack)" if displaced else ""
    return f"{The(hid, campaign)} equips {item}{tail}."


def set_spell_schools(campaign: Campaign, hid: str, schools: list[str]) -> str:
    """Choose a caster's elemental spell schools for the next quest (Wizard: 3, Elf: 1; GDD section 12.1)."""
    ch = campaign["heroes"].get(hid)
    if ch is None:
        raise Illegal(f"{hid!r} is not in the party.")
    need = roster.spell_school_count(hid)
    if need == 0:
        raise Illegal(f"{The(hid, campaign)} does not cast spells.")
    clean = list(dict.fromkeys(schools))
    if len(clean) != need or any(s not in ELEMENTAL_SCHOOLS for s in clean):
        raise Illegal(f"{The(hid, campaign)} must choose {need} distinct school(s) from {', '.join(ELEMENTAL_SCHOOLS)}.")
    ch["spellSchools"] = clean
    return f"{The(hid, campaign)} selects spell school(s): {', '.join(clean)}."


def set_talisman_mode(campaign: Campaign, hid: str, mode: str) -> str:
    """Toggle Arcane Talisman mode in the Armory between ``"accuracy"`` and ``"power"``."""
    ch = campaign["heroes"].get(hid)
    if ch is None:
        raise Illegal(f"{hid!r} is not in the party.")
    if mode not in ("accuracy", "power"):
        raise Illegal('Arcane Talisman mode must be "accuracy" or "power".')
    ch["talismanMode"] = mode
    return f"{The(hid, campaign)} sets Arcane Talisman mode to {mode}."


def snapshot(campaign: Campaign) -> Campaign:
    return copy.deepcopy(campaign)

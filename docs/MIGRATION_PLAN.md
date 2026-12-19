# Migration Plan — `hq_gamemaster` → Untitled Dungeon Crawler (GDD v1.4)

**Goal:** Migrate the `hq_gamemaster` codebase to the ruleset defined in [GDD.md](GDD.md) (v1.4) in clean, testable phases while keeping the 3D/2D board, server-authoritative architecture, and existing Quest 1–14 dungeon layouts working throughout.

---

## Key Scoping Decisions

1. **Quests:** Reuse existing `data/quests/base/quest1.json`–`quest14.json` dungeon layouts, adapted to GDD v1.4 monster stats and rules for immediate playtesting.
2. **Client & GM Rollout Order:** Migrate the **Server Rules + Board UI (`web/index.html`) + Auto-GM (`auto_zargon`)** first (Phases 1–5), then bring the **Phone Companion (`web/phone.html`)** and **Claude MCP Tools / GM Prompts** up to parity (Phase 6).
3. **Naming & Branding:** Keep internal package/module names (`hqgm`, `zargon`, etc.) during the rules migration so diffs stay focused; rebrand after gameplay is playtested.

---

## Architectural Wins & What Carries Over Untouched

Roughly **60–70% of the repo** carries over with little or no change:

- **3D & 2D Rendering:** `web/js/board3d/*`, `web/js/renderer.js`, `web/js/layout.js`, all `.glb` models, textures, portraits, SFX, and TTS (`hqgm/tts.py`, `hqgm/zargon_voice.py`).
- **Server & Persistence:** `hqgm/server.py`, `hqgm/store.py`, `hqgm/backups.py`, `hqgm/slots.py`, `hqgm/changes.py`, `hqgm/relay.py`.
- **Map Geometry & Fog of War:** `hqgm/board.py`, `hqgm/rules/geometry.py`, `hqgm/rules/reveal.py`, `hqgm/rules/ending.py`, `hqgm/rules/allies.py`, `hqgm/rules/after_change.py`.
- **Simplification — No Pending Hero Defense Queue:** Because defense is now passive (**Evasion + static Armor**) and `Potion of Defense` is used as a free action on the hero's own turn, monster attacks resolve immediately instead of queueing into `state["pending"]` for hero defense rolls. Only the 0-HP emergency `Potion of Healing` check (`web/js/board/dying.js`) needs a hero survival prompt.

---

## Phased Execution Plan

### Phase 1 — Data, Dice & State Schema
*Establish the new dice, stat model, and data catalogs.*

- **`hqgm/dice.py`**
  - Add `roll_d20() -> int` and `roll_d6(n: int) -> list[int]` (retire HQ combat-die skulls/shields).
- **`data/heroes.json`**
  - Replace hero base stats with GDD §7 (`hp`, `movement`, `accuracy`, `power`, `evasion`, `armor`), starting loadouts (`Shortsword` for Barbarian/Dwarf/Elf; `Staff` for Wizard), spell school counts (Wizard 3, Elf 1), and starter abilities (2 per hero).
- **`data/monsters.json`**
  - Replace monster base stats with GDD §8 (`hp`, `movement`, `accuracy`, `power`, `evasion`, `armor`). Keep a provisional `dread_sorcerer` entry on the new scale so Quests 1–14 all load cleanly.
- **`data/cards.json`**
  - Replace `armory` (GDD §9, §10, §14.3 weapons, body armor, off-hand shields, accessories, consumables/Toolkit with additive stat modifiers & slot metadata), `spells` (GDD §12.2: 12 spells across 4 schools with `cooldown`), `abilities` (GDD §13.2: 8 hero abilities with `cooldown`), and `treasure` (GDD §14.1: 24-card deck).
- **`hqgm/rules/schema.py` & `hqgm/roster.py`**
  - Update `Hero` / `Monster` TypedDicts (`hp`/`maxHp`, `movement`, `accuracy`, `power`, `evasion`, `armor`), 4 active equipment slots (`slots: {mainHand, offHand, body, accessory}`), `backpack`, `cooldowns: dict[str, int]`, `talismanMode: "accuracy" | "power"`, and `thrownWeapons: list[str]`.
  - Update `TurnState` (`actionsLeft`, `freeAttacks`, `freeSteps`, `movedThisTurn`, `moveLeft`, `usedTriggered`).
  - Update `hqgm/quests.py` & quest monster loading so `quest1`–`quest14` resolve baseline monster stats from `data/monsters.json` by type `t` (with named-boss overrides mapped to the new scale).

**Exit Criteria:** Server loads all new data files and all 14 quests cleanly; `mypy` passes on schema/roster/dice; unit tests for dice and catalog loading pass.

---

### Phase 2 — 2-Action Economy, Fixed Movement, Equipment & Traps
*Replace HeroQuest's `2d6 move + 1 action` loop with GDD's 2 repeatable actions, fixed movement, and 4-slot additive gear.*

- **`hqgm/rules/turns.py`**
  - Start each hero turn with `actionsLeft = 2`, `movedThisTurn = False`, `freeAttacks = 0`, `freeSteps = 0`.
  - Tick down all hero `cooldowns` by 1 at turn start; reset cooldowns and recover thrown `Dagger`s whenever no monsters are in LoS (checked on turn start and after every action).
- **`hqgm/rules/movement.py`**
  - Remove 2d6 movement roll (`roll_move`). Spending 1 Move action grants `effective_movement(hero)` squares (doubled by `Swift Wind`); allow repeating Move as a second action.
  - Support `Nimble Step` free 2-square movement after attacking, `Veil of Mist` (pass through enemies), and `Pass Through Rock` (pass through walls without ending in a wall).
- **`hqgm/rules/equipment.py`, `hqgm/rules/items.py`, `hqgm/rules/campaign.py`**
  - Implement single source of truth `effective_stats(hero, state)` = `Base + Main Hand + Off-Hand + Body + Accessory + active effects`.
  - 1-Action `equip` / `swap` between Backpack and active slots (2-Hand weapons auto-unequip Off-Hand to Backpack; equipping Off-Hand while holding 2H unequips Main Hand to Backpack).
  - Toggle `Arcane Talisman` mode (`accuracy` vs `power`) when equipped on the hero card.
  - Consumables: `Potion of Healing` (1 Action, +4 HP, also usable immediately at 0 HP to survive), `Heroic Brew` (Free before attacking, +1 free Attack this turn), `Potion of Strength` (Free before attacking, +2d6 Power on next attack), `Potion of Defense` (Free on your turn, +2 Evasion / +1 Armor until start of next turn).
- **`hqgm/rules/traps.py` & `hqgm/rules/search.py`**
  - Trap jump: `1d6` (2–6 clears; 1 triggers and ends current Move action).
  - Trap disarm (1 Action): `1d6` (Dwarf `Dungeon Delver` succeeds on 2–6; Toolkit succeeds on 4–6; failure triggers trap).
  - Search for Treasure: new 24-card Treasure Deck (`Gold Coins` 15/25g, `Gems`/`Jewels` 50g, potions, `Wandering Monster` immediate 1 free attack, `Hazard!` 1 armor-ignoring damage + ends turn).

**Exit Criteria:** Unit tests pass for 2-action combinations (Move+Move, Attack+Attack, Move+Swap, etc.), additive stat math, 2H slot rules, traps, and Treasure Deck.

---

### Phase 3 — d20 + d6 Combat Loop & Monster GM Turns
*Implement the core combat resolution loop and 2-action monster turns.*

- **`hqgm/rules/combat.py` & `hqgm/rules/effects.py`**
  - Core combat helper `resolve_attack(...)`:
    1. **Hit Check:** `1d20 + Accuracy >= Evasion` (natural 20 always hits).
    2. **Damage Check:** `sum(roll_d6(Power)) - Armor` (min 1 damage; natural 20 or armor-ignoring spells/abilities bypass Armor).
  - Handle melee, diagonal (`Staff`, `Spear`), ranged (`Shortbow`, `Crossbow`, thrown `Dagger` marked unavailable until out-of-combat LoS reset).
  - Trigger `Cleave` (0-turn free melee attack on kill, once/turn) and `Nimble Step` (0-turn free 2-sq move after attack, once/turn).
  - Remove `pending` defense roll flow; on hero reaching 0 HP, check emergency `Potion of Healing` or mark hero defeated.
- **`hqgm/rules/zargon.py`, `hqgm/rules/tactics.py`, `hqgm/auto_zargon.py`**
  - Monster turn: **2 Actions per monster, max 1 Attack per turn** (Move+Attack, Attack+Move, or Move+Move).
  - Track `staggered` / `actionsPenalty` (from `Tempest` / `Shield Bash`) reducing the monster to **1 Action** on its next turn.
  - Update `auto_zargon.py` and `tactics.py` heuristics for Evasion/Armor/HP and 2-action movement (e.g., double-move to close distance, or move + attack).

**Exit Criteria:** Full combat round tests (hero attacks, crits, min-1 damage, Cleave, Nimble Step, monster 2-action turns, stagger, 0-HP survival/defeat) pass cleanly.

---

### Phase 4 — Cooldown Spells, Hero Abilities & Legal Action Options
*Implement the 12 elemental spells, 8 hero abilities, and server-advertised legal actions.*

- **`hqgm/rules/spells.py`**
  - Replace once-per-quest `spellsUsed` with cooldown tracking (`cooldowns[spell] = card.cooldown`) and out-of-combat auto-reset.
  - Implement all 12 GDD §12.2 spells:
    - **Fire:** `Firebolt` (1T, 2d6 ignore armor), `Courage` (3T, +1 Acc / +1d6 melee Power until no monsters in LoS), `Fireball` (4T, 3d6 ignore armor to target + orthogonally adjacent figures).
    - **Water:** `Frost Dart` (1T, 1d6 ignore armor + -2 Move next turn), `Veil of Mist` (3T, pass through enemies this turn), `Water of Healing` (4T, +4 HP).
    - **Earth:** `Stone Fist` (2T, range 2, +2 Acc, 2d6 physical damage), `Rock Skin` (3T, +2 Armor until next damage), `Pass Through Rock` (4T, move through walls next Move action).
    - **Air:** `Wind Blast` (2T, 1d6 ignore armor + push 2 squares away), `Swift Wind` (3T, 2× Move next Move action), `Tempest` (4T, no hit roll, target loses 1 Action next turn).
  - Apply `Arcane Talisman` bonus (`+1 Accuracy` or `+1d6 Power`) and Wizard's `Arcane Focus` (`+1 Accuracy` if not moved this turn) to offensive spells.
  - Support quest-start school selection (Wizard picks 3 schools, Elf picks 1 school).
- **`hqgm/rules/abilities.py`** *(new module)*
  - Implement all 8 GDD §13.2 abilities (`Cleave`, `Reckless Strike`, `Dungeon Delver`, `Shield Bash`, `Nimble Step`, `Piercing Shot`, `Arcane Focus`, `Arcane Surge`).
- **`hqgm/rules/options.py` & `hqgm/rules/intents.py`**
  - Advertise remaining actions, Move squares (no roll needed), attack targets per equipped weapon, castable spells & cooldowns, usable abilities & cooldowns, equip/swap actions, and free/standard consumables.

**Exit Criteria:** Unit tests cover every spell, every hero ability, cooldown ticking/reset, push collisions (`Wind Blast`), AoE targeting (`Fireball`), and legal options output.

---

### Phase 5 — Board UI, Dice Visuals & Auto-GM Playability
*Bring the browser table (`web/index.html`) to full playability with the new rules.*

- **Turn Bar & HUD (`web/js/board/turn.js`, `hud.js`, `main.js`)**
  - Show **2 Action pips** per hero turn; remove the "Roll to Move" button so clicking Move (or squares) directly previews fixed movement range.
  - Add **Abilities** controls alongside Spells, with **Cooldown badges** (and greyed-out countdown state when > 0).
  - Surface free-action combat consumables (`Heroic Brew`, `Potion of Strength`, `Potion of Defense`) and post-attack `Cleave` / `Nimble Step` prompts cleanly.
- **Dice & Battle Readout (`web/js/board/diceroll.js`, `fx.js`, `dying.js`)**
  - Replace skull/shield dice trays with **d20 Hit Check** (`d20 + Acc vs Evasion`, `CRIT!` on nat 20) + **d6 Damage Check** (`Xd6 - Armor = dmg`, min 1).
  - Remove hero defense-roll prompt UI; keep 0-HP emergency `Potion of Healing` modal.
- **Hero Card & Armory (`web/js/board/hero.js`, `armory.js`, `spells.js`, `newcampaign.js`)**
  - Display HP + 5 attributes (`Move`, `Acc`, `Power`, `Eva`, `Armor`) with base + gear breakdown.
  - Show 4 Equipment Slots (`Main Hand`, `Off-Hand`, `Body`, `Accessory`) + Backpack with 1-Action Equip/Swap and the `Arcane Talisman` Accuracy/Power toggle.
  - Update between-quest Armory/Alchemist shop with GDD §14.3 items and prices, and quest-start spell school picker.

**Exit Criteria:** End-to-end playtest of Quest 1 in the browser with Auto-GM completes cleanly from starting stairs through combat, spells, abilities, treasure, traps, and Armory.

---

### Phase 6 — Phone Companion, Claude MCP Tools & Test Suite Polish
*Bring secondary clients, AI GM prompts, and full CI checks up to parity.*

- **Phone Companion (`web/js/phone/*`, `web/phone.html`, `hqgm/phones.py`)**
  - Remove `defend.js` defense rolls; update `dice3d.js`, `attack.js`, and `turn.js` for d20+d6 rolls, 2-action pips, abilities, and cooldowns.
- **Claude MCP & AI GM (`hqgm/gm_tools.py`, `hqgm/mcp_tools.py`, `data/zargon_*.md`, `docs/ZARGON_PROJECT_INSTRUCTIONS.md`)**
  - Update GM tools and system instructions for 2-action monster turns (max 1 Attack), passive Evasion/Armor combat, cooldowns, and GDD v1.4 rules.
- **CI & Verification (`tests/`)**
  - Update/replace legacy HeroQuest tests with comprehensive tests for the new ruleset; ensure `pytest`, `ruff`, and `mypy` are all green.

---

## Minor Rules Note to Confirm During Phase 4

- **`Stone Fist`** (Earth, 2T) says *"2d6 physical damage with +2 Accuracy"* (unlike Firebolt/Frost Dart/Wind Blast, which explicitly say *"ignores Armor"*). Default plan: treat `Stone Fist` as reduced by target Armor (matching *"physical damage"*), while all other offensive elemental spells bypass Armor per GDD §12.1. Easy to flip if you want it to ignore Armor too.

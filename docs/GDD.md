# Game Design Document (GDD): Blade & Sorcery

**Version:** 1.5 (Synced with v0.5.0)  
**Design Goal:** A tactical tabletop dungeon crawler inspired by HeroQuest, retaining fast, accessible gameplay while adding deeper, D&D-lite combat mechanics without heavy rules overhead. **Malakor** serves as Game Master and **Vaelen** narrates quests.

---

## 1. Core Components & Dice

- **Dice Pool:** Uses strictly **d20** and **d6** polyhedral dice.

---

## 2. Character & Creature Attributes

Every hero and monster has 5 core attributes governing movement and combat:

| Category | Attribute | Mechanic |
| --- | --- | --- |
| Mobility | **Movement** | Maximum number of squares a figure can move per Move action (fixed value; no dice roll required). |
| Offense | **Accuracy** | Modifier added to the d20 roll to determine if an attack hits. |
| Offense | **Power** | Number of d6s rolled to determine raw damage on a hit. |
| Defense | **Evasion** | Target number the attacker's Hit Roll must meet or beat to land a blow. |
| Defense | **Armor** | Flat value subtracted from incoming raw damage (Damage Mitigation). |

---

## 3. Turn Structure & Action Economy

### 3.1 Hero Turns

- **2 Actions per Turn:** On their turn, a hero may perform up to **2 Actions** in any combination (and may repeat the same action twice with no penalty).
- **Core Actions:**
  - **Move:** Move up to the figure's Movement value in squares.
  - **Attack:** Make one melee or ranged strike using the Core Combat Resolution Loop.
  - **Equip / Swap Gear:** Move an item between the Backpack and an active Equipment Slot (costs 1 Action).
  - **Use Consumable:** Drink a potion or use a consumable item from the Backpack (costs 1 Action, unless marked as a Free action).
  - *(Other actions such as Searching, Casting Spells, Disarming Traps, or activating Hero Abilities also cost 1 Action unless noted otherwise.)*

### 3.2 Monster Turns (GM Turn)

- **2 Actions per Turn (Max 1 Attack):** Each revealed monster gets up to **2 Actions** on the GM turn, but may perform **at most 1 Attack** per turn (e.g., Move + Attack, Attack + Move, or Move + Move).
- **Losing an Action:** Effects like *Tempest* or *Shield Bash* reduce the monster to **1 Action** on its next turn (so it can either Move or Attack, not both).

### 3.3 Dropping to 0 HP (Hero Defeat)

- When a hero drops to **0 HP**, if they are carrying a **Potion of Healing**, they may drink it immediately to recover HP and survive.
- Otherwise, the hero is **defeated for the quest** (HeroQuest-style; their gear can be recovered/passed on per campaign rules).

---

## 4. Core Combat Resolution Loop

When a figure attacks a target, resolve the strike in two steps:

### 4.1 The Hit Check (d20)

- Roll `1d20 + Attacker's Accuracy`.
- If the total is equal to or greater than the Defender's **Evasion**, the attack hits.
- **Critical Hit:** A natural **20** on the d20 always hits, regardless of Evasion.

### 4.2 The Damage Check (d6s)

- Roll a number of d6s equal to the Attacker's **Power** and sum the result.
- Subtract the Defender's **Armor** from the sum (Static Subtraction).
- **Minimum Damage:** A successful hit always deals at least **1 damage**, even if Armor exceeds the damage roll.
- **Critical Effect:** On a natural **20**, the attack bypasses mitigation completely (ignore the Defender's Armor).

---

## 5. Equipment, Slots & Inventory

- **Additive Modifiers:** Every hero has innate base attributes. Equipped gear adds positive or negative modifiers directly onto those base stats (`Total Stat = Hero Base + Equipment Modifiers`).
- **4 Active Equipment Slots:** Only items equipped in these slots grant their stat modifiers:
  - **Main Hand:** Primary weapons (swords, axes, bows, staves).
  - **Off-Hand:** Shields, parrying weapons, or arcane focuses (automatically occupied if wielding a two-handed weapon).
  - **Body:** Armor or robes.
  - **Accessory:** Rings, amulets, talismans, or relics.
- **Unlimited Backpack:** Heroes have an uncapped Backpack for carrying gold, keys, healing potions, consumables, and unequipped gear without inventory weight or slot limits.

---

## 6. Health Points (HP) & Baseline Stat Scaling *(Tuned via Playtesting)*

These baseline ranges establish initial combat pacing so attacks land roughly 55%–65% of the time and encounters stay lethal and fast-paced.

### 6.1 Hit Check Scale (d20)

- **Evasion:**
  - `8–9`: Slow, bulky targets (e.g., Zombies, Ogres).
  - `10–12`: Baseline average (standard heroes, Orcs, Skeletons).
  - `13–15`: Nimble skirmishers (e.g., Goblins, Rogues, shield-bearers).
- **Accuracy:**
  - `+0 to +1`: Basic monsters or clumsy heavy weapons.
  - `+2 to +3`: Trained heroes and elite monsters.
  - `+4 to +5`: Master-level heroes or precision weapons.

### 6.2 Damage Check Scale (d6s)

- **Power (Attack Dice):**
  - `1d6`: Light weapons (daggers, shortbows) and weak monsters (Goblins).
  - `2d6`: Standard weapons (broadswords, spears) and average monsters (Orcs).
  - `3d6`: Heavy weapons (greataxes, warhammers) or strong heroes with a good weapon.
  - `4d6`: Boss monsters or endgame magic weapons.
- **Armor (Damage Mitigation):**
  - `0`: Unarmored (Wizards, Goblins).
  - `1`: Light armor (Leather, Skeletons).
  - `2`: Medium armor (Chainmail, Orcs).
  - `3–4`: Heavy armor (Full Plate, Dread Knights, Bosses).

### 6.3 Health Points (HP) Scale

- **Fodder Monsters** (Goblins, Skeletons): 3–5 HP
- **Standard Warriors** (Orcs, Zombies): 6–9 HP
- **Starting Heroes:** 8–14 HP (e.g., Wizard at 8 HP, Barbarian at 14 HP)
- **Elites & Bosses** (Ogres, Gargoyles): 14–22 HP

---

## 7. Starting Hero Archetypes

All stats below represent base (unequipped) attributes before adding weapons, armor, shields, or accessories.

| Hero | HP | Movement | Accuracy | Power | Evasion | Armor | Role & Identity |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Barbarian** | 14 | 6 | +3 | 2d6 | 10 | 0 | **Heavy Brawler:** Highest health and raw innate power; hits hard with any weapon and takes a beating. |
| **Dwarf** | 12 | 5 | +3 | 1d6 | 10 | 1 | **Sturdy Tank:** Slower on their feet, but naturally tough with innate 1 Armor even before putting on mail or a shield. |
| **Elf** | 10 | 7 | +4 | 1d6 | 12 | 0 | **Agile Skirmisher:** Fastest movement, sharpest innate Accuracy (+4), and highest base Evasion (12), plus access to light magic. |
| **Wizard** | 8 | 6 | +2 | 1d6 | 11 | 0 | **Glass-Cannon Caster:** Fragile in a brawl, relying on spells, ranged attacks, and enchanted accessories rather than physical strength. |

---

## 8. Classic Monsters & Enemy Stats

Quest maps reference monster types by ID (`data/monsters.json`) and inherit these baseline stats unless a named boss specifies explicit overrides.

| Monster | HP | Movement | Accuracy | Power | Evasion | Armor | Combat Behavior & Feel |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Goblin** | 4 | 8 | +1 | 1d6 | 11 | 0 | **Fast Harasser:** Nimble skirmisher; quick on its feet, but drops cleanly in one solid blow. |
| **Skeleton** | 5 | 6 | +1 | 1d6 | 10 | 1 | **Bony Skirmisher:** Bare bones deflect glancing blows (1 Armor), but easy to shatter. |
| **Zombie** | 6 | 4 | +0 | 2d6 | 8 | 0 | **Shambling Brute:** Very slow and easy to hit (8 Evasion), but hits hard if ignored. |
| **Orc** | 7 | 6 | +2 | 2d6 | 10 | 1 | **Frontline Soldier:** Well-rounded warrior; takes a couple of real hits to bring down. |
| **Abomination (Fimir)** | 9 | 6 | +2 | 2d6 | 10 | 2 | **Heavy Bruiser:** Tough armored trooper (2 Armor) that threatens frontliners in packs. |
| **Mummy** | 10 | 4 | +2 | 2d6 | 9 | 2 | **Relentless Juggernaut:** Slow and easy to target, but soaks up heavy punishment. |
| **Dread Warrior (Chaos)** | 11 | 6 | +3 | 3d6 | 11 | 2 | **Armored Elite:** Heavy plate (2 Armor) and 3d6 Power; demands focus-fire or stagger control. |
| **Dread Sorcerer** | 11 | 6 | +3 | 2d6 | 11 | 1 | **Dark Caster:** Boss spellcaster archetype (e.g., Balur, Witch Lord) wielding Dread spells alongside solid ranged/melee threat. |
| **Gargoyle** | 14 | 6 | +3 | 3d6 | 10 | 3 | **Dungeon Boss:** Towering stone terror (3 Armor, 3d6 Power); requires coordinated spells, flanking, or crits to bring down. |

---

## 9. Starter Weapons

All weapon stats are additive modifiers added directly to the hero's base Accuracy and Power.

| Weapon | Hands | Restriction | Range | Accuracy | Power | Special / Role |
| --- | --- | --- | --- | --- | --- | --- |
| **Dagger** | 1-Hand | All Heroes | Melee / Thrown | +2 | +0d6 | High accuracy; can be thrown at range (unusable until auto-recovered once no monsters are in LoS). |
| **Staff** | 2-Hand | All Heroes | Melee (Diagonal) | +1 | +1d6 | Can attack diagonally (reaching over a tank in a doorway). |
| **Shortsword** | 1-Hand | Non-Wizard | Melee | +1 | +1d6 | Reliable starter blade; leaves Off-Hand open for a shield or focus. |
| **Broadsword** | 1-Hand | Non-Wizard | Melee | +1 | +2d6 | Mid-tier warrior upgrade; solid hit rate and strong damage. |
| **Spear** | 2-Hand | Non-Wizard | Melee (Diagonal) | +1 | +1d6 | Can attack diagonally (reaching over a tank in a doorway). |
| **Greataxe** | 2-Hand | Non-Wizard | Melee | +0 | +3d6 | Heavy two-hander; no accuracy bonus, massive damage ceiling. |
| **Shortbow** | 2-Hand | Non-Wizard | Ranged | +1 | +1d6 | Affordable starter ranged weapon; requires clear line of sight. |
| **Crossbow** | 2-Hand | Non-Wizard | Ranged | +2 | +2d6 | Superior ranged upgrade: more accurate and harder-hitting than a bow; requires clear line of sight. |

---

## 10. Starter Armor, Shields & Accessories

All armor, shield, and accessory stats are additive modifiers added directly to the hero's base attributes.

| Item | Slot | Restriction | Evasion | Armor | Movement | Role & Notes |
| --- | --- | --- | --- | --- | --- | --- |
| **Padded Robes** | Body | All Heroes | +1 | +0 | 0 | Light caster attire; helps dodge blows without slowing you down. |
| **Leather Armor** | Body | Non-Wizard | +1 | +1 | 0 | Agile all-rounder; boosts both dodging and light mitigation. |
| **Chainmail** | Body | Non-Wizard | +0 | +2 | 0 | Reliable frontline protection with no movement penalty. |
| **Plate Mail** | Body | Non-Wizard | -1 | +3 | -1 | Heavy tank armor; easier to hit and slightly slower, but shrugs off major damage. |
| **Buckler** | Off-Hand | Non-Wizard | +1 | +0 | 0 | Light parrying shield for agile fighters; keeps Evasion high. |
| **Tower Shield** | Off-Hand | Non-Wizard | +2 | +1 | -1 | Heavy wall of defense; pairs with a 1-hand weapon to turn a hero into a doorway tank. |
| **Arcane Talisman** | Accessory | Wizard / Elf | +0 | +0 | 0 | Focuses magical energy; toggle mode on hero card when equipping between **Accuracy** (`+1 Accuracy` to spells) and **Power** (`+1d6 Power` to spells). |
| **Ring of Protection** | Accessory | All Heroes | +1 | +0 | 0 | Simple defensive trinket usable by any hero. |

---

## 11. Line of Sight & Dungeon Exploration

### 11.1 Line of Sight (LoS)

- **Center-to-Center Check:** Trace a straight line from the center of the attacker's square to the center of the target's square. If the line does not hit a wall corner or closed door, the attacker has Line of Sight.
- **Allies vs. Enemies:** Friendly figures never block Line of Sight; opposing figures completely block it.
- **Furniture:** Low dungeon furniture (tables, chests, weapon racks) blocks movement, but figures can see and shoot over it.
- **Ranged Distance:** Unlimited within clear Line of Sight.

### 11.2 Fog of War & Opening Doors

- **Revealing the Board:** Only the starting room or stairway is placed at the start of a quest. Whenever a hero gains Line of Sight down a corridor or opens a door, the Game Master immediately places all monsters, furniture, and doors visible in that newly revealed area.
- **Opening Doors (Free):** When standing orthogonally adjacent to a closed door, a hero may open it for free during their turn (does not cost an Action). Once opened, a door cannot be closed again.

### 11.3 Movement & Passing Figures

- **Passing Allies:** Heroes may move through squares occupied by other heroes (and monsters through other monsters), provided they do not end their movement on an occupied square.
- **Blocked Squares:** Figures cannot move through walls, closed doors, furniture, or enemy figures.

### 11.4 Searching & Traps *(Requires No Monsters in Line of Sight)*

- **Search for Traps & Secret Doors (1 Action):** Reveals all hidden traps and secret doors within Line of Sight in the hero's current room or corridor.
- **Search for Treasure (1 Action):** Draw 1 card from the Treasure Deck (or claim quest-specific room loot). Only rooms can be searched for treasure, and each room may only be searched once by the party.
- **Jumping & Disarming Traps:**
  - **Springing a Hidden Trap:** Stepping onto an unrevealed trap springs it immediately and ends the figure's current Move action.
  - **Jumping a Revealed Trap:** While moving, a figure may attempt to leap over a revealed trap by rolling `1d6` (on `2–6`, they clear it; on a `1`, they trigger it and end their move).
  - **Disarming a Revealed Trap (1 Action):** While adjacent to a revealed trap, the Dwarf (naturally) or any hero carrying a Toolkit may spend 1 Action to disarm it by rolling `1d6` (Dwarf succeeds on `2–6`; Toolkit succeeds on `4–6`; failing triggers the trap).

### 11.5 Flexible Maps, Multi-Zone Dungeons & Companions

- **Custom Board Layouts:** Quests may omit `layout` to use the classic 26x19 board, or specify a custom `BoardLayout` with arbitrary dimensions, multi-rectangle rooms, explicit internal walls, doorless archways (`openEdges`), non-playable `void` silhouettes, and a visual `theme` (`dungeon`, `cavern`, `crypt`, `outdoor`). Unexplored custom geometry is withheld from clients under fog of war.
- **Multi-Floor / Multi-Zone Quests:** A quest may define multiple named `zones` connected by `transitions` (`stairs`, `portal`, `gate`). When the active hero activates a transition they stand on, the entire living party (and any living companions) transitions together to the destination zone while preserving per-zone state (explored fog, open doors, furniture, traps, and monsters) if the party returns.
- **Companions / Allies:** Escorted allies (such as Sir Ragnar in Quest 2) use fixed Movement (default 4 squares), defend with passive Evasion and Armor, and are moved by their escort after the escort's own turn.

---

## 12. Magic, Spells & Cooldowns

### 12.1 Spellcasting & Cooldown Rules

- **Elemental Schools:** Magic is divided into 4 Elemental Schools (Fire, Water, Earth, Air) containing 3 spells each (12 starter spells total). At the start of a quest, the **Wizard** selects 3 schools (9 spells) and the **Elf** selects 1 school (3 spells).
- **Casting a Spell (1 Action):** A caster may cast any known spell that is not currently on cooldown.
- **Offensive Spell Resolution:** Attack spells use the standard Hit Check (`1d20 + Accuracy vs. Evasion`) and bypass physical Armor completely (applying any bonuses from an equipped Arcane Talisman).
- **Setting & Ticking Cooldowns:** Immediately after casting a spell, place a die or token on the spell card set to its Cooldown value. At the start of the caster's turn, reduce the cooldown on all active spell cards by 1; when a spell reaches 0, it is ready to cast again.
- **Out-of-Combat Reset:** Whenever there are no monsters in Line of Sight, all spell cooldowns automatically reset to 0.

### 12.2 Starter Elemental Spell Lists

#### Fire *(Offense & Area Damage)*

| Spell | Cooldown | Effect |
| --- | --- | --- |
| **Firebolt** | 1 Turn | Ranged attack (`1d20 + Accuracy vs. Evasion`) dealing `2d6` fire damage (ignores Armor). |
| **Courage** | 3 Turns | Target hero in LoS gains `+1 Accuracy` and `+1d6 Power` on melee attacks until no monsters are in LoS. |
| **Fireball** | 4 Turns | Ranged attack against a target and all orthogonally adjacent figures, dealing `3d6` fire damage (ignores Armor). |

#### Water *(Healing & Crowd Control)*

| Spell | Cooldown | Effect |
| --- | --- | --- |
| **Frost Dart** | 1 Turn | Ranged attack dealing `1d6` cold damage (ignores Armor) and reducing the target's Movement by 2 on its next turn. |
| **Veil of Mist** | 3 Turns | Target hero in LoS may move through enemy-occupied squares this turn without being blocked. |
| **Water of Healing** | 4 Turns | Restore 4 HP to yourself or any hero within Line of Sight. |

#### Earth *(Defense & Terrain)*

| Spell | Cooldown | Effect |
| --- | --- | --- |
| **Stone Fist** | 2 Turns | Melee or short-range (2 squares) strike dealing `2d6` physical damage with `+2 Accuracy`. |
| **Rock Skin** | 3 Turns | Target hero in LoS gains `+2 Armor` until the next time they take damage. |
| **Pass Through Rock** | 4 Turns | Target hero in LoS may move through walls on their next Move action (cannot end movement inside a wall). |

#### Air *(Mobility & Disruption)*

| Spell | Cooldown | Effect |
| --- | --- | --- |
| **Wind Blast** | 2 Turns | Ranged attack dealing `1d6` damage (ignores Armor) and pushing the target 2 squares directly away. |
| **Swift Wind** | 3 Turns | Target hero in LoS doubles their Movement for their next Move action. |
| **Tempest** | 4 Turns | Target monster in LoS loses 1 Action on its next turn (no hit roll required). |

---

## 13. Hero Abilities & Cooldowns

### 13.1 Shared Cooldown Rules

- Hero Abilities follow the exact same cooldown tracking as spells: place a die or token on the ability card when used, tick it down by 1 at the start of the hero's turn, and reset all cooldowns to 0 whenever there are no monsters in Line of Sight.
- **0-Turn Cooldown (At-Will / Triggered):** Abilities with a 0-turn cooldown require no timer die and are always available whenever their condition is met (limited to once per turn unless noted otherwise).

### 13.2 Starter Hero Abilities

| Hero | Ability | Cooldown | Effect |
| --- | --- | --- | --- |
| **Barbarian** | **Cleave** | 0 Turns | Once per turn, when you reduce an enemy to 0 HP with a melee attack, immediately make one free melee attack against another adjacent enemy. |
| **Barbarian** | **Reckless Strike** | 3 Turns | *(1 Action)* Make a melee attack with `+2 Accuracy` and `+1d6 Power`, but your Evasion is reduced by 2 until your next turn. |
| **Dwarf** | **Dungeon Delver** | 0 Turns | Disarm adjacent revealed traps on a `2–6` (instead of `4–6`) without needing a Toolkit. |
| **Dwarf** | **Shield Bash** | 3 Turns | *(1 Action)* Make a melee attack (no Off-Hand shield required); on a hit, the target is staggered and loses 1 Action on its next turn. |
| **Elf** | **Nimble Step** | 0 Turns | Once per turn, immediately after making a melee or ranged attack, you may move up to 2 squares for free. |
| **Elf** | **Piercing Shot** | 3 Turns | *(1 Action)* Make a single weapon attack that ignores the target's Armor completely. |
| **Wizard** | **Arcane Focus** | 0 Turns | If you have not moved during your turn, your offensive spells gain `+1 Accuracy`. |
| **Wizard** | **Arcane Surge** | 4 Turns | *(1 Action)* Immediately reduce the active cooldown on all of your other spells by 2 turns. |

---

## 14. Treasure Deck, Campaign Progression & Gold Economy

### 14.1 24-Card Treasure Deck & Deck Handling

- **Keep vs. Reshuffle:** Gold, Gems, Jewels, and Potions are kept in the hero's Backpack until spent or consumed (used potions are discarded for the rest of the quest). Wandering Monster and Hazard cards are shuffled back into the Treasure Deck immediately after resolving.
- **Treasure Deck Cards:**

| Card (Count) | Effect |
| --- | --- |
| **Gold Coins** (4 cards) | Two 15 Gold cards and two 25 Gold cards; add directly to Backpack. |
| **Gems & Jewels** (4 cards) | Two Gem (50 Gold) and two Jewels (50 Gold) cards; worth 50 Gold each in Backpack. |
| **Potion of Healing** (3 cards) | Consumable *(1 Action)*: Restores 4 HP (cannot exceed max HP). |
| **Heroic Brew** (1 card) | Consumable *(Free when used before attacking)*: Gain +1 free Attack Action this turn (allowing up to 3 attacks, or Move + 2 Attacks). |
| **Potion of Strength** (1 card) | Consumable *(Free when used before attacking)*: Gain `+2d6 Power` on your next attack. |
| **Potion of Defense** (1 card) | Consumable *(Free on your turn)*: Gain `+2 Evasion` and `+1 Armor` against all attacks until the start of your next turn. |
| **Wandering Monster** (6 cards) | Immediate Hazard: GM places the quest's Wandering Monster adjacent to the searcher; it immediately makes 1 free Attack (no movement), then acts normally on future GM turns. |
| **Hazard! Arrow / Pit** (4 cards) | Immediate Hazard: Take 1 damage (ignores Armor) and end your turn immediately. |

### 14.2 Starting Hero Loadouts (Quest 1 Baseline)

All heroes start Quest 1 with **0 Gold** and basic starting gear:

- **Barbarian:** Shortsword (`+1 Accuracy`, `+1d6 Power`)
- **Dwarf:** Shortsword (`+1 Accuracy`, `+1d6 Power`)
- **Elf:** Shortsword (`+1 Accuracy`, `+1d6 Power`)
- **Wizard:** Staff (`+1 Accuracy`, `+1d6 Power`, diagonal reach)

### 14.3 Armory & Alchemist Shop Pricing

#### Weapons

| Weapon | Hands | Restriction | Price | Notes |
| --- | --- | --- | --- | --- |
| **Dagger** | 1-Hand | All Heroes | 25 Gold | Cheap backup or throwable sidearm. |
| **Staff** | 2-Hand | All Heroes | 50 Gold | Standard Wizard starting weapon; diagonal reach. |
| **Shortsword** | 1-Hand | Non-Wizard | 150 Gold | Entry-level warrior blade; keeps Off-Hand open. |
| **Spear** | 2-Hand | Non-Wizard | 150 Gold | Entry-level reach weapon; attacks diagonally over allies. |
| **Shortbow** | 2-Hand | Non-Wizard | 200 Gold | Affordable starter ranged option. |
| **Broadsword** | 1-Hand | Non-Wizard | 250 Gold | Premier one-handed melee upgrade (`+1 Accuracy`, `+2d6 Power`). |
| **Crossbow** | 2-Hand | Non-Wizard | 350 Gold | Top-tier ranged weapon (`+2 Accuracy`, `+2d6 Power`). |
| **Greataxe** | 2-Hand | Non-Wizard | 400 Gold | Highest melee damage ceiling (`+3d6 Power`). |

#### Armor, Shields & Accessories

| Item | Slot | Restriction | Price | Notes |
| --- | --- | --- | --- | --- |
| **Padded Robes** | Body | All Heroes | 75 Gold | Light `+1 Evasion` upgrade for casters. |
| **Buckler** | Off-Hand | Non-Wizard | 100 Gold | Affordable `+1 Evasion` pairing for 1-hand weapons. |
| **Leather Armor** | Body | Non-Wizard | 150 Gold | Balanced starter armor (`+1 Evasion`, `+1 Armor`). |
| **Tower Shield** | Off-Hand | Non-Wizard | 250 Gold | Heavy frontline defense (`+2 Evasion`, `+1 Armor`, `-1 Movement`). |
| **Chainmail** | Body | Non-Wizard | 400 Gold | Solid `+2 Armor` without slowing the hero down. |
| **Ring of Protection** | Accessory | All Heroes | 450 Gold | Universal `+1 Evasion` trinket that stacks with any armor. |
| **Arcane Talisman** | Accessory | Wizard / Elf | 500 Gold | Signature caster upgrade (toggleable `+1 Accuracy` or `+1d6 Power` on spells when equipped). |
| **Plate Mail** | Body | Non-Wizard | 750 Gold | Endgame tank armor (`+3 Armor`, `-1 Evasion`, `-1 Movement`). |

#### Consumables & Dungeon Gear

| Item | Restriction | Price | Effect |
| --- | --- | --- | --- |
| **Toolkit** | Non-Dwarf | 150 Gold | Allows any hero to disarm revealed traps on a `4–6` (Dwarf succeeds on `2–6` natively). |
| **Potion of Healing** | All Heroes | 150 Gold | *(1 Action)* Restores 4 HP (cannot exceed max HP). |
| **Potion of Strength** | All Heroes | 200 Gold | *(Free before attacking)* Gain `+2d6 Power` on your next attack. |
| **Potion of Defense** | All Heroes | 200 Gold | *(Free on your turn)* Gain `+2 Evasion` and `+1 Armor` until the start of your next turn. |
| **Heroic Brew** | All Heroes | 250 Gold | *(Free before attacking)* Gain +1 free Attack Action this turn. |

### 14.4 Campaign Progression

- Gold, items, equipment, and titles carry from quest to quest.
- If a quest is **failed** (all heroes fall), the party cannot advance to the next quest in the Quest Book and must retry the failed quest.

---

## 15. Procedural Dungeons & Quest Editor

- **Seeded Procedural Generator (`hqgm/generator.py`):** Generates deterministic, validated, and reachability-checked single-floor or multi-floor quests from a seed, dimensions, room count, layout style (`classic`, `open`, `cavern`), theme (`dungeon`, `cavern`, `crypt`, `outdoor`), difficulty (`easy`, `normal`, `hard`), and win mode (`boss` or `clear`).
- **Visual Quest Editor (`/editor`):** Full browser-based authoring tool supporting all Quest 1-14 mechanics, custom layouts, multi-zone transitions, procedural base-map generation, live validation, JSON save/import/export, and one-click playtesting.

---

## 16. Open / Upcoming Design Modules & Future Expansions

- **Expanded Magic System (Issue #23):** Additional elemental spells, new schools of magic, and deeper caster progression.
- **Procedural Mode UI Surfacing:** Exposing procedural quests directly to players (e.g., Skirmish / Random Quest mode or Endless Delve).
- **Split-Party Multi-Zone Support:** Optional future extension allowing heroes to explore different zones simultaneously.
- **New Campaigns & Monster Archetypes:** Additional quest books, custom themed 3D tilesets per biome, and new enemy types.

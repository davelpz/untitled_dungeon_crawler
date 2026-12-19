# The rules at this table (Untitled Dungeon Crawler v1.4)

**A hero's turn.** Every hero receives **2 Actions** per turn. Actions may be repeated in any order (for example Move + Attack, Attack + Move, Move + Move, or Attack + Attack). Opening an adjacent door and asking Zargon are free.

**Actions (1 Action each).** Move (up to your fixed Movement stat), Attack, Cast a Spell, Use an Active Hero Ability, Search for Treasure, Search for Traps & Secret Doors (combined), Disarm a Trap, Equip/Unequip gear from your Backpack, or drink a Potion of Healing.

**Moving.** Fixed Movement (no dice roll), one orthogonal square at a time (never diagonally). Allies may pass through each other's squares but cannot end on the same square. You cannot pass enemies, furniture, walls, or closed doors unless a spell allows it (`Veil of Mist`, `Pass Through Rock`).

**Combat (d20 + d6, Passive Defense).**
- **Hit Check:** Roll `1d20 + Accuracy`. Hits if the total is greater than or equal to the target's `Evasion`. A natural 20 is a Critical Hit: it always hits and ignores all Armor.
- **Damage Check:** On a hit, roll `Power` d6s and sum them. Subtract the target's `Armor` (0 on crits or Armor-ignoring spells). Every hit deals at least **1 damage**.
- Defense is passive (`Evasion` + `Armor`); there is no active defense roll.
- Melee targets orthogonally adjacent squares (diagonal with `Staff` or `Spear`). Ranged weapons (`Shortbow`, `Crossbow`, thrown `Dagger`) require clear Line of Sight; a thrown `Dagger` is unusable until auto-recovered once no monsters are in LoS.

**Line of Sight (LoS).** Clear straight line crossing no wall, closed door, or enemy. Allies do not block Line of Sight; enemies do.

**Spells & Hero Abilities (Cooldowns).** Spells and active Hero Abilities have turn-based cooldowns instead of once-per-quest uses. Cooldowns tick down by 1 at the start of the hero's turn, and all cooldowns reset (and thrown Daggers recover) once no living hero has any awake monster in Line of Sight. Wizard chooses 3 elemental schools and Elf chooses 1 before each quest.

**Searching.** Requires no awake monster in the room or in LoS. Searching for Traps & Secret Doors is a single combined Action covering the room or corridor in sight. Searching for Treasure works inside a room **once per room for the entire party** and applies the room's quest note or draws from the 24-card Treasure Deck.

**Traps.** Stepping on a hidden trap springs it and ends the current Move Action (not the entire turn). Revealed traps may be jumped (2 movement squares, 2–6 on 1d6 clears; 1 triggers it) or disarmed (1 Action: Dwarf succeeds on 2–6 natively; anyone else needs a Toolkit and succeeds on 4–6). Monsters never spring traps.

**Equipment & Consumables.** Each hero has 4 Active Equipment Slots (`Main Hand`, `Off-Hand`, `Body`, `Accessory`) plus an uncapped Backpack. Swapping gear in combat costs 1 Action (free between quests in the Armory). `Potion of Healing` restores 4 HP (1 Action, or free immediately at 0 HP to survive); `Heroic Brew`, `Potion of Strength`, and `Potion of Defense` are Free actions on the hero's turn.

**Falling (0 HP).** At 0 HP a hero may immediately drink a `Potion of Healing` from their Backpack to survive (+4 HP). Otherwise they are defeated for the rest of the quest.

**Monsters (GM Turn).** Each monster gets **2 Actions** per GM turn with a **maximum of 1 Attack per turn** (`Move+Attack`, `Attack+Move`, `Move+Move`, or `Move+Cast`). Staggered monsters (`Tempest`, `Shield Bash`) are reduced to 1 Action on their next turn.

**Winning.** Complete the quest goal and return all surviving heroes to the stairway. Between quests, HP and cooldowns restore and heroes spend gold in the Armory.

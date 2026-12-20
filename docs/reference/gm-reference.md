# Blade & Sorcery GM Reference (Malakor)

> Originally derived from the artifact-era GM reference and updated for **Blade & Sorcery** (v1.4,
> `docs/GDD.md`). In the local server, `db_get` / `db_write` map to the MCP tools `get_doc` / `write_doc`,
> and dice come from `roll_dice`. Internal store paths (`game/state`, `zargon/questN`, `zargon/deck`) and
> MCP tool names (`zargon_turn`) keep their original identifiers for save compatibility.

Working reference for running the Blade & Sorcery board as Malakor. Read this before the first board write in a chat.

## 1. Coordinates and the fixed board

- The grid is 26 x 19 squares. `x` runs 0-25 left to right and `y` runs 0-18 top to bottom.
- Rooms are rectangles `[x1, y1, x2, y2]`, inclusive. Every square not in a room is corridor. Walls exist between squares of different regions.

| Room | Squares | Room | Squares |
|---|---|---|---|
| A | 1,1-4,3 | L | 1,10-4,13 |
| B | 5,1-8,3 | M | 5,10-6,12 |
| C | 1,4-4,8 | N | 7,10-8,12 |
| D | 5,4-8,8 | O | 1,14-4,17 (stairway room) |
| E | 9,1-11,5 | P | 5,13-8,17 |
| F | 14,1-16,5 | Q | 9,13-11,17 |
| G | 17,1-20,4 | R | 14,13-17,17 |
| H | 21,1-24,4 | S | 17,10-20,12 plus 18,13-20,13 (L-shape) |
| I | 17,5-20,8 | T | 21,10-24,13 |
| J | 21,5-24,8 | U | 18,14-20,17 |
| K | 10,7-15,11 (center) | V | 21,14-24,17 |

- Door keys: `V:x:y` is the edge between (x-1,y) and (x,y). `H:x:y` is the edge between (x,y-1) and (x,y).
- Stairway: the 2 x 2 tile at (1,14)-(2,15). Heroes start there and may share it.
- Melee needs orthogonal adjacency AND no wall or closed door on the shared edge. Check this for every monster attack, the same way the board does for heroes.

## 2. Database documents

### `zargon/questN` (private quest map, owner-only)
`id, name, goal, stairs{x,y}, rock["x,y"...], doors[{x,y,d,key}], blocked[{id,x,y}], furniture[{id,t,x,y,w,h,note?}], monsters[{id,t,x,y,hp?,movement?,accuracy?,power?,evasion?,armor?,name?}], letters{A:[x,y]...}, notes{A:{...}}, wandering`.
Quest notes live in `notes` inside `data/quests/base/questN.json`. The browser cannot read `zargon/questN`: the server reveals rooms, corridors and doors into `game/state` as heroes move, and `game/state.board` holds the public part (`name`, `goal`, `stairs`, `rock`).

### `zargon/deck` (private treasure deck, owner-only)
`quest, note, remaining{cardName: count}, drawn[{round, hero, card}]`. Kept out of `game/state` so the players can't see what is left. Card names: `Gold!`, `Jewels!`, `Gem!`, `Potion of Healing`, `Potion of Strength`, `Potion of Defense`, `Heroic Brew`, `Hazard! (pit)`, `Hazard! (arrow)`, `Wandering Monster` (24 cards in a full deck; text in `data/cards.json`). Reset to the full deck at the start of each quest (minus potions carried by heroes).

### `game/state` (live game)
- `quest, round, phase` (`"heroes"`, `"zargon"` or `"over"`), `order`, `active`, `turn{hero, actionsLeft, moveLeft, moved, attacked, movePhase?, sx, sy}`
- `heroes{id:{x,y,hp,maxHp,movement,accuracy,power,evasion,armor,gold,alive,slots{mainHand,offHand,armor,accessory},backpack[],abilities[],cooldowns{},effects[]}}`
- `monsters{id:{id,t,x,y,hp,maxHp,movement,accuracy,power,evasion,armor,name,actionsPenalty?,movePenalty?,skipsThisTurn?,effects[]}}`: revealed and alive monsters only.
- `doors{key:"closed"|"open"}`, `furniture{}`, `blocked{}`, `rooms{A:true}`: what has been revealed.
- `seenCells["x,y"]`: corridor squares a hero has had in line of sight. With `rooms` it is the
  explored area; the board covers everything else in fog of war.
- `seenM[]`: monster ids ever revealed. `dead[]`: killed monster ids.
- `pending[]`: retained in schema for legacy saves; v1.4 defense is passive (`Evasion` + `Armor`), so monster attacks resolve immediately unless a hero drops to 0 HP while holding a `Potion of Healing` (save-at-death prompt).
- `allies{id:{id,name,x,y,hp,maxHp,evasion,armor,movement,escort,alive,safe?}}`: Quest 2's Sir Ragnar.
  `escort` is the hero who moves him; `safe` once he stands on the stairway.
- `requests[{hero, kind, round, x, y}]`: kind is `other`, `ruling`, or `spell` (searches resolve automatically on the server).
- `items{hero:[...]}`, `itemsUsed{hero:[...]}`
- `reveal{id, card, deck, hero, caption, ts}`: the card shown big on the shared screen (see section 6a).
- `note{id, title, text, gold, hero, ts}`: a quest-note parchment scroll shown on the shared screen (see section 6b).
- `fx{id, ts, ev[...]}`: combat and spell animations to play (see section 4a).
- `dice{label, ...}`: shown in the dice tray.
- `log[{r, m, z?, h?}]`: `z` = Malakor line (red), `h` = round divider (gold).
- `rev`, `by`, `zargonDone`, `won`
- `notesTaken[]`: quest-note letters whose `once` treasure has been taken, so a second search finds nothing.

## 3. Write rules (important)

- Always `db_get` first, then `db_write` op `merge` with `ifVersion` set to the version you read.
- Set `rev` to current rev + 1 and `by` to "zargon". The board ignores its own echoes by rev, so your rev must be higher. (Local server: `write_doc` does this for you.)
- Merge deep-merges objects, but **arrays replace wholesale**. To append to `log`, `pending`, `items`, `dead` and so on, send the full new array.
- **Deep merge keeps old keys.** When you replace an object such as `reveal`, `note` or `fx`, send every one of its keys, with `0`, `""` or `null` for the ones you don't need. A key you leave out keeps its old value. (22 Nov 2026: a "no secret doors" scroll showed "+84 gold" left over from the previous note.)
- To delete a key inside a merge (for example removing a monster), send `{"monsters": {"or3": {"__delete__": true}}}`.
- On a 409 version conflict, the board was writing at the same moment. Re-read and resend. If the players are mid-turn, write only the fields you need, so you don't clobber their moves.
- Keep the log to roughly the last 30-40 entries when you rewrite it.
- When a monster dies outside a hero attack (spell, Genie), delete it from `monsters` and append its id to `dead`.

## 4. Malakor's turn procedure (`zargon_turn`)

`get_situation` gives each monster's reachable targets, and one `zargon_turn` call executes every monster's 2 Actions with moves and attacks checked, `1d20 + Accuracy vs Evasion` and `Xd6 - Armor` rolled, `fx`, `dice`, log and `zargonDone` written, and the next round started.

**One ZT per Malakor turn.** Plan every monster's move and attack at once and submit them in a single `zargon_turn` call. If a hero falls to an earlier attack, remaining attacks against that hero are skipped automatically.

1. Read the situation. Note each hero's position, HP, Evasion, Armor, and adjacent squares. Check monster `actionsPenalty` (staggered = 1 Action), `movePenalty` (chilled), and `skipsThisTurn`.
2. Each monster has 2 Actions per turn (max 1 Attack: Move+Attack, Attack+Move via `afterTo`, double-Move up to 2x Movement, or Move+Cast via `cast`). Movement is fixed (`movement` squares). Monsters are blocked by walls, closed doors, furniture, blocked squares, rock and heroes; they may pass through another monster's square but not stop on it. A fallen hero does not block. Move monsters in front first so the ones behind can follow.
3. Pick a destination orthogonally adjacent to a target with no wall between them. Default target is the lowest-HP hero it can reach. Prefer holding doorways and choke points.
4. Combat uses `1d20 + Accuracy vs Evasion` (natural 20 = Critical Hit, doubling damage dice; natural 1 = automatic miss). On a hit, roll `Power` d6 and subtract target `Armor` (minimum 1 damage). Defense is passive: no defense roll is needed.
5. If nothing can attack, still call `zargon_turn(actions=[], narration=...)` so the round advances. The board auto-skips Malakor's turn only when no monsters are on the board at all.

If a hero drops to 0 HP while holding a `Potion of Healing`, the board prompts them immediately to drink it (`+4 HP`) to survive.

## 4a. Combat animations (`fx`)

Every open board plays a new `fx.id` once: a two-stage Hit Check (`d20 + Acc vs Evasion`) followed by a 3D red `d6` Damage Roll (`Xd6 - Armor`) on hits, while on the board the attacker lunges or fires a spell projectile at the target, the target flashes, floating damage/status/trait callouts (`-5`, `MISS`, `CRIT`, `CLEAVE!`, `NIMBLE STEP!`, `STAGGERED!`) rise, and a killed monster cracks and bursts. Animations wait while a card reveal or quest-note scroll is on screen, and start when it closes.

- The server writes `fx` for hero attacks (`attack`), monster attacks (`mattack`), and spells (`spell`, `area`).
- Shape: `{"id": "z<new rev>", "ts": "$now", "ev": [event, ...]}`. Use a new id every time. A board that sees it more than 60 s late skips it.

## 5. Resolving requests

Searches for treasure, traps, and secret doors resolve automatically on the server when the player clicks the button (`resolve_request` handles open questions, rulings, or manual spell requests):

- **Treasure:** if the room has a quest note, apply it and show a `note` scroll (section 6b). The first searcher gets it (`notesTaken`), then the room is empty. Otherwise the server draws from `zargon/deck`. Gold, jewels, gems and potions leave the deck; Wandering Monster and Hazard cards stay in the deck. Every deck draw sets `reveal` (section 6a).
- **Hazard:** the searcher loses 2 HP and their turn ends.
- **Wandering monster:** uses the quest's wandering monster type, placed adjacent to the searcher, attacking immediately with `d20 + Acc vs Evasion` and `Xd6 - Armor`.
- **Secret doors and traps:** checked against `secretDoors` and `traps` in `zargon/questN`, shown with a `note` scroll.
- A monster-only quest note (for example the Tomb Guardian) does not count as a treasure note, so draw a card.
- Clear `requests` when resolved and log the result.

## 6. Spells, abilities, potions and buffs

`cast_spell`, Hero Abilities, and `use_item` are handled by the server, and the board provides the action bar, spell picker, and hero popup Use / Give buttons. Buffs and debuffs live in an `effects` list on each figure and tick down automatically.

- Full card text for hero spells, Hero Abilities, Dread spells, treasure, armory and artifacts is in `data/cards.json`.
- The caster must see the target (centre-to-centre line not crossing walls, closed doors, heroes or monsters; touching a corner is fine).
- **Cooldowns:** Hero spells are reusable on cooldown (`cooldowns` map on the hero; 0-turn cantrips can be cast every turn, higher-tier spells have 1-3 round cooldowns). Hero Abilities (1 passive + 1 active cooldown ability per hero) follow the same cooldown tracker.
- **Default elemental split:** the Wizard takes Fire, Water and Air; the Elf takes Earth.
- **Potion of Healing:** restores `+4 HP`, up to `maxHp`, usable any time including at the moment of death. Moves from `items` to `itemsUsed`.
- A hero may give a potion to another hero on the giver's turn.
- **Fallen heroes:** when a hero hits 0 HP (and does not drink a `Potion of Healing`), `hp: 0, alive: false`. To revive, set `alive: true` and the new `hp`. The board handles the token animation, fallen banner, and revival visual automatically.

## 6a. Card art and reveals

The board shows card art from its own files: `web/cards/<deck>/<slug>-<year>.svg`, where deck is `treasure`, `spells`, `abilities`, `dreadSpells`, `armory` or `artifacts` (generated by `scripts/make_cards.py`). The board maps a card's display name to its SVG file automatically, so state fields keep using plain card names exactly as in `data/cards.json`.

- **Hero popup:** shows equipped gear (4 Active Equipment Slots + Backpack), Hero Abilities, every item (used ones stamped USED), and spell cards per school with live cooldown badges. Tapping a card opens it full size.
- **Reveal:** writing `reveal` makes every open board flip the card over and hold it for 12 seconds (or until clicked). The "Last card" button in the sidebar shows it again.
- Shape (send every key): `{"id": "r<new rev>", "card": "<name>", "deck": "<deck>", "hero": "<hero id or null>", "caption": "<one line>", "ts": "$now"}`.
- **Treasure draws reveal themselves** on the server when a search resolves. Use `Hazard! (pit)` or `Hazard! (arrow)` as the card name so the right hazard shows.
- Caption: one short, in-world line, for example `"The Elf finds a Potion of Healing"` or `"Malakor casts Fear on the Dwarf"`. Never put secret quest info in it.
- Put the reveal in the same merge as the rest of the result so the card and state change land together. The board shows the card first and plays any `fx` after it closes.

## 6b. Quest-note scroll (`note`)

Writing `note` makes every open board unroll a parchment scroll with the text and hold it about 10 s (or until someone clicks). The "Last note" button in the sidebar shows it again.

- Shape (send every key, see section 3): `{"id": "n<new rev>", "title": "<short heading>", "text": "<one or two in-world sentences>", "gold": <number, 0 when none>, "hero": "<hero id or null>", "ts": "$now"}`. New id every time; a board that loads more than 45 s later won't replay it. The "+N gold" line shows only when `gold` is above 0.
- Use it for every quest-note search result: gold finds, empty chests, junk, searches for secret doors or traps that find nothing, and other read-aloud flavor (spoken in Vaelen's or Malakor's voice as appropriate). Paraphrase the quest book in your own words. Only reveal what the searcher actually finds.
- Put it in the same merge as the gold change, `requests: []` and the log line.

## 7. Stats (Blade & Sorcery v1.4)

### Monsters (`data/monsters.json`)

| Monster | HP | Move | Acc | Power | Evasion | Armor |
|---|---|---|---|---|---|---|
| Goblin | 4 | 8 | +1 | 1d6 | 11 | 0 |
| Skeleton | 5 | 6 | +1 | 1d6 | 10 | 1 |
| Zombie | 6 | 4 | +0 | 2d6 | 8 | 0 |
| Orc | 7 | 6 | +2 | 2d6 | 10 | 1 |
| Abomination | 9 | 6 | +2 | 2d6 | 10 | 2 |
| Mummy | 10 | 4 | +2 | 2d6 | 9 | 2 |
| Dread Warrior | 11 | 6 | +3 | 3d6 | 11 | 2 |
| Gargoyle | 14 | 6 | +3 | 3d6 | 10 | 3 |
| Dread Sorcerer | 11 | 6 | +3 | 2d6 | 11 | 1 |

### Heroes (Base unequipped stats, `data/heroes.json`)

| Hero | Role | HP | Move | Acc | Power | Evasion | Armor | Starting Gear | Abilities |
|---|---|---|---|---|---|---|---|---|---|
| Barbarian | Heavy Brawler | 14 | 6 | +3 | 2d6 | 10 | 0 | Shortsword | Cleave, Reckless Strike |
| Dwarf | Sturdy Tank | 12 | 5 | +3 | 1d6 | 10 | 1 | Shortsword | Dungeon Delver, Shield Bash |
| Elf | Agile Skirmisher | 10 | 7 | +4 | 1d6 | 12 | 0 | Shortsword (Earth spells) | Nimble Step, Piercing Shot |
| Wizard | Glass-Cannon Caster | 8 | 6 | +2 | 1d6 | 11 | 0 | Staff (Fire/Water/Air spells) | Arcane Focus, Arcane Surge |

Equipped weapons and armor add modifiers on top of base stats. Heroes have fixed `Movement` (no movement dice) and 2 Actions per turn.

## 8. Setting up a new quest

1. Render the quest map page from the Quest Book PDF at 200 dpi. Find the 26 x 19 grid lines and cell size.
2. Transcribe doors, blocked squares, furniture (with footprint), monsters and letters into `data/quests/base/questN.json`. Rock = corridor squares and rooms that are shaded on the map.
3. Draw the transcription over the original map and send it to Dave as a check image before loading.
4. Load via `load_quest(N)` or the board's Quest Book. Gold and carried potions carry over from the previous quest, and `zargon/deck` resets to the full 24-card deck minus carried potions.

## 9. Quest 1 notes (The Trial), for reference

- A: weapons rack, broken junk, nothing useful.
- B: chest is empty.
- C: the mummy guarding Fellmarg's tomb (the Tomb Guardian) has boosted boss stats.
- D: first treasure search finds 84 gold.
- E: first treasure search finds 120 gold.
- Wandering monster: Orc. No traps or secret doors.
- Goal: kill Verag (gargoyle), then all heroes return to the stairway.

## 10. Notes

- Animation speed: one `SLOW` constant in `web/js/board/core.js` plus `--slow` in `web/css/board.css`. Change both together.
- Updating the board page: the board lives in `web/` in the `untitled_dungeon_crawler` repo.

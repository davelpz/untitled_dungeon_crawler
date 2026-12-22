# AGENTS.md: working in Blade & Sorcery (`untitled_dungeon_crawler`)

You are building **Blade & Sorcery** (forked from `hq_gamemaster`): a local dungeon-crawler tabletop server
(2D board + 3D Three.js board + phone controller + game store + MCP tools) where the AI acts as **Malakor**
(the Game Master) and **Vaelen** narrates quests. The Python package remains `hqgm` and internal store/MCP
names (`zargon/questN`, `zargon/deck`, `zargon_turn`, `phase: "zargon"`, `zargonDone`, `autoZargon`) stay
intact for compatibility with existing saves and tools.

Read these first, in order:
1. `docs/GDD.md` (the authoritative Blade & Sorcery v1.4 ruleset: 2 Actions, fixed Movement, d20+d6 combat,
   passive Evasion/Armor defense, 4 Active Equipment Slots + Backpack, cooldown spells, Hero Abilities)
2. `docs/REQUIREMENTS.md`
3. `docs/DESIGN.md`
4. `docs/MILESTONES.md`
5. `docs/reference/gm-reference.md` (schema and GM procedures reference)
6. `docs/reference/questbook.md` when working on a quest (mapped into `data/quests/base/questN.json`;
   `data/sets.json` lists the game sets).

## Run & Verify

```
.venv\Scripts\python -m hqgm --open                 # board at http://127.0.0.1:8765/, MCP at /mcp
.venv\Scripts\python -m pytest --ignore=tests/ui -q # fast unit & integration suite (seconds)
.venv\Scripts\python -m pytest tests/ui/test_gameplay.py  # one Playwright UI test file (run UI suites sequentially)
.venv\Scripts\ruff check hqgm tests scripts         # lint (config in pyproject.toml)
.venv\Scripts\mypy hqgm                             # type check the whole package
.venv\Scripts\python scripts/check_js.py            # ESLint + TypeScript checker on web/js (needs Node.js)
.venv\Scripts\python scripts/quest_generate.py --seed 42 --floors 2  # procedural quest generator CLI
```

Note on Playwright UI tests: run `tests/ui/` test files sequentially (never two Playwright pytest processes at
once, as they contend on local ports/browsers). `test_3d_board.py` uses SwiftShader software rendering.

## Git and GitHub

The repo is on GitHub (private): https://github.com/davelpz/untitled_dungeon_crawler, default branch `main`.

- Commit and push only when Dave explicitly asks.
- Never commit or modify the untracked `docs/Game Design Document - Untitled Dungeon Crawler.docx`.
- CI (`.github/workflows/ci.yml`) runs `ruff`, `mypy`, `pytest -m "not ui"`, `scripts/check_js.py`, and
  `smoke`-marked browser tests. Run the full relevant test suite locally before finishing a task.

## Versioning

`__version__` in `hqgm/__init__.py` is the single source of truth (`pyproject.toml` reads it; `hqgm/version.py`
formats the build label). Follows semantic versioning (`0.5.0`); bump only when Dave asks or for a release.

## Conventions

- **Comments:** Every module gets a docstring stating what it owns and what it does not; non-obvious functions
  explain why, not only what.
- **No em dashes** in docs, comments, or UI strings.
- **Schema & saves:** Keep existing JSON field names (`game/state`, `zargon/questN`, `zargon/deck`). Add new
  fields to `hqgm/rules/schema.py` (TypedDicts) and `hqgm/quests.py` (validator). If old saves need migration,
  add a step in `hqgm/migrations.py`, bump `STATE_SCHEMA` / `CAMPAIGN_SCHEMA` in `hqgm/rules/__init__.py`, and
  test it in `tests/test_migrations.py`.
- **Store semantics:** Deep merge, arrays replace, `{"__delete__": true}` deletes, integer versions.
- **Randomness:** All randomness goes through `hqgm/dice.py` (or seeded `random.Random` in `hqgm/generator.py`).
  Never roll game outcomes in the browser.
- **Pure rules & layering:** `hqgm/rules/` functions are pure over plain dicts (no I/O). `geometry`, `reveal`,
  `figures`, and `schema` form the bottom layer. List every new `hqgm/rules/` module in `hqgm/rules/__init__.py`
  (`tests/test_rules_package.py` enforces this). Keep functions under 20 branches (`ruff` C901).
- **Flexible maps & multi-zone quests:** Board geometry lives in `hqgm/board.py` (`BoardLayout`, `layout_for`)
  and `web/js/layout.js` (`setLayout`). Multi-zone quests use `hqgm/rules/zones.py` (`active_zone_quest`,
  `change_zone`); procedural quests use `hqgm/generator.py`. Quests without `layout` or `zones` remain 100%
  backwards-compatible with the classic 26x19 single-zone board.
- **Secrecy / fog of war:** Never send `notes`, deck `remaining`, inactive `zones` snapshots, unexplored custom
  `layout` rooms/walls/void, or unexplored `transitions` to browsers (`hqgm/server.py` `browser_view` and
  `project_public_board`). Add a test for every new browser-visible path.
- **Server-computed options:** The browser computes no rules. All highlights, reachability, attacks, spells,
  abilities, and zone transitions come from `S.options` (`hqgm/rules/options.py`).
- **Actions & content:** A new action is one handler + one `REGISTRY` entry in `hqgm/actions.py`. Heroes
  (`data/heroes.json`), monsters (`data/monsters.json`), and cards (`data/cards.json`) are data-driven via
  `hqgm/roster.py` and `hqgm/cards.py` (`@item`, `@hero_spell`, `@dread_spell`, `@ability`). Compare card names
  with `cards.norm`.
- **Frontend UI:** Plain HTML/CSS/ES modules, no bundler, no framework. Shared pure helpers live in
  `web/js/shared.js`; shared board state lives on `ui` in `web/js/board/core.js`. Never import `main.js`
  (use `requestRender()` / `safeRender()`). `SLOW` in `web/js/board/core.js` and `--slow` in `board.css` change
  together.
- **3D models:** Listed in `web/models/models.json`; use `scripts/shrink_model.py` and
  `scripts/make_portraits.py` when adding figures, furniture, board pieces, or decor (`tests/test_server.py`
  verifies coverage).
- **Rules precedence:** `docs/GDD.md` (v1.4) and Dave's quest book win over legacy HeroQuest rules. If
  something is ambiguous or missing, ask Dave rather than inventing it.

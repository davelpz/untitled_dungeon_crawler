# CLAUDE.md: working in Blade & Sorcery (`untitled_dungeon_crawler`)

You are building **Blade & Sorcery** (forked from `hq_gamemaster`): a local dungeon-crawler tabletop server
(board + game store + MCP tools) where Claude acts as **Malakor** (the Game Master) and **Vaelen** narrates
quests. The Python package remains `hqgm` and internal store/MCP names (`zargon/questN`, `zargon/deck`,
`zargon_turn`, `phase: "zargon"`, `zargonDone`, `autoZargon`) stay intact for compatibility with existing
saves and tools. Read these first, in order:

1. `docs/GDD.md` (the authoritative Blade & Sorcery v1.4 ruleset: 2 Actions, fixed Movement, d20+d6 combat,
   passive Evasion/Armor defense, 4 Active Equipment Slots + Backpack, cooldown spells, Hero Abilities)
2. `docs/REQUIREMENTS.md`
3. `docs/DESIGN.md`
4. `docs/MILESTONES.md`
5. `docs/reference/gm-reference.md` (the schema and GM procedures reference)
6. `docs/reference/questbook.md` when working on a quest: the text of all 14 quests (parchment, notes,
   special monsters, wandering monster), mapped into `data/quests/base/questN.json` (an expansion's quest
   book gets its own folder; `data/sets.json` lists the game sets).

## Run

```
py -3.12 -m venv .venv          # Windows (any 3.11+, e.g. py -3.11); python3 -m venv .venv elsewhere
.venv\Scripts\pip install -r requirements-dev.lock; .venv\Scripts\pip install -e . --no-deps   # locked versions
.venv\Scripts\pip install -e ".[voice]"; .venv\Scripts\python scripts\get_voice.py   # optional server voice
.venv\Scripts\python -m hqgm --open        # board at http://127.0.0.1:8765/  MCP at /mcp
.venv\Scripts\python -m pytest -m "not ui"  # the quick run (seconds): everything but the browser tests
.venv\Scripts\python -m pytest             # everything, with the browser tests (minutes; Playwright)
.venv\Scripts\python -m pytest tests\ui\test_spell_fx.py   # one topic of browser tests
.venv\Scripts\ruff check hqgm tests scripts  # lint (config in pyproject.toml)
.venv\Scripts\mypy                           # type check the whole package (pyproject.toml)
npm ci; .venv\Scripts\python scripts\check_js.py   # ESLint + TypeScript checker on web/js (needs Node.js)
.venv\Scripts\python scripts\smoke_mcp.py  # with the server running (it seeds game/state itself since M3)
```

Dependencies (issue #129): `pyproject.toml` has the ranges, `requirements.lock` / `requirements-dev.lock` the exact
versions (CI installs the dev lock). To upgrade, change the range if needed, run the `uv pip compile` command at the
top of each lock file, and open a PR; the weekly CI job "newest" says when the newest versions in range still pass.
Claude Desktop's relay runs from `.venv` and locks files: quit Desktop before installing into `.venv`.

For live MCP testing from Claude Code: `claude mcp add --transport http heroquest http://127.0.0.1:8765/mcp`.

## Git and GitHub

The repo is on GitHub (private): https://github.com/davelpz/untitled_dungeon_crawler, default branch `main`.

- Every change goes on a feature branch off an up-to-date `main` (`git checkout main; git pull; git checkout
  -b <topic>`, e.g. `refactor/figures-module`, `fix/spear-trap-reroll`). Never commit to `main` directly.
- Commit only when Dave says so. Then push the branch and open a pull request with `gh pr create`; say what
  changed and how it was checked, and close the issue it fixes (`Closes #4`).
- Dave merges pull requests. Do not merge one unless he asks.
- CI (`.github/workflows/ci.yml`) runs ruff, mypy and `pytest -m "not ui"` on Python 3.11 and 3.12 for every
  pull request, and the JavaScript checks (`scripts/check_js.py`) with the few browser tests marked `smoke`. The
  other browser tests are not in CI: run the full suite locally before saying a PR is ready.
- Refactoring work is tracked as GitHub issues labelled `refactor`.

## Versioning

The version is `__version__` in `hqgm/__init__.py`, the one place it is written (pyproject.toml reads it).
The board shows it with the git commit (the title screen, under the 2D sidebar), the server prints it at
start, and Claude's `get_situation` returns it as `build`; "changed" in it means the server runs uncommitted
code. `hqgm/version.py` builds that label.

- The version follows semantic versioning (`0.5.0` as of the Blade & Sorcery v1.4 rebrand); bump the patch or minor version when Dave asks or for a release.
- After a release bump on `main`, tag the merge (`git tag v0.5.0; git push origin v0.5.0`) and optionally make a release (`gh release create v0.5.0 --generate-notes`).

## Conventions

- Comment code thoroughly: every module gets a docstring that says what it owns and what it does not;
  every non-obvious function says why, not only what. Dave reads the code.
- No em dashes in docs, comments or UI strings.
- Keep JSON field names from the reference doc (`game/state`, `zargon/questN`, `zargon/deck`). Saves and
  the board depend on them. Add fields; do not rename them without a migration.
- A new field in game/state, the campaign or a quest file goes into `hqgm/rules/schema.py` (the TypedDicts
  mypy checks the rules against; a quest field also goes into `hqgm/quests.py`'s checks). If old saves need
  it, add a step to `hqgm/migrations.py`, bump `STATE_SCHEMA` / `CAMPAIGN_SCHEMA` in
  `hqgm/rules/__init__.py`, and test the step (`tests/test_migrations.py`).
- Store semantics are fixed: deep merge, arrays replace, `{"__delete__": true}` deletes, integer versions.
- All randomness goes through `hqgm/dice.py`. Never roll in the browser for anything new.
- Rules code is pure functions over plain dicts or pydantic models, no I/O, unit tested.
- A function over 20 branches fails `ruff check` (C901, issue #128): split it along its seams (the checks, the
  profile, the effect; one builder per section) rather than adding to an ignore.
- Rules layering: `hqgm/rules/figures.py` (who stands where, what blocks a square, one-square step checks,
  line of sight, `label()`) sits at the bottom with `geometry` and `reveal`, below every other rules module.
  Import at the top of the module; a function-level import means a cycle, so fix the layering instead.
  Never import another module's `_private` name: make it public if it is shared.
- A new action is one handler and one line in `REGISTRY` (`hqgm/actions.py`).
- Content is data. Heroes (`data/heroes.json`) and monster types (`data/monsters.json`) are read through
  `hqgm/roster.py`; rules code never names a hero or monster id (ask `roster.has_ability`, `spell_schools`,
  `has_tag`). Card properties live in `data/cards.json` (`cards.flag`); a card's behaviour is one handler
  registered by name (`@item` in `rules/items.py`, `@hero_spell` / `@dread_spell` in `rules/spells.py`).
  Compare card names with `cards.norm` (curly or straight apostrophes).
- Tests are named by topic (`test_spells.py`, `test_search.py`), not by milestone. Shared helpers for the
  rules tests are in `tests/rigs.py`; the `rig` fixture (scripted dice) is in `tests/conftest.py`.
- The browser tests are in `tests/ui/` (issue #160), one file per topic: `test_gameplay.py`, `test_3d_board.py`,
  `test_spell_fx.py`, `test_screens.py`, `test_voice_and_audio.py`. `tests/ui/conftest.py` has the `page` fixture and
  marks every test there `ui`; their shared helpers are in `tests/ui/ui_helpers.py`. To wait on the board's module
  state use `wait_until` there: `page.wait_for_function` takes a promise for true and does not wait (issue #163).
- Never send `notes`, deck `remaining` or (from M3) the quest map to a browser. Add a test for every new path.
- The board computes no rules. What it highlights and enables comes from `S.options` (`hqgm/rules/options.py`,
  built from game/state alone and added on the way to the browser). A new action or card that the board
  offers gets its option there, with a test in `tests/test_options.py`.
- UI: plain HTML/CSS/JS, no bundler, no framework. The board is ES modules in `web/js/board/` (`main.js` is
  the entry; `core.js` holds the shared state). State more than one module changes lives on `ui` in core.js
  (a module cannot assign another module's exported `let`). Never import main.js: redraw with `requestRender()`
  or `safeRender()` from core.js (issue #127; `scripts/check_js.py` refuses the import). Keep the artifact look. `SLOW` in
  `web/js/board/core.js` and `--slow` in board.css change together.
- MCP SDK is v2: `from mcp.server.mcpserver import MCPServer` (FastMCP was renamed). Check the installed
  SDK before using an API from memory.
- MCP tool results: return dicts with `ok`, and on failure an `error` code plus a message that tells
  Claude how to fix the call. Tools must be plain functions over the store so a future in-process
  API agent can call them too.
- Card names in state are display names exactly as in `data/cards.json`; the board maps them to
  `web/cards/<deck>/<slug>-<year>.svg` itself.
- Rules questions: `docs/GDD.md` (v1.4) and Dave's quest book win over legacy HeroQuest rules. If something is
  missing (card text, a stat), leave a TODO and ask Dave rather than inventing it.

## Adding a 3D model

The 3D board (DESIGN.md section 3.1) draws each figure, furniture piece and board piece from a model listed in
`web/models/models.json`. A new hero, monster type, named character or furniture type needs one
(`tests/test_server.py` checks heroes, monster types and the quests' furniture); without it the 3D board
draws a lettered stand-in or a box.

1. Dave makes the model (image-to-3D, Tripo): the whole figure on its base, facing the front, in the same
   painted style as the rest; furniture and board pieces facing +z with their length left to right. Our own
   art only, never a copy of the official miniatures. The source GLB goes in `data/` (git ignores `*.glb`
   there).
2. Shrink and list it (needs Node.js; the first run downloads gltf-transform with npx):
   ```
   .venv\Scripts\python scripts\shrink_model.py "data\<file>.glb" <id> --kind figure --height 1.0
   .venv\Scripts\python scripts\shrink_model.py "data\<file>.glb" <type> --kind furniture --height 0.6 [--repeat N] [--wall] [--fill] [--shrink]
   .venv\Scripts\python scripts\shrink_model.py "data\<file>.glb" <piece> --kind board
   .venv\Scripts\python scripts\shrink_model.py "data\<file>.glb" <id> --kind decor --height 0.5 [--wall]
   ```
   `<id>` is the hero id, monster type, ally id, or a named monster's name in lower case with `_` for spaces
   (`witch_lord`). It writes `web/models/...` (aim for 3 to 5 MB; `--ratio` keeps more or fewer triangles)
   and adds or updates the line in `models.json`, whose `_comment` explains the fields.
3. Ctrl+F5 and look at it in 3D next to the others; adjust `height` in `models.json` by eye.
4. A figure also needs its portrait for the phone page: with the server running,
   `.venv\Scripts\python scripts\make_portraits.py <id>` writes `web/portraits/<id>.webp` (no id: all of them).
5. A new board piece also needs its drawing code in `web/js/board3d/` (look for `pieces.`). A new `decor` piece
   (room dressing: `--wall` for a hanging, otherwise a heap for a corner) needs nothing more; the board picks
   it up. Prompt for the object alone, never "on a wall", or the image tool paints the wall in too.

The floor and wall textures are seamless square pictures in `web/models/textures/` (JPEG, 1024 pixels;
`PAINTED` in `web/js/board3d/dungeon.js` says how many squares each covers). Replace one with a picture of the same name.

## Definition of done for a milestone

Tests green (the full suite, browser tests included; CI green on the PR), `ruff check` and `mypy` clean,
smoke test passes, the board still plays a full hero turn and a Malakor turn in both views (2D and 3D;
`tests/ui/` covers both), docs updated
(MILESTONES.md status line, DESIGN.md if the design changed, MALAKOR_PROJECT_INSTRUCTIONS.md if tools changed).

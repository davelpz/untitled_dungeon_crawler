"""Quest Editor HTTP routes (Phase 4 of issue #24): serve /editor and provide validation, procedural
generation, load/save of custom quests, and one-click playtesting into the live game store.

What this module owns: ``/editor`` and ``/api/editor/*`` endpoints registered on the FastAPI app.
What it does not own: quest validation rules (hqgm.quests), procedural generation (hqgm.generator),
or live game rules (hqgm.rules).
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

from . import cards, quests, roster
from .generator import (
    DIFFICULTIES,
    STYLES,
    THEMES,
    WIN_MODES,
    GenConfig,
    generate_quest,
    is_solvable,
)
from .rules import events as event_rules
from .rules import intents
from .rules import items as item_rules
from .rules.schema import Quest
from .store import DocStore, Write

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
QUESTS_DIR = ROOT / "data" / "quests"
CUSTOM_DIR = QUESTS_DIR / "custom"

_SAFE_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,60}$")


def _safe_quest_path(rel: str) -> Path | None:
    """Resolve a relative path strictly inside ``data/quests/``, or None if invalid/escaping."""
    if not rel or rel.startswith("/") or rel.startswith("\\") or ".." in rel.split("/") or ".." in rel.split("\\"):
        return None
    target = (QUESTS_DIR / rel).resolve()
    try:
        target.relative_to(QUESTS_DIR.resolve())
    except ValueError:
        return None
    if target.suffix != ".json":
        return None
    return target


def _list_quests() -> list[dict[str, Any]]:
    """List available quest JSON files from ``data/quests/base`` and ``data/quests/custom``."""
    out: list[dict[str, Any]] = []
    for folder in ("base", "custom"):
        d = QUESTS_DIR / folder
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                out.append({
                    "path": f"{folder}/{f.name}",
                    "folder": folder,
                    "id": data.get("id"),
                    "name": data.get("name") or f.stem,
                })
            except Exception:
                continue
    return out


def _loot_items() -> list[str]:
    """Carryable card names for chest/treasure notes (armory, artifacts, and usable treasure potions)."""
    all_c = cards.all_cards()
    names: set[str] = set()
    for deck in ("armory", "artifacts"):
        for c in all_c.get(deck, []):
            if isinstance(c, dict) and c.get("name"):
                names.add(str(c["name"]))
    for c in all_c.get("treasure", []):
        if isinstance(c, dict) and c.get("name") and cards.norm(str(c["name"])) in item_rules.ITEMS:
            names.add(str(c["name"]))
    return sorted(names)


def _dread_spells() -> list[str]:
    all_c = cards.all_cards()
    return sorted({str(c["name"]) for c in all_c.get("dreadSpells", []) if isinstance(c, dict) and c.get("name")})


def _sanitize_filename(raw: str) -> str:
    stem = re.sub(r"\.json$", "", (raw or "").strip().lower())
    stem = re.sub(r"[^a-z0-9_-]+", "_", stem).strip("_")
    if not stem or not _SAFE_NAME.match(stem):
        stem = "custom_quest"
    return f"{stem}.json"


def _cfg_from_body(body: dict[str, Any]) -> GenConfig:
    """Parse a :class:`GenConfig` from camelCase or snake_case JSON fields."""
    def pick(a: str, b: str, default: Any) -> Any:
        v = body.get(a)
        if v is None:
            v = body.get(b)
        return default if v is None else v

    return GenConfig(
        seed=int(body.get("seed", 1)),
        width=int(body.get("width", 18)),
        height=int(body.get("height", 14)),
        room_count=int(pick("roomCount", "room_count", 6)),
        style=str(body.get("style", "classic")),
        theme=str(body.get("theme", "dungeon")),
        difficulty=str(body.get("difficulty", "normal")),
        floors=int(body.get("floors", 1)),
        trap_density=float(pick("trapDensity", "trap_density", 0.25)),
        treasure_density=float(pick("treasureDensity", "treasure_density", 0.35)),
        win_mode=str(pick("winMode", "win_mode", "boss")),
        quest_id=int(pick("questId", "quest_id", 100)),
        name=(str(body["name"]).strip() or None) if body.get("name") else None,
    )


def register_editor_routes(app: FastAPI, store: DocStore) -> None:
    """Register ``/editor`` and ``/api/editor/*`` on ``app``."""

    @app.get("/editor")
    async def editor_page() -> FileResponse:
        return FileResponse(WEB / "editor.html", headers={"Cache-Control": "no-cache"})

    @app.get("/api/editor/meta")
    async def editor_meta() -> JSONResponse:
        return JSONResponse({
            "furniture": sorted(quests.FURNITURE),
            "themes": list(THEMES),
            "styles": list(STYLES),
            "difficulties": list(DIFFICULTIES),
            "winModes": list(WIN_MODES),
            "noteKinds": sorted(quests.NOTE_KINDS),
            "transitionKinds": sorted(quests.TRANSITION_KINDS),
            "whenKinds": list(quests.WHEN_KINDS),
            "statueStates": list(quests.STATUE),
            "effects": list(event_rules.EFFECTS),
            "monsters": roster.public_catalog()["monsters"],
            "items": _loot_items(),
            "dreadSpells": _dread_spells(),
        }, headers={"Cache-Control": "no-cache"})

    @app.get("/api/editor/quests")
    async def editor_quests() -> JSONResponse:
        return JSONResponse({"quests": _list_quests()}, headers={"Cache-Control": "no-cache"})

    @app.get("/api/editor/quest")
    async def editor_load_quest(path: str = "") -> JSONResponse:
        target = _safe_quest_path(path)
        if target is None or not target.is_file():
            return JSONResponse({"ok": False, "error": "Quest file not found."}, status_code=404)
        data = json.loads(target.read_text(encoding="utf-8"))
        return JSONResponse({"ok": True, "path": path, "quest": data}, headers={"Cache-Control": "no-cache"})

    @app.post("/api/editor/validate")
    async def editor_validate(request: Request) -> JSONResponse:
        body = await request.json()
        q = body.get("quest") if isinstance(body, dict) and "quest" in body else body
        if not isinstance(q, dict):
            return JSONResponse({"ok": False, "errors": ["Quest must be a JSON object."], "solvable": False})
        errs = quests.validate(q)
        solvable = False
        if not errs:
            try:
                solvable = is_solvable(q)
            except Exception:
                solvable = False
        return JSONResponse({"ok": not errs, "errors": errs, "solvable": solvable})

    @app.post("/api/editor/generate")
    async def editor_generate(request: Request) -> JSONResponse:
        body = await request.json()
        if not isinstance(body, dict):
            return JSONResponse({"ok": False, "error": "Expected JSON object."}, status_code=400)
        try:
            q = generate_quest(_cfg_from_body(body))
        except (TypeError, ValueError) as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        return JSONResponse({"ok": True, "quest": q, "errors": quests.validate(q), "solvable": is_solvable(q)})

    @app.post("/api/editor/save")
    async def editor_save(request: Request) -> JSONResponse:
        body = await request.json()
        if not isinstance(body, dict) or not isinstance(body.get("quest"), dict):
            return JSONResponse({"ok": False, "error": "Expected {filename, quest}."}, status_code=400)
        q = body["quest"]
        errs = quests.validate(q)
        if errs:
            return JSONResponse({"ok": False, "errors": errs}, status_code=400)
        fname = _sanitize_filename(str(body.get("filename") or q.get("name") or f"quest_{q.get('id', 100)}"))
        CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
        out_path = CUSTOM_DIR / fname
        out_path.write_text(json.dumps(q, indent=2) + "\n", encoding="utf-8")
        return JSONResponse({"ok": True, "path": f"custom/{fname}"})

    @app.post("/api/editor/playtest")
    async def editor_playtest(request: Request) -> JSONResponse:
        body = await request.json()
        q = body.get("quest") if isinstance(body, dict) and "quest" in body else body
        if not isinstance(q, dict):
            return JSONResponse({"ok": False, "error": "Expected quest object."}, status_code=400)
        errs = quests.validate(q)
        if errs:
            return JSONResponse({"ok": False, "errors": errs}, status_code=400)
        cur = store.get("game/state")
        prev_rev = int(cur.data.get("rev") or 0) if cur else 0
        now = int(time.time() * 1000)
        state = intents.new_game(cast(Quest, q), prev_rev=prev_rev, now=now)
        state["rev"] = prev_rev + 1
        state["by"] = "server"
        qid = int(q["id"])
        await store.transaction([
            Write(f"zargon/quest{qid}", q),
            Write("game/state", state),
        ])
        return JSONResponse({"ok": True, "url": "/", "quest": qid})

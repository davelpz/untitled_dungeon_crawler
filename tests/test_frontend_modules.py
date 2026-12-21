"""Phase 5 verification: HTTP/WS server APIs, board JS module graph, and Auto-GM loop."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from hqgm.server import WEB, create_app

IMPORT_RE = re.compile(r'import\s*\{([^}]+)\}\s*from\s*["\'](\.[^"\']+)["\']')
EXPORT_LIST_RE = re.compile(r"export\s*\{([^}]+)\}")
EXPORT_DECL_RE = re.compile(r"export\s+(?:async\s+)?(?:function|const|let|var|class)\s+([A-Za-z_$][\w$]*)")


def _exports_of(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8")
    out: set[str] = set()
    for m in EXPORT_DECL_RE.finditer(text):
        out.add(m.group(1))
    for m in EXPORT_LIST_RE.finditer(text):
        for part in m.group(1).split(","):
            tok = part.strip()
            if not tok:
                continue
            if " as " in tok:
                out.add(tok.split(" as ")[-1].strip())
            else:
                out.add(tok)
    return out


def test_board_js_module_imports_resolve():
    """Every relative named import in web/js/board/, web/js/board3d/, and web/js/phone/ matches an export."""
    roots = [WEB / "js" / "board", WEB / "js" / "board3d", WEB / "js" / "phone"]
    export_cache: dict[Path, set[str]] = {}
    checked = 0
    for root in roots:
        for path in sorted(root.glob("*.js")):
            text = path.read_text(encoding="utf-8")
            for m in IMPORT_RE.finditer(text):
                names_raw, rel = m.group(1), m.group(2)
                target = (path.parent / rel).resolve()
                assert target.exists(), f"{path.name}: missing import target {rel}"
                if target not in export_cache:
                    export_cache[target] = _exports_of(target)
                exports = export_cache[target]
                for part in names_raw.split(","):
                    tok = part.strip()
                    if not tok:
                        continue
                    orig = tok.split(" as ")[0].strip() if " as " in tok else tok
                    assert orig in exports, f"{path.name} imports {orig!r} from {rel}, not exported by {target.name}"
                    checked += 1
    assert checked >= 100


def test_server_http_endpoints_gdd_shapes(tmp_path: Path):
    """HTTP endpoints serve GDD v1.4 roster, armory, new-campaign options, and static board assets."""
    app = create_app(saves_dir=tmp_path / "saves")
    with TestClient(app) as client:
        r = client.get("/")
        assert r.status_code == 200

        roster_res = client.get("/api/roster").json()
        assert set(roster_res["heroes"]) == {"barbarian", "dwarf", "elf", "wizard"}
        for hid in ("barbarian", "dwarf", "elf", "wizard"):
            h = roster_res["heroes"][hid]
            assert "label" in h and "role" in h
        assert "goblin" in roster_res["monsters"]

        armory = client.get("/api/armory").json()
        names = {c["name"] for c in armory}
        assert {"Broadsword", "Greataxe", "Buckler", "Tower Shield", "Leather Armor", "Arcane Talisman",
                "Potion of Healing", "Potion of Defense"} <= names
        talisman = next(c for c in armory if c["name"] == "Arcane Talisman")
        assert talisman["slot"] == "accessory"
        assert talisman["cost"] == 500

        nc = client.get("/api/campaigns/new").json()
        assert nc["ok"] is True
        heroes = nc["heroSets"][0]["heroes"]
        barb = next(h for h in heroes if h["id"] == "barbarian")
        assert barb["hp"] == 14
        assert barb["movement"] == 6
        assert barb["accuracy"] == 3
        assert barb["power"] == 2
        assert barb["evasion"] == 10
        assert barb["armor"] == 0

        # Static board JS & CSS load cleanly:
        for asset in ("/js/board/core.js", "/js/board/view.js", "/js/board/fx.js", "/js/board/hero.js",
                      "/js/board/armory.js", "/css/board.css"):
            ar = client.get(asset)
            assert ar.status_code == 200, asset


def test_websocket_turn_flow_fixed_move_and_round_cycle(tmp_path: Path):
    """WebSocket client receives GDD state/options and completes start_move + step + end_turn."""
    app = create_app(save_file=tmp_path / "ws_save.json")
    with TestClient(app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json({"op": "sub", "path": "game/state"})
        msg = ws.receive_json()
        assert msg["op"] == "doc" and msg["path"] == "game/state"
        st = msg["data"]
        assert st["phase"] == "heroes"
        assert st["turn"]["actionsLeft"] == 2
        assert st["options"]["turn"]["actionsLeft"] == 2
        assert st["options"]["turn"]["move"] is None
        assert len(st["options"]["heroes"][st["active"]]["abilities"]) == 2

        # Start Move (1 Action):
        ws.send_json({"op": "act", "id": 1, "action": "start_move", "args": {}})
        reply = ws.receive_json()
        while reply.get("op") != "ok":
            reply = ws.receive_json()
        st2 = reply["data"]
        assert st2["turn"]["actionsLeft"] == 1
        assert st2["turn"]["moveLeft"] == st2["heroes"][st2["active"]]["movement"]
        assert st2["options"]["turn"]["move"]["steps"] == st2["heroes"][st2["active"]]["movement"]

        # End Turn moves to next hero:
        first_hero = st2["active"]
        ws.send_json({"op": "act", "id": 2, "action": "end_turn", "args": {}})
        reply2 = ws.receive_json()
        while reply2.get("op") != "ok":
            reply2 = ws.receive_json()
        assert reply2["data"]["active"] != first_hero
        assert reply2["data"]["turn"]["actionsLeft"] == 2

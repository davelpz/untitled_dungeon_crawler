"""Tests for the Quest Editor HTTP endpoints (/editor and /api/editor/*; Phase 4 of issue #24)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from hqgm import editor_api
from hqgm.server import create_app


def _client(tmp_path) -> TestClient:
    return TestClient(create_app(tmp_path / "session.json"))


def test_editor_page_meta_and_quest_list_are_served(tmp_path):
    with _client(tmp_path) as c:
        assert c.get("/editor").status_code == 200
        meta = c.get("/api/editor/meta").json()
        assert "goblin" in meta["monsters"]
        assert "dungeon" in meta["themes"]
        assert "chest" in meta["furniture"]
        assert "Potion of Healing" in meta["items"]
        assert "Ball of Flame" in meta["dreadSpells"]
        assert "revealSecretDoor" in meta["effects"]

        qlist = c.get("/api/editor/quests").json()["quests"]
        assert any(q["path"] == "base/quest1.json" for q in qlist)

        # All 14 base quests must load and validate cleanly through the editor API.
        for n in range(1, 15):
            loaded = c.get(f"/api/editor/quest?path=base/quest{n}.json").json()
            assert loaded["ok"] is True
            val = c.post("/api/editor/validate", json={"quest": loaded["quest"]}).json()
            assert val["ok"] is True, f"base/quest{n}.json failed editor validation: {val['errors']}"

        # Path traversal must be rejected.
        assert c.get("/api/editor/quest?path=../../pyproject.toml").status_code == 404


def test_editor_generate_validate_save_reload_and_playtest(tmp_path, monkeypatch):
    # Redirect custom quest saves to tmp_path so the test never pollutes data/quests/custom/.
    custom_dir = tmp_path / "quests" / "custom"
    monkeypatch.setattr(editor_api, "QUESTS_DIR", tmp_path / "quests")
    monkeypatch.setattr(editor_api, "CUSTOM_DIR", custom_dir)

    with _client(tmp_path) as c:
        gen = c.post("/api/editor/generate", json={
            "seed": 77, "floors": 2, "width": 14, "height": 10, "roomCount": 4,
            "style": "open", "theme": "crypt", "difficulty": "normal", "questId": 105,
        })
        assert gen.status_code == 200
        body = gen.json()
        assert body["ok"] is True
        assert body["errors"] == []
        assert body["solvable"] is True
        quest = body["quest"]

        # Validate endpoint returns ok=True for valid quest and errors for broken quest.
        val = c.post("/api/editor/validate", json={"quest": quest}).json()
        assert val["ok"] is True and val["solvable"] is True

        bad = dict(quest)
        bad["startZone"] = "nonexistent"
        bad_val = c.post("/api/editor/validate", json={"quest": bad}).json()
        assert bad_val["ok"] is False and bad_val["errors"]

        # Save to custom/ and reload via /api/editor/quest.
        saved = c.post("/api/editor/save", json={"filename": "My Test Crypt!", "quest": quest})
        assert saved.status_code == 200
        assert saved.json()["path"] == "custom/my_test_crypt.json"
        reloaded = c.get("/api/editor/quest?path=custom/my_test_crypt.json").json()
        assert reloaded["ok"] is True
        assert reloaded["quest"] == quest

        # Playtest writes zargon/quest105 + game/state to the live store.
        pt = c.post("/api/editor/playtest", json={"quest": quest})
        assert pt.status_code == 200
        assert pt.json()["quest"] == 105
        health = c.get("/api/health").json()
        assert "zargon/quest105" in health["docs"]

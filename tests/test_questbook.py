"""The quest book between quests (issue #69): which quests may be started (hqgm.rules.campaign.quest_book_status
and quest_start_refusal), the board's start_quest action, and GET /api/questbook."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from hqgm import gm_tools as zg
from hqgm import sets
from hqgm.rules import campaign as camp
from hqgm.server import create_app

READY = list(range(1, 9))


def played(completed, history):
    c = camp.new_campaign()
    c["completed"] = completed
    c["history"] = [{"quest": q, "outcome": o} for q, o in history]
    return c


def statuses(c, size=14, ready=READY):
    return [q["status"] for q in camp.quest_book_status(c, size, ready)["quests"]]


def test_a_new_campaign_starts_at_quest_1_and_the_rest_are_locked():
    s = camp.quest_book_status(camp.new_campaign(), 14, READY)
    assert s["next"] == 1 and s["replay"] == [] and not s["finished"]
    assert statuses(camp.new_campaign())[:9] == ["next"] + ["locked"] * 7 + ["missing"]


def test_a_lost_quest_must_be_won_before_continuing_to_next_quest():
    """Failing or abandoning a quest keeps the next quest locked until the lost quest is won."""
    c = played([1, 2], [(1, "won"), (2, "won"), (3, "failed")])
    s = camp.quest_book_status(c, 14, READY)
    assert s["next"] is None and s["replay"] == [3]
    assert statuses(c)[:5] == ["done", "done", "lost", "locked", "locked"]
    c = played([1, 2, 3], [(1, "won"), (2, "won"), (3, "abandoned"), (3, "won")])      # won on the second try
    s2 = camp.quest_book_status(c, 14, READY)
    assert s2["replay"] == [] and s2["next"] == 4
    assert statuses(c)[:5] == ["done", "done", "done", "next", "locked"]


def test_the_next_quest_must_be_transcribed_and_the_book_ends():
    c = played(list(range(1, 9)), [(n, "won") for n in range(1, 9)])
    s = camp.quest_book_status(c, 14, READY)
    assert s["next"] is None and statuses(c)[8] == "missing"         # Quest 9 is not ready yet
    c = played([1, 2], [(1, "won"), (2, "won")])
    assert camp.quest_book_status(c, 2, [1, 2])["finished"]


def test_only_the_offered_quests_start_and_only_between_quests():
    c = played([1], [(1, "won"), (2, "failed")])
    assert camp.quest_start_refusal(c, "armory", 2, 14, READY) is None
    assert "offers quest 2" in camp.quest_start_refusal(c, "armory", 3, 14, READY)
    assert "offers quest 2" in camp.quest_start_refusal(c, "armory", 4, 14, READY)
    assert "offers" in camp.quest_start_refusal(c, "armory", "2", 14, READY)          # a number, not text
    assert "in progress" in camp.quest_start_refusal(c, "heroes", 2, 14, READY)


def test_the_base_book_has_fourteen_quests():
    assert sets.quest_book_size("base") == 14 and sets.quests_ready("base")[:7] == list(range(1, 8))


def test_the_board_starts_the_next_quest_and_nothing_else(tmp_path):
    with TestClient(create_app(tmp_path / "session.json")) as c, c.websocket_connect("/ws") as ws:
        store = c.app.state.store
        ws.send_json({"op": "act", "id": 1, "action": "start_quest", "quest": 2})
        assert "in progress" in ws.receive_json()["message"]
        assert c.portal.call(zg.end_quest, store, "won", 0, None)["ok"]
        book = c.get("/api/questbook").json()
        assert book["between"] and book["next"] == 2 and book["title"] == "The Quest Book"
        assert book["quests"][1] == {"n": 2, "status": "next", "name": "The Rescue of Sir Ragnar"}
        text = json.dumps(book)
        for secret in ("notes", "monsters", "parchment", "furniture", "remaining"):
            assert secret not in text, secret
        ws.send_json({"op": "act", "id": 2, "action": "start_quest", "quest": 3})
        assert "cannot be started" in ws.receive_json()["message"]
        ws.send_json({"op": "act", "id": 3, "action": "start_quest", "quest": 2})
        res = ws.receive_json()
        assert res["op"] == "ok" and res["data"]["quest"] == 2 and res["data"]["phase"] == "heroes"
        assert store.get("zargon/quest2") is not None and store.get("zargon/quest1") is None
        assert c.get("/api/questbook").json()["playing"] == 2
        situation = c.portal.call(zg.get_situation, store)
        assert situation["next"]["do"] == "wait"


def test_claudes_load_quest_is_not_held_to_the_book(tmp_path):
    """The players start quests from the board; Claude's load_quest (when they ask) may still load any quest."""
    with TestClient(create_app(tmp_path / "session.json")) as c:
        store = c.app.state.store
        assert c.portal.call(zg.end_quest, store, "won", 0, None)["ok"]
        res = c.portal.call(zg.load_quest, store, 5, False)
        assert res["ok"] and res["quest"] == 5, res

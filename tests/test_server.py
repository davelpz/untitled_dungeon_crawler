"""Browser access rules and the ``act`` intents over the WebSocket (M3: no quest map; M4: no writes)."""

import asyncio
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hqgm import actions, board
from hqgm import deck as deckmod
from hqgm.server import create_app

ROOT = Path(__file__).resolve().parent.parent
QUEST = json.loads((ROOT / "data" / "quests" / "base" / "quest1.json").read_text(encoding="utf-8"))
SECRET_KEYS = {"notes", "letters", "heroStats", "secretDoors", "traps", "wandering", "_comment"}


def client(tmp_path):
    return TestClient(create_app(tmp_path / "session.json"))


def gm_merge(c, patch):
    """Set up a position the way Claude would (a write on the server side), since browsers cannot write."""
    c.portal.call(c.app.state.store.merge, "game/state", patch)


def test_board_page_and_cards_are_served(tmp_path):
    with client(tmp_path) as c:
        assert c.get("/").status_code == 200
        assert c.get("/cards/treasure/gold-2021.svg").status_code == 200
        assert c.get("/api/health").json()["docs"]["zargon/quest1"] == 1


def test_the_3d_view_three_js_and_every_listed_model_are_served(tmp_path):
    """The 3D board (issue #30): script, three.js (stored in the repo), the Barbarian's pictures, the models list
    (web/models/models.json, phase 8), every model it names (room dressing too) and the painted floor and wall textures."""
    c = TestClient(create_app(tmp_path / "session.json"))
    listed = c.get("/models/models.json").json()
    modules = sorted(f"/js/board3d/{f.name}" for f in (Path(__file__).parent.parent / "web/js/board3d").glob("*.js"))
    assert len(modules) > 10                                # split into modules (issue #77)
    paths = [*modules, "/js/layout.js", "/js/board/view3d.js", "/vendor/three/three.webgpu.js",
             "/vendor/three/three.tsl.js", "/vendor/three/three.core.js", "/vendor/three/OrbitControls.js",
             "/vendor/three/loaders/GLTFLoader.js",
             "/vendor/three/utils/BufferGeometryUtils.js", "/vendor/three/utils/SkeletonUtils.js",
             *(f"/figures/barbarian-{v}.png" for v in ("front", "back", "left", "right")),
             *(f"/models/{k}.glb" for k in listed["figures"]),
             *(f"/models/furniture/{k}.glb" for k in listed["furniture"]),
             *(f"/models/board/{k}.glb" for k in listed["board"]),
             *(f"/models/decor/{k}.glb" for k in listed["decor"]),
             *(f"/models/textures/{k}.jpg" for k in ("room_floor", "corridor_floor", "wall"))]
    for path in paths:
        assert c.get(path).status_code == 200, path
    assert c.get("/board3d.html").status_code == 404        # the phase 1 prototype page is gone (phase 8)


def test_the_browsers_board_layout_matches_the_servers():
    """web/js/layout.js (the 2D board and the 3D view share it, issue #77) holds the browser's classic board
    preset; hqgm/board.py holds the server's. Same size, same rooms, so the walls the board draws are the walls
    the rules use."""
    js = (Path(__file__).parent.parent / "web/js/layout.js").read_text(encoding="utf-8")
    assert re.search(r"const CLASSIC_W = (\d+), CLASSIC_H = (\d+);", js).groups() == (str(board.W), str(board.H))
    body = re.search(r"const CLASSIC_ROOMS = \{(.*?)\};", js, re.S).group(1)
    rooms = {k: [tuple(int(n) for n in r.split(",")) for r in re.findall(r"\[(\d+,\d+,\d+,\d+)\]", v)]
             for k, v in re.findall(r"(\w):\[(\[.*?\])\]", body)}
    assert rooms == board.ROOMS


def test_every_hero_monster_and_furniture_type_has_a_3d_model():
    """Adding a hero, a monster type or a furniture type to the data needs its model too (CLAUDE.md, "Adding a 3D
    model"); without one the 3D board falls back to a lettered stand-in or a plain box."""
    listed = json.loads((ROOT / "web" / "models" / "models.json").read_text(encoding="utf-8"))
    heroes = [h["id"] for h in json.loads((ROOT / "data" / "heroes.json").read_text(encoding="utf-8"))["heroes"]]
    monsters = [m["id"] for m in json.loads((ROOT / "data" / "monsters.json").read_text(encoding="utf-8"))["monsters"]]
    assert [k for k in heroes + monsters if k not in listed["figures"]] == []
    furniture = {f["t"] for q in sorted((ROOT / "data" / "quests" / "base").glob("quest*.json"))
                 for f in json.loads(q.read_text(encoding="utf-8"))["furniture"]}
    assert sorted(furniture - set(listed["furniture"])) == []
    for k in listed["figures"]:
        assert (ROOT / "web" / "models" / f"{k}.glb").is_file(), k


def test_board_files_are_revalidated_so_updates_show_on_reload(tmp_path):
    """Playtest (29 Nov 2026): a cached board.css hid a style fix until the cache was cleared."""
    c = TestClient(create_app(tmp_path / "session.json"))
    for path in ("/", "/css/board.css", "/js/board/main.js", "/js/board/core.js"):
        r = c.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache", path


def test_first_run_seeds_a_game_with_public_board_info(tmp_path):
    with client(tmp_path) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"op": "sub", "path": "game/state"})
        state = ws.receive_json()["data"]
        assert state["board"] == {"quest": 1, "name": "The Trial", "goal": QUEST["goal"],
                                  "parchment": QUEST["parchment"], "stairs": QUEST["stairs"], "rock": QUEST["rock"]}
        # The quest opens with its parchment as a scroll on every board (29 Nov 2026).
        assert state["note"]["kind"] == "quest" and state["note"]["text"] == QUEST["parchment"]
        assert state["rooms"] == {"O": True} and state["active"] == "barbarian" and state["by"] == "server"


def test_browser_cannot_read_the_quest_map_or_write_zargon_docs(tmp_path):
    with client(tmp_path) as c, c.websocket_connect("/ws") as ws:
        for i, path in enumerate(["zargon/quest1", "zargon/quest2", "secret/thing"]):
            ws.send_json({"op": "get", "id": i, "path": path})
            assert ws.receive_json()["code"] == "permission-denied"
        ws.send_json({"op": "sub", "path": "zargon/quest1"})
        ws.send_json({"op": "sub", "id": 9, "path": "zargon/quest1"})
        assert ws.receive_json()["code"] == "permission-denied"

        ws.send_json({"op": "get", "id": 10, "path": "zargon/deck"})
        deck = ws.receive_json()
        assert "remaining" not in deck["data"] and deck["data"]["drawn"] == []

        ws.send_json({"op": "set", "id": 11, "path": "zargon/deck", "data": {}})
        assert ws.receive_json()["code"] == "permission-denied"


def test_no_quest_secrets_in_game_state_after_reveals(tmp_path):
    """Walk out of the stairway and open doors: nothing private may land in what the browser gets."""
    with client(tmp_path) as c, c.websocket_connect("/ws") as ws:
        gm_merge(c, {"heroes": {"barbarian": {"x": 3, "y": 17}}, "turn": {"moveLeft": 5}})
        ws.send_json({"op": "act", "id": 3, "action": "open_door", "key": "H:3:18"})
        after = ws.receive_json()
        assert after["op"] == "ok", after
        ws.send_json({"op": "act", "id": 4, "action": "step", "to": [3, 18]})
        data = ws.receive_json()["data"]
        assert not SECRET_KEYS & set(data)
        assert all("note" not in f for f in data["furniture"].values())
        assert set(data["doors"]) <= {d["key"] for d in QUEST["doors"]}
        assert "H:7:18" in data["doors"]


def test_act_step_moves_reveals_and_refuses_illegal_moves(tmp_path):
    with client(tmp_path) as c, c.websocket_connect("/ws") as ws:
        # With fixed movement (GDD v1.4), stepping auto-starts Move (1 Action -> moveLeft = 6 - 1 = 5):
        ws.send_json({"op": "get", "id": 2, "path": "game/state"})
        state = ws.receive_json()["data"]

        ws.send_json({"op": "act", "id": 4, "action": "step", "to": [3, 15]})   # diagonal
        assert ws.receive_json()["code"] == "illegal"
        ws.send_json({"op": "act", "id": 5, "action": "step", "hero": "elf", "to": [2, 14]})
        assert "Barbarian's turn" in ws.receive_json()["message"]

        ws.send_json({"op": "act", "id": 6, "action": "step", "to": [2, 14]})
        ok = ws.receive_json()
        assert ok["op"] == "ok"
        hero, turn = ok["data"]["heroes"]["barbarian"], ok["data"]["turn"]
        assert (hero["x"], hero["y"]) == (2, 14) and turn["moveLeft"] == 5 and turn["actionsLeft"] == 1 and turn["moved"] is True
        assert ok["data"]["rev"] == state["rev"] + 1 and ok["data"]["by"] == "server"


def test_browser_cannot_write_game_state_any_more(tmp_path):
    """M4: no set or merge from a browser, on any document. Changes are intents."""
    with client(tmp_path) as c, c.websocket_connect("/ws") as ws:
        for i, op in enumerate(("set", "merge")):
            ws.send_json({"op": op, "id": i, "path": "game/state", "data": {"round": 99}})
            err = ws.receive_json()
            assert err["code"] == "permission-denied" and '"act"' in err["message"]
        ws.send_json({"op": "get", "id": 5, "path": "game/state"})
        assert ws.receive_json()["data"]["round"] == 1


def test_a_hero_turn_through_intents(tmp_path):
    """Fixed Move (1A), combined Traps & Secret Doors search (1A), 0 actions left, end turn."""
    with client(tmp_path) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"op": "act", "id": 1, "action": "start_move"})
        moved = ws.receive_json()["data"]
        assert moved["turn"]["moveLeft"] == moved["heroes"]["barbarian"]["movement"] == 6
        assert moved["turn"]["actionsLeft"] == 1
        ws.send_json({"op": "act", "id": 3, "action": "request", "kind": "traps_and_secrets"})
        req = ws.receive_json()["data"]
        assert not req["requests"] and req["turn"]["actionsLeft"] == 0 and req["turn"]["actionDone"]
        ws.send_json({"op": "act", "id": 4, "action": "start_move"})
        assert "no Actions left" in ws.receive_json()["message"]
        ws.send_json({"op": "act", "id": 5, "action": "end_turn"})
        ended = ws.receive_json()["data"]
        assert ended["active"] == "dwarf" and ended["turn"]["actionsLeft"] == 2


def test_defend_and_the_next_round_start_on_the_server(tmp_path):
    """Defense is passive (GDD v1.4): completing all hero turns with no monsters advances straight to Round 2."""
    with client(tmp_path) as c, c.websocket_connect("/ws") as ws:
        for i in range(4):
            ws.send_json({"op": "act", "id": i + 1, "action": "end_turn"})
            data = ws.receive_json()["data"]
        assert data["round"] == 2 and data["phase"] == "heroes"


def test_act_pushes_to_other_tabs(tmp_path):
    with client(tmp_path) as c, c.websocket_connect("/ws") as a, c.websocket_connect("/ws") as b:
        b.send_json({"op": "sub", "path": "game/state"})
        first = b.receive_json()
        a.send_json({"op": "act", "id": 1, "action": "new_game"})
        assert a.receive_json()["op"] == "ok"
        pushed = b.receive_json()
        assert pushed["op"] == "doc" and pushed["data"]["rev"] == first["data"]["rev"] + 1


def test_unknown_action_is_refused(tmp_path):
    with client(tmp_path) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"op": "act", "id": 1, "action": "teleport"})
        err = ws.receive_json()
        assert err["code"] == "illegal" and "new_game" in err["message"]


def test_old_save_is_migrated(tmp_path):
    """A save from before M3: no game/state.board, and furniture notes copied into public state."""
    old_state = {"quest": 1, "round": 3, "rev": 40, "by": "board", "phase": "heroes",
                 "furniture": {"f1": {"id": "f1", "t": "chest", "x": 10, "y": 5, "w": 1, "h": 1, "note": "D"}}}
    save = {"format": 1, "docs": {"game/state": {"data": old_state, "version": 7},
                                  "zargon/quest1": {"data": QUEST, "version": 1}}}
    (tmp_path / "session.json").write_text(json.dumps(save), encoding="utf-8")
    with client(tmp_path) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"op": "get", "id": 1, "path": "game/state"})
        state = ws.receive_json()["data"]
        assert state["board"]["name"] == "The Trial" and state["round"] == 3
        assert "note" not in state["furniture"]["f1"]
        assert state["rev"] == 41 and state["by"] == "server"


def test_a_treasure_search_from_the_board_draws_from_the_deck(tmp_path):
    """8 Dec 2026: the board's treasure search resolves on the server at once; the card drawn lands in
    zargon/deck (the board flips it up from there) and no request waits for Claude."""
    with client(tmp_path) as c, c.websocket_connect("/ws") as ws:
        # Gold only: a random draw could be a Hazard! (the turn ends) or a wandering monster with no free square
        # beside a hero on the stairway (a ruling for Claude), and the test is about where the card goes
        c.portal.call(c.app.state.store.set, "zargon/deck", {**deckmod.new_deck(1), "remaining": {"Gold Coins (25)": 2}})
        ws.send_json({"op": "act", "id": 1, "action": "request", "kind": "treasure"})
        state = ws.receive_json()["data"]
        assert not state["requests"] and state["turn"]["actionsLeft"] == 1
        ws.send_json({"op": "get", "id": 2, "path": "zargon/deck"})
        deck = ws.receive_json()["data"]
        assert len(deck["drawn"]) == 1 and deck["drawn"][0]["hero"] == "barbarian"
        assert "remaining" not in deck


def test_a_malformed_square_is_refused_and_the_socket_stays_open(tmp_path):
    """Issue #72: ["a", 1] used to raise ValueError in actions._xy, which closed the socket."""
    with client(tmp_path) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"op": "act", "id": 1, "action": "step", "to": ["a", 1]})
        err = ws.receive_json()
        assert err["id"] == 1 and err["code"] == "illegal" and "whole numbers" in err["message"]
        ws.send_json({"op": "act", "id": 2, "action": "new_game", "quest": "one"})
        err = ws.receive_json()
        assert err["id"] == 2 and err["code"] == "illegal" and '"quest"' in err["message"]
        ws.send_json({"op": "get", "id": 3, "path": "game/state"})
        assert ws.receive_json()["op"] == "ok"


def test_an_unexpected_server_error_is_answered_and_the_socket_stays_open(tmp_path, monkeypatch, caplog):
    """Issue #72: a bug in a handler answers the board with code "server-error" instead of closing the socket,
    and leaves game/state as it was."""
    def broken(c):
        raise KeyError("boom")
    monkeypatch.setitem(actions.REGISTRY, "roll_move", actions.Action("", broken))
    with client(tmp_path) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"op": "get", "id": 1, "path": "game/state"})
        before = ws.receive_json()["version"]
        ws.send_json({"op": "act", "id": 2, "action": "roll_move"})
        err = ws.receive_json()
        assert err["id"] == 2 and err["code"] == "server-error" and "boom" in err["message"]
        assert "action 'roll_move' failed" in caplog.text
        ws.send_json({"op": "get", "id": 3, "path": "game/state"})
        assert ws.receive_json()["version"] == before


# ----- only this server's own pages and names (issue #116) -----

def test_a_page_of_another_site_cannot_play_or_switch_campaigns(tmp_path):
    import pytest
    from starlette.websockets import WebSocketDisconnect

    with TestClient(create_app(tmp_path / "session.json")) as c:
        # The board itself (same origin) plays as before.
        with c.websocket_connect("/ws", headers={"Origin": "http://testserver"}) as ws:
            ws.send_json({"op": "get", "id": 1, "path": "game/state"})
            assert ws.receive_json()["id"] == 1                                # answered
        # Another site's page is turned away before the socket opens.
        with pytest.raises(WebSocketDisconnect) as refused:
            with c.websocket_connect("/ws", headers={"Origin": "https://evil.example"}) as ws:
                ws.receive_json()
        assert refused.value.code == 4403
        # A cross-site POST is refused; reading is not a change and is left alone.
        res = c.post("/api/campaigns/x/open", headers={"Origin": "https://evil.example"})
        assert res.status_code == 403 and res.json()["error"] == "cross-origin"
        assert c.post("/api/campaigns/x/open").status_code == 409              # no Origin: not a browser page
        assert c.get("/api/health", headers={"Origin": "https://evil.example"}).status_code == 200


def test_a_request_for_another_host_name_is_refused(tmp_path):
    with TestClient(create_app(tmp_path / "session.json")) as c:
        assert c.get("/api/health", headers={"Host": "evil.example:8765"}).status_code == 400   # DNS rebinding
        assert c.get("/api/health", headers={"Host": "127.0.0.1:8765"}).status_code == 200
        assert c.get("/api/health", headers={"Host": "localhost:8765"}).status_code == 200
    with TestClient(create_app(tmp_path / "other.json", allowed_hosts=["192.168.1.20"])) as c:
        assert c.get("/api/health", headers={"Host": "192.168.1.20:8765"}).status_code == 200


def test_the_command_line_lets_in_this_computers_home_network_names():
    from hqgm.__main__ import _allowed_hosts
    local = _allowed_hosts("127.0.0.1", [])
    assert "localhost" in local and "127.0.0.1" in local
    everywhere = _allowed_hosts("0.0.0.0", ["table.lan"])
    assert "table.lan" in everywhere and len(everywhere) > len(local)


# ----- a slow browser never holds up a write (issue #117) -----

class _Socket:
    """A stand-in for a browser's WebSocket: records frames, or (stuck) never takes one."""

    def __init__(self, stuck: bool = False):
        self.stuck, self.sent = stuck, []

    async def send_text(self, frame):
        if self.stuck:
            await asyncio.Event().wait()          # a phone gone to sleep: the send never completes
        self.sent.append(json.loads(frame))


def test_a_browser_that_stops_reading_does_not_hold_up_writes(tmp_path, monkeypatch):
    from hqgm import server
    from hqgm.store import DocStore
    monkeypatch.setattr(server, "SEND_TIMEOUT", 0.2)

    async def go():
        hub, store = server.Hub(), DocStore(tmp_path / "s.json")
        store.add_listener(hub.broadcast)
        asleep, awake = server.Client(_Socket(stuck=True)), server.Client(_Socket())
        for c in (asleep, awake):
            c.paths.add("game/state")
            hub.clients[c.ws] = c
        runs = [asyncio.create_task(c.run()) for c in (asleep, awake)]
        await asyncio.wait_for(store.set("game/state", {"rev": 1}), timeout=1)   # before: waited on the stuck one
        await asyncio.wait_for(store.set("game/state", {"rev": 2}), timeout=1)
        await asyncio.sleep(0.05)
        assert [f["data"]["rev"] for f in awake.ws.sent] in ([1, 2], [2])
        with pytest.raises(asyncio.TimeoutError):        # the stuck one is given up after SEND_TIMEOUT
            await asyncio.wait_for(runs[0], timeout=2)
        runs[1].cancel()
    asyncio.run(go())


def test_a_waiting_document_is_replaced_by_a_newer_one_but_a_gone_frame_is_kept():
    from hqgm import server
    from hqgm.store import Doc

    async def go():
        c = server.Client(_Socket())
        c.push("game/state", Doc({"rev": 1}, 1))
        c.reply({"op": "ok", "id": 7})
        c.push("game/state", None)                         # a campaign switch: the old save is gone
        c.push("game/state", Doc({"rev": 1}, 1))           # the new save's state (a lower version is fine)
        c.push("game/state", Doc({"rev": 2}, 2))
        run = asyncio.create_task(c.run())
        await asyncio.sleep(0.05)
        run.cancel()
        return c.ws.sent
    sent = asyncio.run(go())
    assert [(f.get("op"), f.get("exists"), (f.get("data") or {}).get("rev")) for f in sent] == [
        ("ok", None, None), ("doc", False, None), ("doc", True, 2)]


def test_a_frame_that_is_not_an_object_is_answered_and_the_socket_stays(tmp_path):
    with TestClient(create_app(tmp_path / "session.json")) as c, c.websocket_connect("/ws") as ws:
        ws.send_text("[1]")
        assert ws.receive_json()["code"] == "bad-frame"
        ws.send_text("not json")
        assert ws.receive_json()["code"] == "bad-frame"
        ws.send_json({"op": "get", "id": 3, "path": "game/state"})
        assert ws.receive_json()["id"] == 3


def test_the_roster_names_the_open_campaigns_party_for_the_title_screen(tmp_path):
    """Issue #122: the title screen's hall drew its own list of the four base heroes."""
    with TestClient(create_app(tmp_path / "session.json")) as c:
        assert c.get("/api/roster").json()["party"] == ["barbarian", "dwarf", "elf", "wizard"]
        store = c.app.state.store
        c.portal.call(store.merge, "campaign", {"party": ["elf", "wizard"]})
        assert c.get("/api/roster").json()["party"] == ["elf", "wizard"]

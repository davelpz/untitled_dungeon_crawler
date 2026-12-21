"""The game server: one Python process that serves the board, the live game store and the MCP tools.

    browser tab(s)  <-- WebSocket /ws -->  +------------------------------+
                                           |  hqgm.server (FastAPI)       |
    Claude Desktop  --> mcp-remote  -----> |  /mcp  MCP Streamable HTTP   |
    Claude Code     --> http transport --> |  DocStore (+ saves/*.json)   |
                                           +------------------------------+

Everything runs on one asyncio event loop, so there is no threading and no locking beyond the
store's own asyncio.Lock.

Store listeners registered here: the WebSocket hub (live board updates) and, after the save is
loaded, hqgm.backups.RoundBackups (one backup per round in the save's own history/ folder) and
hqgm.auto_zargon.AutoZargon (plays Zargon's turn by itself when the campaign's setting says so).

Saves (issue #66): without ``--save`` the server keeps several campaigns side by side (hqgm.slots,
saves/campaigns/<slug>/) and opens the one played last; the first start moves the old saves/session.json into a
slot. Opening another slot switches the one store to that slot's file (DocStore.switch), so the boards, the MCP
tools and the backups all follow. With ``--save FILE`` (and in tests) it is one save file, as before: no slots.

Access rules for browsers (from milestone M4):
* Browsers cannot write any document. Every change is an ``act`` intent (hqgm.actions.REGISTRY: roll,
  step, undo, door, attack, defend, request, end turn, Body fix, new game) that the server checks
  against the rules and applies.
* Browsers may read ``game/state`` and ``zargon/deck`` with ``remaining`` hidden. They cannot read the
  quest map ``zargon/questN`` (since M3): reveals happen on the server, and the public part of the map
  (name, goal, stairs, rock) is in ``game/state.board``.
* ``/api/tts`` turns text the board sends into speech (hqgm.tts). It reads no document: the board only
  sends text it already shows, so it cannot be used to hear anything secret.
* ``/api/campaigns`` lists, creates, opens and deletes campaign save slots (the opening screens, issues #67 to
  #69; a delete moves the slot's folder to saves/deleted/). It
  answers with each slot's name and dates plus its public summary (hqgm.slots.summary: party, quest book, quests
  completed, the quest in play); anything else a slot holds reaches a browser only through the documents above,
  once it is open. Claude has no tool for it: Claude cannot switch or delete campaigns (Dave, 9 Dec 2026).
  Anyone who can open the board can use it (scripts/run.ps1 opens it to the home network with no password).

Who may connect (issue #116): only requests that name this server in their Host header (``allowed_hosts``: this
computer's names and addresses, TrustedHostMiddleware), so a page on another site cannot reach it by pointing a
name of its own at 127.0.0.1 (DNS rebinding). And a browser page from another site may not play: a WebSocket, or a
request that changes something (POST, DELETE ...), whose Origin is not this server is refused
(:class:`SameOriginOnly`). Requests without an Origin (Claude's MCP clients, the relay, scripts) are not browsers
and pass. There is no password: anyone on the home network who can open the board can play.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections import deque
from collections.abc import Iterable
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from starlette.websockets import WebSocketClose

from . import actions, migrations, phones, roster, sets, tts
from . import cards as cardmod
from . import deck as deckmod
from .auto_zargon import AutoZargon
from .backups import RoundBackups, unreadable_advice
from .mcp_tools import build_mcp
from .migrations import SaveTooNew
from .mind import ClaudeMind, Mind
from .rules import Illegal
from .rules import campaign as camp
from .rules.options import hero_options
from .rules.schema import Campaign, GameState
from .rules.zargon import board_notes
from .slots import Slots, read_docs, summary
from .store import Doc, DocStore, SaveUnreadable, VersionConflict
from .version import build_info, build_label
from .zargon_voice import ZargonVoice


class NoCache:
    """ASGI wrapper: every response of the wrapped app (the board's files: css/, js/, cards/) gets
    ``Cache-Control: no-cache``.

    Without it a browser may keep using an old board.css or board.js after an update, even on reload
    (playtest, 29 Nov 2026: the armory filters looked unchanged). ``no-cache`` still lets the browser keep
    a copy; it only asks the server first, and an unchanged file comes back as a cheap 304.

    A wrapper around the public ASGI interface, not a StaticFiles subclass: overriding its ``file_response``
    leaned on a method whose signature Starlette has changed between releases (issue #129)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_no_cache(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-cache"
            await send(message)
        await self.app(scope, receive, send_no_cache)

log = logging.getLogger("hqgm")

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DATA = ROOT / "data"
SAVES = ROOT / "saves"

BROWSER_READABLE = {"game/state", "zargon/deck", "campaign",   # campaign: gold and kit, nothing secret
                    phones.PATH}                                # who plays from a phone (hqgm.phones, not stored)

# The names this server answers to on this computer. hqgm.__main__ adds the bind address and, for --host 0.0.0.0,
# the computer's home-network names and addresses (issue #116).
LOCAL_HOSTS: tuple[str, ...] = ("127.0.0.1", "localhost", "::1")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def same_origin(headers: Headers) -> bool:
    """True unless the request comes from a page of another site: its Origin header (sent by browsers) names
    another host than the one the request is for. No Origin: not a browser page (MCP clients, scripts)."""
    origin = headers.get("origin")
    if origin is None:
        return True
    return urlsplit(origin).netloc.lower() == (headers.get("host") or "").lower()


class SameOriginOnly:
    """ASGI middleware: refuse a WebSocket, or a request that changes something, from a page of another site
    (issue #116). Browsers apply no CORS to WebSockets, and a cross-site form post needs no preflight, so before
    this any page open in a browser here could play the game or switch the campaign. Pure ASGI (not
    BaseHTTPMiddleware), so the MCP endpoint's streamed replies pass through untouched."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket" or (scope["type"] == "http" and scope["method"] not in SAFE_METHODS):
            headers = Headers(scope=scope)
            if not same_origin(headers):
                log.warning("refused a %s from another site (Origin %s, Host %s)", scope["type"],
                            headers.get("origin"), headers.get("host"))
                if scope["type"] == "websocket":
                    await WebSocketClose(code=4403)(scope, receive, send)
                else:
                    await JSONResponse({"ok": False, "error": "cross-origin",
                                        "message": "Only the board this server serves may do that."},
                                       status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def browser_view(path: str, doc: Doc | None) -> dict[str, Any] | None:
    """What a browser may see of a document, or None when it may not read it at all.

    game/state goes out with ``options`` added: what the players may do right now, worked out by the server
    from game/state alone (hqgm.rules.options; issue #7). It is not stored.
    """
    if path == "game/state":
        if not doc:
            return None
        # trapWatch and the turn's "watched" (Quest 12's self-dropping block, hqgm.rules.traps.drop_behind and
        # unwatch) name the hidden trap's square: the board must not learn where it is before it falls.
        state = {k: v for k, v in doc.data.items() if k != "trapWatch"}
        if isinstance(state.get("turn"), dict) and "watched" in state["turn"]:
            state["turn"] = {k: v for k, v in state["turn"].items() if k != "watched"}
        return with_options(hide_stairs(state))
    if path == "campaign":
        return doc.data if doc else None
    if path == "zargon/deck":
        # The board flips up new draws itself; what is left in the deck stays secret.
        return {"quest": doc.data.get("quest"), "drawn": doc.data.get("drawn", [])} if doc else None
    if path == phones.PATH:
        return doc.data if doc else None
    return None


def hide_stairs(state: dict[str, Any]) -> dict[str, Any]:
    """game/state without the stairway's place while no hero has seen it (Quests 6 and 9 start away from it;
    hqgm.rules.reveal.stairs_hidden). The board then draws no stairway; the stored state keeps it."""
    board = state.get("board") or {}
    if not board.get("stairsHidden"):
        return state
    return {**state, "board": {k: v for k, v in board.items() if k != "stairs"}}


def with_options(state: dict[str, Any]) -> dict[str, Any]:
    """game/state plus ``options`` for the board. A failure here must not cost the players their board:
    it is logged and the board gets ``options: null`` (it then offers no moves until the next update)."""
    try:
        opts = hero_options(cast(GameState, state))
        # What the server does for Zargon by itself, and what the board should ask "go" for (issue #105).
        opts.update(board_notes(cast(GameState, state)))
    except Exception:
        log.exception("hero_options failed; sending game/state without options")
        opts = None
    return {**state, "options": opts}


def browser_may_read(path: str) -> bool:
    return path in BROWSER_READABLE


def wire(path: str, doc: Doc | None) -> dict[str, Any]:
    data = browser_view(path, doc)
    return {"op": "doc", "path": path, "exists": doc is not None, "version": doc.version if doc else 0, "data": data}


SEND_TIMEOUT = 10.0    # seconds a browser may take to take one frame before it is dropped (it reconnects)


class Client:
    """One browser socket: the paths it subscribed to and its outbox (issue #117).

    Nothing that writes to the store waits for a browser. A write only puts frames in each outbox
    (:meth:`push`, :meth:`reply`: plain calls, they never block), and every socket has its own sender task
    (:meth:`run`) that sends them in order. Before, each write sent to every socket in turn and waited, so one
    phone gone to sleep held up every move and every Zargon tool until its connection timed out.

    A pushed document waiting in the outbox is replaced when a newer one of the same path comes, so a slow
    browser gets the latest state instead of a backlog. A "gone" frame (the document was deleted, or a campaign
    switch closed the save, hqgm.store.DocStore.switch) is never replaced or used as a replacement: the board
    needs it to start over. Replies to requests are never dropped."""

    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws
        self.paths: set[str] = set()
        self._out: deque[tuple[str | None, str]] = deque()   # (path of a pushed document, or None for a reply; frame)
        self._wake = asyncio.Event()

    def push(self, path: str, doc: Doc | None) -> None:
        """Queue the document at ``path`` (None: it is gone)."""
        frame = json.dumps(wire(path, doc), ensure_ascii=False)
        if doc is not None:
            # A gone frame is queued under None, so it is never the one replaced.
            self._out = deque((p, f) for p, f in self._out if p != path)     # superseded: only the newest copy goes
        self._out.append((path if doc is not None else None, frame))
        self._wake.set()

    def reply(self, frame: dict[str, Any]) -> None:
        """Queue a reply (or any frame that must arrive as it is)."""
        self._out.append((None, json.dumps(frame, ensure_ascii=False)))
        self._wake.set()

    async def run(self) -> None:
        """Send what is queued, in order, for as long as the socket lives. Returns (and the socket is closed by
        the caller) when a frame cannot be sent within SEND_TIMEOUT."""
        while True:
            await self._wake.wait()
            self._wake.clear()
            while self._out:
                _, frame = self._out.popleft()
                await asyncio.wait_for(self.ws.send_text(frame), timeout=SEND_TIMEOUT)


class Hub:
    """The open browser sockets (:class:`Client`) and what each one subscribed to."""

    def __init__(self) -> None:
        self.clients: dict[WebSocket, Client] = {}

    async def broadcast(self, path: str, doc: Doc | None) -> None:
        """The store listener: queue the document for every browser that subscribed to it. Never waits on a
        browser (issue #117)."""
        for client in list(self.clients.values()):
            if path in client.paths:
                client.push(path, doc)


async def seed(store: DocStore, campaign: Campaign | None = None) -> None:
    """A new save: Quest 1, a full Treasure deck and the starting game/state. With ``campaign`` (a new campaign
    slot: its quest book, sets and party) the campaign is stored first, so the party plays it from round 1."""
    if campaign is not None:
        await store.set("campaign", campaign)
    await store.set("zargon/deck", deckmod.new_deck(1, set_ids=sets.enabled(campaign)))
    await actions.act(store, "new_game", {"quest": 1})
    log.info("seeded zargon/quest1, zargon/deck and game/state")


def card_files(set_ids: list[str]) -> list[str]:
    """The card pictures of these sets, as "<deck>/<slug>-<year>[-n]" (web/cards/<deck>/...svg): the board maps a
    card name to its picture from this list. Before issue #66 the board kept its own copy of the list."""
    years = {y for sid in set_ids for y in sets.get(sid).get("cardYears", [])}
    out = []
    for f in sorted((WEB / "cards").glob("*/*.svg")):
        parts = f.stem.split("-")
        year = next((int(p) for p in reversed(parts) if len(p) == 4 and p.isdigit()), None)
        if year in years:
            out.append(f"{f.parent.name}/{f.stem}")
    return out


def quest_name(book: str, n: int) -> str | None:
    """A quest's name from its file (public: the board shows it when the quest starts)."""
    try:
        return str(json.loads(sets.quest_file(book, n).read_text(encoding="utf-8")).get("name") or "") or None
    except (OSError, ValueError):
        return None


def enabled_sets(store: DocStore) -> list[str]:
    """The sets of the campaign that is open (the base game before there is a campaign)."""
    cdoc = store.get("campaign")
    return sets.enabled(cdoc.data if cdoc else None)


def create_app(save_file: Path | None = None, speaker: tts.Speaker | None = None,
               saves_dir: Path | None = None, allowed_hosts: Iterable[str] = (), mind: Mind | None = None,
               join_url: str | None = None) -> FastAPI:
    """The app. ``save_file``: play that one save (``--save``, tests). Without it the campaign save slots under
    ``saves_dir`` (default saves/) are used and the slot played last is opened. ``allowed_hosts``: host names
    the server answers to besides LOCAL_HOSTS (hqgm.__main__: the bind address, the home-network names). ``mind``:
    who speaks for Zargon when a campaign wants a voice (default Claude; tests pass a fake). ``join_url``: the phone
    page's address on the home network, for the board's QR code (hqgm.__main__ with --host 0.0.0.0; issue #106)."""
    slots = None if save_file else Slots(saves_dir or SAVES)
    store = DocStore(save_file)
    store.writer = build_label()
    # One backup writer, a store listener once the save is loaded; migrations use it for "premigrate" (issue #125).
    round_backups = RoundBackups(store)
    words = ZargonVoice(store, mind or ClaudeMind())
    auto = AutoZargon(store, voice=words)          # a listener once the save is loaded, like the backups
    voice = speaker or tts.Speaker()
    hub = Hub()
    store.add_listener(hub.broadcast)
    presence = phones.Presence()            # which heroes are on a phone right now (issue #106; memory only)
    mcp = build_mcp(store, DATA / "cards.json")
    # The SDK builds a tiny Starlette app with one route at /mcp. We lift that route into our own
    # router (a Mount would answer only /mcp/ and send a bare /mcp to the static files).
    mcp_app = mcp.streamable_http_app(streamable_http_path="/mcp")

    # One campaign operation at a time (issue #120): opening a slot is a switch, then several writes (seeding or
    # migrations), each awaiting the boards. A second open, a new campaign or a delete in one of those gaps moved
    # the store to another save, and the rest of the first one's writes landed there. Hold it across all of them.
    slot_lock = asyncio.Lock()

    async def open_slot(slug: str, campaign: Campaign | None = None) -> None:
        """Open a campaign slot: switch the store to its save, then seed it (a new slot, with ``campaign``) or
        bring it up to date (migrations), and remember it as the slot played last. A save that cannot be read
        raises SaveUnreadable with the store still on the campaign it had (DocStore.switch, issue #114), and one
        a newer version of the game wrote raises SaveTooNew the same way (issue #125). The caller holds
        ``slot_lock``."""
        assert slots is not None
        entry = slots.find(slug) or {"name": slug}
        migrations.check_save(slots.save_file(slug))       # before anything opens it: nothing is written to it

        async def _migrate() -> None:
            for line in await migrations.migrate_store(store, round_backups.write):
                log.info("migrated %s", line)

        loaded = await store.switch(
            slots.save_file(slug),
            info={"slot": slug, "name": entry["name"]},
            on_load=_migrate,
        )
        if not loaded:
            round_backups.follow()
            await seed(store, campaign)
        slots.played(slug)
        log.info("campaign %r open (%s)", entry["name"], store.save_path)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        log.info("Blade & Sorcery table %s", build_label())
        if slots is not None:
            # RoundBackups follows the store from slot to slot (it takes the round of each save it opens).
            store.add_listener(round_backups)
            async with slot_lock:
                await open_slot(slots.to_open())
        else:
            if save_file is not None:
                migrations.check_save(save_file)             # never play a save from a newer version (#125)
            loaded = store.load()
            # Registered after load (so the round in progress gets no duplicate backup) but before seeding
            # (so a brand new game gets its round 1 backup).
            round_backups.follow()
            store.add_listener(round_backups)
            if not loaded:
                await seed(store)
            else:
                for line in await migrations.migrate_store(store, round_backups.write):
                    log.info("migrated %s", line)
        why = voice.unavailable_reason()
        if why:
            log.info("server voice off (the board uses the browser's voice): %s", why)
        else:
            gone = await asyncio.to_thread(voice.prune)
            log.info("server voice ready%s", f"; pruned {gone} old clips" if gone else "")
        why = words.status()["why"]
        log.info("Malakor's words from Claude: %s", f"not available. {why}" if why else "ready, for campaigns that turn them on")
        store.add_listener(auto)
        auto.check()                                # a save left in the middle of Zargon's turn goes on
        try:
            async with mcp.session_manager.run():   # the MCP transport needs its task group running
                yield
        finally:
            await auto.stop()

    app = FastAPI(title="Blade & Sorcery Table", lifespan=lifespan)
    app.state.store = store
    # The last added runs first: a foreign Host is refused before anything looks at the Origin (issue #116).
    app.add_middleware(SameOriginOnly)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[*LOCAL_HOSTS, *allowed_hosts])

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/phone")
    async def phone() -> FileResponse:
        """The phone controller (issue #106): each player plays their hero from their own phone or tablet, while
        this page's board stays on the big screen. Same socket, same game/state, same intents as the board."""
        return FileResponse(WEB / "phone.html", headers={"Cache-Control": "no-cache"})

    @app.get("/api/join")
    async def join(request: Request) -> JSONResponse:
        """What the board's "Join with your phone" panel shows: the phone page's address and its QR code
        (hqgm.phones.join_info). The address a phone can open: the one --host 0.0.0.0 found, or failing that the
        name this board was opened with when it is not this computer's own (another computer at home is showing
        the board, so its address works for a phone too)."""
        url = join_url
        if not url and request.url.hostname not in LOCAL_HOSTS:
            url = f"{str(request.base_url).rstrip('/')}/phone"
        return JSONResponse(phones.join_info(url), headers={"Cache-Control": "no-cache"})

    @app.get("/api/armory")
    async def armory() -> JSONResponse:
        """The armory deck for the board's shop screen (public card data: name, cost, slot, dice, who may use it).
        One entry per card name (the earliest printing)."""
        seen: dict[str, dict[str, Any]] = {}
        in_play = enabled_sets(store)
        slot_order = {"mainHand": 0, "body": 1, "offHand": 2, "accessory": 3, "gear": 4, "consumable": 5}
        armory_fields = (
            "name", "cost", "slot", "category", "twoHanded", "accuracy", "power", "evasion", "armor", "movement",
            "diagonal", "ranged", "thrown", "spellBonusToggle", "actionCost", "timing", "heal", "notFor", "text", "year",
        )
        for c in cardmod.all_cards().get("armory", []):
            if c["name"] not in seen and cardmod.in_play(c, in_play):     # the campaign's sets only
                seen[c["name"]] = {k: c.get(k) for k in armory_fields}
        return JSONResponse(sorted(seen.values(), key=lambda c: (slot_order.get(str(c["slot"]), 9), c["cost"] or 0)))

    @app.get("/api/roster")
    async def roster_api() -> JSONResponse:
        """Heroes and monster types for the board to draw and label figures (hqgm.roster.public_catalog):
        names, token colors and letters, spell schools, abilities. Public card facts only. ``cardFiles``: the
        card pictures of the open campaign's sets (:func:`card_files`). ``party``: the open campaign's heroes in
        turn order, for the title screen's hall (issue #122: it had its own list of the four base heroes)."""
        cdoc = store.get("campaign")
        party = camp.party(cast(Campaign, cdoc.data) if cdoc else None)
        return JSONResponse(roster.public_catalog() | {"cardFiles": card_files(enabled_sets(store)), "party": party},
                            headers={"Cache-Control": "no-cache"})

    @app.get("/api/sets")
    async def sets_api() -> JSONResponse:
        """The game sets (data/sets.json): titles, heroes and quest books, for the opening screens."""
        return JSONResponse(sets.public(), headers={"Cache-Control": "no-cache"})

    def no_slots() -> JSONResponse:
        return JSONResponse({"ok": False, "error": "no-slots",
                             "message": "This server plays one save file (--save): it has no campaign slots."},
                            status_code=409)

    def slot_card(entry: dict[str, Any]) -> dict[str, Any]:
        """A slot's index entry with its public summary (hqgm.slots.summary) for the Load screen: the open slot's
        from the store, the others' from their save files."""
        if entry["slug"] == store.info.get("slot"):
            docs = {p: d.data for p in ("campaign", "game/state") if (d := store.get(p)) is not None}
        else:
            docs = read_docs(slots.save_file(entry["slug"])) if slots else {}
        info = summary(docs)
        info["questBookTitle"] = sets.quest_book_title(info["questBook"] or sets.BASE)
        return entry | info

    @app.get("/api/campaigns")
    async def campaigns_api() -> JSONResponse:
        """The campaign save slots, the one played most recently first, each with its party, quest book and
        progress, and the slot open now."""
        if slots is None:
            return no_slots()
        return JSONResponse({"ok": True, "slots": [slot_card(s) for s in slots.slots()],
                             "current": store.info.get("slot")}, headers={"Cache-Control": "no-cache"})

    @app.get("/api/campaigns/new")
    async def new_campaign_options_api() -> JSONResponse:
        """What the New campaign screen may offer: quest books, the sets' heroes with their card stats, the party
        size (hqgm.rules.campaign.new_campaign_options). POST /api/campaigns checks the choice again."""
        if slots is None:
            return no_slots()
        return JSONResponse({"ok": True, **camp.new_campaign_options()}, headers={"Cache-Control": "no-cache"})

    @app.post("/api/campaigns")
    async def new_campaign_api(body: dict[str, Any]) -> JSONResponse:
        """Start a new campaign in a new slot and open it: {"name", "questBook", "heroSets", "party", "names"}
        (all optional: the base game, its four heroes; "names" maps a hero id to the name the players gave them,
        issue #98). Quest 1 of the quest book is set up and ready."""
        if slots is None:
            return no_slots()
        book = body.get("questBook") or sets.BASE
        hero_sets = body.get("heroSets") or [book]
        party = body.get("party")
        names = body.get("names")
        why = camp.party_refusal(book, hero_sets, party) or \
            camp.names_refusal(list(party or roster.default_party(hero_sets)), names)
        if why:
            return JSONResponse({"ok": False, "error": "bad-campaign", "message": why}, status_code=400)
        async with slot_lock:
            entry = slots.create(str(body.get("name") or "Campaign"))
            await open_slot(entry["slug"], camp.new_campaign(book, hero_sets, party, names))
        return JSONResponse({"ok": True, "slot": slots.find(entry["slug"])})

    @app.post("/api/campaigns/{slug}/open")
    async def open_campaign_api(slug: str) -> JSONResponse:
        """Open a saved campaign: every board switches to it (they are sent its documents)."""
        if slots is None:
            return no_slots()
        if not slots.find(slug):
            return JSONResponse({"ok": False, "error": "no-campaign", "message": f"No campaign slot {slug!r}."},
                                status_code=404)
        try:
            async with slot_lock:
                await open_slot(slug)
        except SaveUnreadable as e:
            # Refused before anything changed: the open campaign stays open and the bad file is never written.
            log.error("%s", e)
            name = (slots.find(slug) or {}).get("name", slug)
            return JSONResponse({"ok": False, "error": "save-unreadable",
                                 "message": f"The save of {name!r} cannot be read ({e.reason}). "
                                            + unreadable_advice(e.path, slug)},
                                status_code=409)
        except SaveTooNew as e:
            # A newer version of the game wrote it (issue #125): refused before it was opened, so it is unchanged.
            log.error("%s", e)
            name = (slots.find(slug) or {}).get("name", slug)
            return JSONResponse({"ok": False, "error": "save-too-new",
                                 "message": f"{name!r} was saved by a newer version of the game"
                                            + (f" ({e.build})" if e.build else "")
                                            + ". It was not opened and is unchanged: update this copy of the game "
                                              "(git pull on main) and restart the server."},
                                status_code=409)
        return JSONResponse({"ok": True, "slot": slots.find(slug)})

    @app.delete("/api/campaigns/{slug}")
    async def delete_campaign_api(slug: str) -> JSONResponse:
        """Delete a saved campaign (the title screen's Load list, issue #67). Its folder is moved to
        saves/deleted/, never removed. The campaign that is open cannot be deleted: load another first."""
        if slots is None:
            return no_slots()
        async with slot_lock:                       # so it cannot be the slot an open in progress is opening
            if slug == store.info.get("slot"):
                return JSONResponse({"ok": False, "error": "campaign-open",
                                     "message": "That campaign is open. Load another campaign first, then delete it."},
                                    status_code=409)
            if slots.delete(slug) is None:
                return JSONResponse({"ok": False, "error": "no-campaign", "message": f"No campaign slot {slug!r}."},
                                    status_code=404)
        log.info("campaign %r deleted (moved to %s)", slug, slots.root / "deleted")
        return JSONResponse({"ok": True})

    @app.get("/api/questbook")
    async def questbook_api() -> JSONResponse:
        """The open campaign's quest book for the board's Quest book screen (issue #69): each quest's number,
        name and status (hqgm.rules.campaign.quest_book_status), which quests may be started (the board's
        start_quest action checks again), and whether the party is between quests. Names only: no quest notes,
        no map."""
        cdoc, sdoc = store.get("campaign"), store.get("game/state")
        campaign = cast(Campaign, cdoc.data) if cdoc else None
        book = (campaign or {}).get("questBook") or sets.BASE
        size, ready = sets.quest_book_size(book), sets.quests_ready(book)
        status = camp.quest_book_status(campaign, size, ready)
        for q in status["quests"]:
            q["name"] = quest_name(book, q["n"]) if q["n"] in ready else None
        phase = sdoc.data.get("phase") if sdoc else None
        return JSONResponse({"ok": True, "title": sets.quest_book_title(book), **status,
                             "between": phase in ("armory", "over"), "playing": sdoc.data.get("quest") if sdoc else None},
                            headers={"Cache-Control": "no-cache"})

    @app.get("/api/tts/status")
    async def tts_status() -> JSONResponse:
        """Whether the server can speak (hqgm.tts). The board asks once at load; when it cannot, the board
        uses the browser's own voice instead."""
        why = voice.unavailable_reason()
        return JSONResponse({"ok": why is None, "roles": voice.roles(), "why": why}, headers={"Cache-Control": "no-cache"})

    @app.get("/api/tts")
    async def tts_clip(role: str = "callout", text: str = "") -> Response:
        """One spoken clip as WAV. The clip for the same text and voice settings never changes (the cache key
        holds the settings), so the browser may keep it a day. Made in a worker thread: the game's event loop
        never waits on the speech engine."""
        try:
            data = await asyncio.to_thread(voice.clip, role, text)
        except tts.VoiceError as e:
            return JSONResponse({"ok": False, "error": e.code, "message": str(e)}, status_code=400)
        except RuntimeError as e:
            return JSONResponse({"ok": False, "error": "voice-unavailable", "message": str(e)}, status_code=503)
        except Exception as e:   # the engine choked on this text: the board says it in the browser's voice
            log.exception("could not speak %r", text[:80])
            return JSONResponse({"ok": False, "error": "voice-failed", "message": str(e)}, status_code=500)
        return Response(data, media_type="audio/wav", headers={"Cache-Control": "max-age=86400"})

    @app.get("/api/zargon")
    async def zargon_api() -> JSONResponse:
        """Whether Claude can speak for Zargon on this computer, the models to choose from, and what this campaign has
        spent on it, for the Settings screen. His notebook itself never leaves the server."""
        return JSONResponse(words.status(), headers={"Cache-Control": "no-cache"})

    @app.get("/api/version")
    async def version_api() -> JSONResponse:
        """The build the server runs (hqgm.version): the board's Settings panel shows it."""
        return JSONResponse(build_info() | {"label": build_label()}, headers={"Cache-Control": "no-cache"})

    @app.get("/api/health")
    async def health() -> JSONResponse:
        return JSONResponse({"ok": True, "docs": store.versions()})

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        """One board's socket: a reader that handles its requests and a sender (Client.run) that sends its
        outbox. When either ends (the board went away, or it stopped taking frames) the other is stopped and the
        socket closed; the board reconnects by itself (web/js/hqdb.js)."""
        await ws.accept()
        client = hub.clients[ws] = Client(ws)

        async def read() -> None:
            while True:
                try:
                    msg = json.loads(await ws.receive_text())
                except ValueError:
                    msg = None
                if not isinstance(msg, dict):    # not JSON, or not an object such as [1]: say so, keep the socket
                    client.reply({"op": "err", "code": "bad-frame", "message": "send one JSON object per frame"})
                    continue
                await handle(client, msg)

        reader, sender = asyncio.create_task(read()), asyncio.create_task(client.run())
        try:
            done, _ = await asyncio.wait({reader, sender}, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                e = task.exception()
                if e is not None and not isinstance(e, WebSocketDisconnect):
                    log.info("dropped a board connection: %s", type(e).__name__)
        finally:
            hub.clients.pop(ws, None)
            if presence.drop(client):           # a phone went away: the boards take its mark off at once
                await hub.broadcast(phones.PATH, presence.doc())
            for task in (reader, sender):
                task.cancel()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(ws.close(), timeout=1)

    def read(path: str) -> Doc | None:
        """A document a board may read: from the store, or the presence the hub keeps (not stored)."""
        return presence.doc() if path == phones.PATH else store.get(path)

    async def handle(client: Client, msg: dict[str, Any]) -> None:
        reply = client.reply
        op, path, rid = msg.get("op"), msg.get("path", ""), msg.get("id")
        if op in ("sub", "get") and not browser_may_read(path):
            if rid is not None:
                reply({"op": "err", "id": rid, "code": "permission-denied", "message": f"cannot read {path}"})
            return
        if op == "sub":
            client.paths.add(path)
            client.push(path, read(path))
        elif op == "unsub":
            client.paths.discard(path)
        elif op == "get":
            w = wire(path, read(path))
            reply({"op": "ok", "id": rid, "exists": w["exists"], "version": w["version"], "data": w["data"]})
        elif op in ("set", "merge"):
            # Browsers write nothing since M4. The ops are still answered by name, so an old board (or a
            # stray script) is told what to send instead rather than getting "unknown op".
            reply({"op": "err", "id": rid, "code": "permission-denied",
                   "message": f"cannot write {path}: browsers send intents (op \"act\") since M4"})
        elif op == "hello":
            # A phone page says which heroes it plays (issue #106), on connecting and again after each reconnect.
            heroes = phones.clean_heroes(msg.get("heroes"))
            if heroes is None:
                if rid is not None:
                    reply({"op": "err", "id": rid, "code": "bad-args",
                           "message": "hello takes heroes: a list of hero ids, such as [\"dwarf\"]"})
                return
            if presence.set(client, heroes):
                await hub.broadcast(phones.PATH, presence.doc())
            if rid is not None:
                reply({"op": "ok", "id": rid})
        elif op == "act":
            try:
                doc = await actions.act(store, str(msg.get("action")), msg)
            except Illegal as e:
                reply({"op": "err", "id": rid, "code": "illegal", "message": str(e)})
                return
            except VersionConflict as e:
                reply({"op": "err", "id": rid, "code": "conflict", "message": str(e), "version": e.actual})
                return
            except Exception as e:
                # A bug in a handler or the rules (issue #72). Before, the exception closed the socket and the
                # board waited for this reply forever. Log it for Dave, answer the board, keep the socket open.
                # Every write of an action is one store transaction (hqgm.changes), so nothing was stored.
                log.exception("action %r failed", msg.get("action"))
                reply({"op": "err", "id": rid, "code": "server-error", "message": f"{type(e).__name__}: {e}"})
                return
            # The new public state comes back in the reply, so the board can carry on without waiting
            # for the pushed copy (which it ignores while it animates a move).
            reply({"op": "ok", "id": rid, "version": doc.version, "data": browser_view("game/state", doc)})
        elif rid is not None:
            reply({"op": "err", "id": rid, "code": "bad-op", "message": f"unknown op {op!r}"})

    app.router.routes.extend(mcp_app.routes)
    app.mount("/", NoCache(StaticFiles(directory=WEB)), name="web")   # css/, js/, cards/
    return app

"""Document store for the HeroQuest game server.

This is a deliberately small, in-memory JSON document store with the same semantics the claude.ai
artifact database gave the original board, so the ported board and the existing Zargon procedures
keep working unchanged:

* Documents live at slash paths such as ``game/state``, ``zargon/quest1`` and ``zargon/deck``.
* Every document has an integer ``version`` that goes up by one on every write.
* ``set`` replaces a document. ``merge`` deep-merges a patch into it:
    - dicts merge recursively, so keys you leave out keep their old values;
    - lists and scalars replace wholesale;
    - a value of ``{"__delete__": true}`` removes that key.
* Both accept ``if_version``. A mismatch raises :class:`VersionConflict` (the old HTTP 409).
* :meth:`DocStore.transaction` writes several documents all-or-nothing: every version is checked before
  anything changes, so a conflict on one leaves all of them as they were (issue #73). ``set`` and ``merge``
  are one-write transactions.
* Listeners are called after every successful write, which is how browser tabs get live updates.
* The whole store is saved to one JSON file after each write (atomic replace), and reloaded on start.
* :meth:`DocStore.switch` saves and closes that file and opens another: the campaign save slots (hqgm.slots,
  issue #66). Every listener then hears about every path of both saves, so open boards load the new game.
  It reads the other file first: one that cannot be read (:class:`SaveUnreadable`) is refused before anything
  changes, so the store stays on the save it had and never writes over the bad one (issue #114).
* Every switch adds one to :attr:`DocStore.generation`. A change that read one save and would write into another
  (it awaited something while a campaign was opened) passes the generation it began in to
  :meth:`DocStore.transaction`, which refuses it with :class:`SaveSwitched` (issue #120).

Rules (who may move where, dice, reveals) are NOT in here. They belong in ``hqgm.rules`` from
milestone M3 on. See docs/DESIGN.md.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

log = logging.getLogger("hqgm.store")

DELETE = "__delete__"

Listener = Callable[[str, "Doc | None"], Awaitable[None]]


class VersionConflict(Exception):
    """Raised when ``if_version`` does not match the stored version."""

    def __init__(self, path: str, expected: int, actual: int):
        super().__init__(f"version conflict on {path}: expected {expected}, current is {actual}")
        self.path = path
        self.expected = expected
        self.actual = actual


class SaveSwitched(VersionConflict):
    """Raised by :meth:`DocStore.transaction` when another save was opened (:meth:`DocStore.switch`) since the
    caller began: its writes were meant for the save it read, not this one (issue #120). A VersionConflict, so
    every caller that already answers "changed at the same moment, try again" handles it."""

    def __init__(self, expected: int, actual: int):
        Exception.__init__(self, "another campaign was opened while this change was being made")
        self.path = "game/state"
        self.expected = expected
        self.actual = actual


class SaveUnreadable(Exception):
    """Raised when a save file exists but cannot be read as a save (truncated, hand-edited, a conflict copy).

    Nothing is ever written over such a file: it may still be repaired by hand, and its round backups are next
    to it (issue #114)."""

    def __init__(self, path: Path, reason: Exception | str):
        super().__init__(f"the save {path} cannot be read: {reason}")
        self.path = path
        self.reason = str(reason)


@dataclass
class Doc:
    """One stored document."""

    data: dict[str, Any]
    version: int = 0
    updated_at: float = field(default_factory=time.time)

    def to_wire(self, path: str) -> dict[str, Any]:
        """Shape used by the WebSocket protocol and the MCP tools."""
        return {"path": path, "exists": True, "version": self.version, "data": self.data}


@dataclass(frozen=True)
class Write:
    """One write in a :meth:`DocStore.transaction`: replace (``"set"``) or deep-merge (``"merge"``) ``data``
    into the document at ``path``, refused with :class:`VersionConflict` unless it is at ``if_version``
    (None: no check)."""

    path: str
    data: Mapping[str, Any]
    op: Literal["set", "merge"] = "set"
    if_version: int | None = None


def deep_merge(dst: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Merge ``patch`` into ``dst`` in place and return ``dst``.

    Matches the artifact database: objects merge key by key, arrays replace, and
    ``{"__delete__": True}`` deletes the key.

    A value copied in whole (its key is missing, is not an object, or the value is a list) has its delete markers
    taken out: there is nothing under it to delete, and before issue #115 the marker itself was stored, so
    ``{"allies": {"ragnar": {"__delete__": true}}}`` with no allies made an ally named ragnar that broke the rules.
    """
    for key, value in patch.items():
        if isinstance(value, dict) and value.get(DELETE) is True:
            dst.pop(key, None)
        elif isinstance(value, dict) and isinstance(dst.get(key), dict):
            deep_merge(dst[key], value)
        else:
            dst[key] = _strip_deletes(copy.deepcopy(value))
    return dst


REPLACE_TRIES = 12              # about half a second of retries (REPLACE_WAIT each)
REPLACE_WAIT = 0.04


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    """Write JSON to ``path`` through a temp file and an atomic rename, so a crash mid-write
    never leaves a half-written save behind.

    On Windows the rename is refused (PermissionError) while another program has the save file open: an
    antivirus scan of the file just written, the search indexer, an editor. That lasts a moment, so the rename
    is retried for about half a second before the error is raised (playtest, 2 Dec 2026)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(tmp, path)   # atomic on Windows and POSIX
            return
        except PermissionError:
            if attempt == REPLACE_TRIES - 1:
                raise
            time.sleep(REPLACE_WAIT)


def read_save(path: Path) -> dict[str, Doc] | None:
    """The documents of a save file, or None when there is no file (a new slot).

    Raises :class:`SaveUnreadable` when the file is there but is not a save: bad JSON, no "docs" object, a
    document without data or version. Reading is done in full before anyone uses the result, which is what
    lets :meth:`DocStore.switch` refuse a bad file before it changes anything."""
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {p: Doc(d["data"], int(d["version"]), d.get("updatedAt", time.time()))
                for p, d in raw["docs"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise SaveUnreadable(path, e) from e


def _strip_deletes(value: Any) -> Any:
    """Remove ``__delete__`` markers from data that is written with ``set`` (nothing to delete there)."""
    if isinstance(value, dict):
        return {k: _strip_deletes(v) for k, v in value.items() if not (isinstance(v, dict) and v.get(DELETE) is True)}
    if isinstance(value, list):
        return [_strip_deletes(v) for v in value]
    return value


class DocStore:
    """Async-safe document store with change listeners and file persistence."""

    def __init__(self, save_path: Path | None = None):
        self._docs: dict[str, Doc] = {}
        self._lock = asyncio.Lock()
        self._listeners: list[Listener] = []
        self._muted = False
        self._save_path = save_path
        # Goes up by one each time another save is opened (switch): see SaveSwitched.
        self.generation = 0
        # The build of the code writing the save ("0.7.20 (abc1234)", hqgm.version), stamped into every save file
        # and backup as "build", so a save too new for older code can say which version wrote it (issue #125).
        self.writer: str | None = None
        # What is open, for reports (get_situation): {"slot", "name"} of the campaign save slot; empty for a
        # single save file (--save, tests). Set by whoever opens a slot (hqgm.server).
        self.info: dict[str, Any] = {}

    # ----- persistence -----

    def load(self) -> bool:
        """Load the save file if it exists. Returns True when something was loaded. Raises
        :class:`SaveUnreadable` (and keeps what it had) when the file cannot be read."""
        if not self._save_path:
            return False
        docs = read_save(self._save_path)
        if docs is None:
            return False
        self._docs = docs
        return True

    @property
    def save_path(self) -> Path | None:
        return self._save_path

    async def switch(
        self,
        save_path: Path,
        *,
        info: dict[str, Any] | None = None,
        on_load: Callable[[], Awaitable[None]] | None = None,
    ) -> bool:
        """Save the open file, then open ``save_path`` instead (another campaign's slot). Returns True when it
        had a save to load (False: a new slot, empty until someone seeds it).

        Under the lock, so no write lands half in one save and half in the other. If ``info`` is given, it is
        applied before any hook or listener runs. If ``on_load`` is given and a save was loaded, it runs with
        store notifications muted (e.g. for schema migrations) so listeners never see unmigrated state.
        Listeners are then told that every document of the old save is gone (None), and then about every
        document of the new one.

        All or nothing (issue #114): the new file is read before anything changes. One that cannot be read raises
        :class:`SaveUnreadable` with the store still on the save it had, no listener told anything, and the bad
        file untouched."""
        docs = read_save(save_path)
        async with self._lock:
            await self._save()
            before = sorted(self._docs)
            self._save_path = save_path
            self._docs = docs or {}
            if info is not None:
                self.info = info
            self.generation += 1
            loaded = docs is not None
        if loaded and on_load is not None:
            self._muted = True
            try:
                await on_load()
            finally:
                self._muted = False
        after = sorted(self._docs)
        for p in before:
            await self._notify(p, gone=True)
        for p in after:
            await self._notify(p)
        return loaded

    def snapshot(self) -> dict[str, Any]:
        """The whole store in save-file format. Used by the save file itself and by round backups
        (hqgm.backups), so a backup can be restored simply by copying it over the save file."""
        return {
            "format": 1,
            "savedAt": time.time(),
            **({"build": self.writer} if self.writer else {}),
            "docs": {p: {"data": d.data, "version": d.version, "updatedAt": d.updated_at} for p, d in self._docs.items()},
        }

    async def _save(self) -> None:
        """Write the store to the save file without blocking the asyncio event loop on retry sleeps. A save that
        still fails after the retries is logged, not raised: the write has already happened in memory, which is
        the game's real state, so the action must still succeed and every board must still hear about it. The
        next write saves everything again."""
        if not self._save_path:
            return
        try:
            await asyncio.to_thread(write_json_atomic, self._save_path, self.snapshot())
        except OSError as e:
            log.warning("Could not save %s (will try again on the next change): %s", self._save_path, e)

    # ----- listeners -----

    def add_listener(self, fn: Listener) -> None:
        self._listeners.append(fn)

    async def _notify(self, path: str, gone: bool = False) -> None:
        """Tell every listener about ``path``: its document now, or None when it was deleted (or, ``gone``, when
        the save it was in was closed by :meth:`switch`)."""
        if self._muted:
            return
        doc = None if gone else self._docs.get(path)
        for fn in list(self._listeners):
            try:
                await fn(path, doc)
            except Exception:
                # A listener must never break a write, but a failing one (the round backups, say) would
                # otherwise go unnoticed (issue #79). Closed sockets never get here: the WebSocket hub drops
                # them itself. So anything caught here is a bug: log it with the traceback.
                log.exception("store listener %r failed on %s", getattr(fn, "__qualname__", fn), path)

    # ----- reads -----

    def get(self, path: str) -> Doc | None:
        """Return the stored document (not a copy: callers must not mutate it)."""
        return self._docs.get(path)

    def get_copy(self, path: str) -> dict[str, Any] | None:
        doc = self._docs.get(path)
        return copy.deepcopy(doc.data) if doc else None

    def paths(self) -> list[str]:
        return sorted(self._docs)

    def versions(self) -> dict[str, int]:
        """Every stored path with its version, sorted by path (the health check and Claude's list_docs)."""
        return {p: self._docs[p].version for p in sorted(self._docs)}

    # ----- writes -----

    async def transaction(self, writes: list[Write], *, generation: int | None = None) -> dict[str, Doc]:
        """Apply ``writes`` all-or-nothing and return the new document at each path written.

        Under the lock: check every ``if_version`` against the store as it was before the transaction, build
        every new document, and only then put them all in place and save once. A conflict anywhere raises
        before anything changes. Listeners hear about each path once, after the lock is released, in the
        order the paths were first written (a board sees zargon/deck before the game/state that drew from it).
        Two writes to one path apply in order; the version goes up by one per write. ``generation``: the
        :attr:`generation` the caller read its documents in; another save opened since raises :class:`SaveSwitched`
        with nothing written (issue #120)."""
        if not writes:
            return {}
        async with self._lock:
            if generation is not None and generation != self.generation:
                raise SaveSwitched(generation, self.generation)
            for w in writes:
                if w.if_version is not None:
                    current = self._docs.get(w.path)
                    actual = current.version if current else 0
                    if actual != w.if_version:
                        raise VersionConflict(w.path, w.if_version, actual)
            staged: dict[str, Doc] = {}
            for w in writes:
                current = staged.get(w.path) or self._docs.get(w.path)
                version = (current.version if current else 0) + 1
                if w.op == "merge":
                    data = deep_merge(copy.deepcopy(current.data) if current else {}, dict(w.data))
                else:
                    data = _strip_deletes(copy.deepcopy(dict(w.data)))
                staged[w.path] = Doc(data, version)
            self._docs.update(staged)
            await self._save()
        for path in staged:
            await self._notify(path)
        return staged

    async def set(self, path: str, data: Mapping[str, Any], if_version: int | None = None) -> Doc:
        """Replace a document. Creates it when missing. ``data`` may be a TypedDict (hqgm.rules.schema)."""
        return (await self.transaction([Write(path, data, "set", if_version)]))[path]

    async def merge(self, path: str, patch: dict[str, Any], if_version: int | None = None) -> Doc:
        """Deep-merge ``patch`` into a document. Creates it when missing."""
        return (await self.transaction([Write(path, patch, "merge", if_version)]))[path]

    async def delete(self, path: str) -> None:
        async with self._lock:
            self._docs.pop(path, None)
            await self._save()
        await self._notify(path)

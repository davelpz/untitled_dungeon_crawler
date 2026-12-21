"""Store semantics must match the artifact database the board and Zargon procedures were written for."""

import asyncio

import pytest

from hqgm.store import DocStore, VersionConflict, deep_merge


def run(coro):
    return asyncio.run(coro)


def test_deep_merge_objects_merge_arrays_replace_delete_removes():
    dst = {"a": {"x": 1, "y": 2}, "log": [1, 2], "monsters": {"or3": {"x": 1}, "go1": {"x": 2}}}
    deep_merge(dst, {"a": {"y": 3}, "log": [9], "monsters": {"or3": {"__delete__": True}}})
    assert dst == {"a": {"x": 1, "y": 3}, "log": [9], "monsters": {"go1": {"x": 2}}}


def test_versions_and_conflicts(tmp_path):
    store = DocStore(tmp_path / "s.json")

    async def go():
        d1 = await store.set("game/state", {"rev": 1})
        assert d1.version == 1
        d2 = await store.merge("game/state", {"round": 2}, if_version=1)
        assert d2.version == 2 and d2.data == {"rev": 1, "round": 2}
        with pytest.raises(VersionConflict):
            await store.merge("game/state", {"round": 3}, if_version=1)

    run(go())


def test_persistence_round_trip(tmp_path):
    path = tmp_path / "s.json"
    store = DocStore(path)
    run(store.set("zargon/deck", {"remaining": {"Gold!": 4}}))
    again = DocStore(path)
    assert again.load()
    assert again.get("zargon/deck").data == {"remaining": {"Gold!": 4}}
    assert again.get("zargon/deck").version == 1


def test_listeners_fire_after_write(tmp_path):
    store = DocStore(None)
    seen = []

    async def listener(path, doc):
        seen.append((path, doc.version))

    store.add_listener(listener)
    run(store.set("game/state", {}))
    assert seen == [("game/state", 1)]


def test_a_failing_listener_is_logged_and_the_others_still_run(caplog):
    """Issue #79: a listener's error used to vanish (a broken backup listener would go unnoticed)."""
    store = DocStore(None)
    seen = []

    async def broken(path, doc):
        raise RuntimeError("disk full")

    async def fine(path, doc):
        seen.append(path)

    store.add_listener(broken)
    store.add_listener(fine)
    with caplog.at_level("ERROR", logger="hqgm.store"):
        doc = run(store.set("game/state", {}))
    assert doc.version == 1 and seen == ["game/state"]
    assert "broken" in caplog.text and "disk full" in caplog.text


def test_a_save_file_held_open_for_a_moment_is_retried(tmp_path, monkeypatch):
    """Playtest (2 Dec 2026): on Windows the rename into the save file is refused while another program (an
    antivirus scan, the indexer) has it open. A short refusal is waited out."""
    import hqgm.store as st
    real, calls = st.os.replace, []

    def flaky(src, dst):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError(13, "Access is denied")
        real(src, dst)

    monkeypatch.setattr(st.os, "replace", flaky)
    monkeypatch.setattr(st, "REPLACE_WAIT", 0)
    store = DocStore(tmp_path / "s.json")
    run(store.set("game/state", {"rev": 7}))
    assert len(calls) == 3
    fresh = DocStore(tmp_path / "s.json")
    assert fresh.load() and fresh.get("game/state").data == {"rev": 7}


def test_a_save_that_keeps_failing_does_not_fail_the_write(tmp_path, monkeypatch, caplog):
    """The change is made in memory first; a save that still fails is logged, the write succeeds, listeners
    hear about it (so every board gets the move), and the next write saves everything."""
    import hqgm.store as st
    real, broken = st.os.replace, [True]

    def replace(src, dst):
        if broken[0]:
            raise PermissionError(13, "Access is denied")
        real(src, dst)

    monkeypatch.setattr(st.os, "replace", replace)
    monkeypatch.setattr(st, "REPLACE_WAIT", 0)
    store, heard = DocStore(tmp_path / "s.json"), []

    async def listener(path, doc):
        heard.append(doc.data)

    store.add_listener(listener)
    doc = run(store.merge("game/state", {"heroes": {"elf": {"x": 3}}}))
    assert doc.data == {"heroes": {"elf": {"x": 3}}} and heard == [doc.data]
    assert "Could not save" in caplog.text
    broken[0] = False
    run(store.merge("game/state", {"round": 2}))
    fresh = DocStore(tmp_path / "s.json")
    assert fresh.load() and fresh.get("game/state").data == {"heroes": {"elf": {"x": 3}}, "round": 2}


# ----- delete markers under a missing parent (issue #115) -----

def test_a_delete_marker_is_never_stored():
    dst = {"heroes": {"elf": {"body": 3}}, "log": "text"}
    deep_merge(dst, {"heroes": {"elf": {"buffs": {"x": {"__delete__": True}, "y": 1}}},   # parent missing
                     "allies": {"ragnar": {"__delete__": True}},                         # grandparent missing
                     "log": {"old": {"__delete__": True}, "new": 2},                     # parent not an object
                     "list": [{"a": {"__delete__": True}, "b": 1}]})                     # inside a list
    assert dst == {"heroes": {"elf": {"body": 3, "buffs": {"y": 1}}}, "allies": {}, "log": {"new": 2},
                   "list": [{"b": 1}]}
    assert "__delete__" not in str(dst)


# ----- a change made for one save never lands in another (issue #120) -----

def test_a_transaction_from_before_a_switch_is_refused(tmp_path):
    from hqgm.store import SaveSwitched, Write

    async def go():
        a = DocStore(tmp_path / "a.json")
        await a.set("game/state", {"rev": 1})
        b = DocStore(tmp_path / "b.json")
        await b.set("game/state", {"rev": 9})
        gen = a.generation
        await a.switch(tmp_path / "b.json")
        assert a.generation == gen + 1
        with pytest.raises(SaveSwitched):
            await a.transaction([Write("game/state", {"rev": 2})], generation=gen)
        assert a.get("game/state").data == {"rev": 9}
        await a.transaction([Write("game/state", {"rev": 10})], generation=a.generation)   # the current one is fine
    run(go())


# ----- slot switch order & non-blocking save (issue #14) -----

def test_switch_updates_info_and_runs_on_load_before_notifying_listeners(tmp_path):
    async def go():
        a = DocStore(tmp_path / "a.json")
        a.info = {"slot": "a", "name": "Old"}
        await a.set("game/state", {"schemaVersion": 1, "rev": 1})
        b = DocStore(tmp_path / "b.json")
        await b.set("game/state", {"schemaVersion": 0, "rev": 2})

        heard: list[tuple[str, dict | None, dict]] = []

        async def listener(path, doc):
            heard.append((path, dict(doc.data) if doc else None, dict(a.info)))

        a.add_listener(listener)

        async def migrate():
            cur = a.get("game/state")
            assert cur is not None and a.info == {"slot": "b", "name": "New"}
            await a.set("game/state", {**cur.data, "schemaVersion": 1, "migrated": True})

        loaded = await a.switch(tmp_path / "b.json", info={"slot": "b", "name": "New"}, on_load=migrate)
        assert loaded is True
        # Listeners receive gone for old slot, then ONLY the migrated doc with new store.info.
        assert heard == [
            ("game/state", None, {"slot": "b", "name": "New"}),
            ("game/state", {"schemaVersion": 1, "rev": 2, "migrated": True}, {"slot": "b", "name": "New"}),
        ]
    run(go())


def test_save_retries_do_not_block_the_event_loop(tmp_path, monkeypatch):
    import asyncio
    import time

    import hqgm.store as st_mod

    ticks = 0
    real_write = st_mod.write_json_atomic

    def slow_atomic(path, payload):
        time.sleep(0.08)
        real_write(path, payload)

    monkeypatch.setattr(st_mod, "write_json_atomic", slow_atomic)

    async def ticker():
        nonlocal ticks
        for _ in range(5):
            await asyncio.sleep(0.01)
            ticks += 1

    async def go():
        store = DocStore(tmp_path / "nb.json")
        await asyncio.gather(store.set("game/state", {"rev": 1}), ticker())
        assert ticks >= 3

    run(go())

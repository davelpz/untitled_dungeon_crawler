"""Ask Zargon and quest endings without "go" (issue #105, step 3): the question and its answer (hqgm.rules.ask), who
ends a quest and when (hqgm.rules.ending), what Claude is told for both (hqgm.rules.brief), and the server doing it by
itself (hqgm.auto_zargon). Claude is a pretend one throughout: nothing goes online."""

from __future__ import annotations

import asyncio

import pytest
from rigs import FX, QUEST, orc, turn_of, zturn
from test_zargon_voice import MEMORY, Fake, game, logged, until

from hqgm import actions, gm_tools, zargon_voice
from hqgm.auto_zargon import AutoZargon
from hqgm.changes import start_quest
from hqgm.mind import MindError
from hqgm.rules import Illegal, ask, brief, ending
from hqgm.rules.options import hero_options
from hqgm.rules.zargon import board_notes, does_alone, next_step
from hqgm.store import DocStore
from hqgm.zargon_voice import ZargonVoice, task_text

VOICE = {"autoZargon": True, "zargonVoice": "opus"}


def asking(text: str | None = "Can I attack diagonally?", **state) -> dict:
    s = turn_of("elf") | state
    actions.apply_action(s, QUEST, "request", {"hero": "elf", "kind": "other", "text": text}, FX)
    return s


def won(*fallen: str, **state) -> dict:
    """Quest 1 won: Verag destroyed and everyone on the stairway, but for the ``fallen``."""
    s = turn_of("barbarian") | {"dead": ["ga1"]} | state
    for i, hid in enumerate(s["heroes"]):
        s["heroes"][hid].update(x=1 + i % 2, y=14 + i // 2)
    for hid in fallen:
        s["heroes"][hid].update(alive=False, body=0, x=6, y=15)
    ending.check(s, QUEST)
    assert s["questOver"]["outcome"] == "won"
    return s


# ----- the question -----

def test_a_question_keeps_its_words_and_costs_no_action():
    s = asking("  Can I \n attack diagonally?  ", **VOICE)
    assert s["requests"][0]["text"] == "Can I attack diagonally?" and not s["turn"].get("actionDone")
    assert s["log"][-1]["m"] == 'Elf asks Malakor: "Can I attack diagonally?"'
    assert next_step(s)["auto"] == "answer" and board_notes(s)["zargonAnswers"] is True


def test_without_a_voice_it_waits_for_go_as_before():
    for off in ({}, {"autoZargon": True}, {"zargonVoice": "opus"}):
        s = asking(**off)
        assert next_step(s)["do"] == "resolve" and does_alone(s) is None
        assert s["log"][-1]["m"].endswith("Type go in Claude.") and board_notes(s)["zargonAnswers"] is False
    assert next_step(asking(None, **VOICE))["do"] == "resolve"            # no words: only Claude's app can ask back


def test_a_hero_has_one_open_question_and_not_an_endless_one():
    s = asking(**VOICE)
    actions.apply_action(s, QUEST, "request", {"hero": "elf", "kind": "other", "text": "And twice?"}, FX)
    assert [r["text"] for r in s["requests"]] == ["And twice?"]
    with pytest.raises(Illegal, match="under 300"):
        actions.apply_action(s, QUEST, "request", {"hero": "elf", "kind": "other", "text": "why " * 100}, FX)


def test_a_question_nobody_answered_does_not_hold_up_the_monsters():
    s = zturn(orc("or1", 3, 15)) | VOICE
    s["requests"] = [{"hero": "elf", "kind": "other", "text": "Why?", "round": 1, "x": 1, "y": 15}]
    assert does_alone(s) == "answer"
    ask.no_answer(s, s["requests"][0])
    assert does_alone(s) == "zargon_turn" and len(s["requests"]) == 1 and "type go in Claude" in s["log"][-1]["m"]
    s["requests"].append({"hero": "elf", "kind": "ruling", "round": 1, "x": 1, "y": 15})
    assert next_step(s)["do"] == "resolve"                                # a search half done does


def test_the_report_for_a_question_has_the_cards_and_no_secrets():
    s = asking("Can the Dwarf use a Crossbow or the Flask of Purple Liquid?", **VOICE)
    s["items"] = {"dwarf": ["Flask of Purple Liquid"], "elf": ["Potion of Healing"]}
    secret = {**QUEST, "notes": {"A": {"text": "SECRET"}}, "monsters": [{**orc("hidden", 20, 2), "name": "SECRET"}]}
    text = brief.question_brief(s, secret, s["requests"][0])
    assert "- Crossbow: " in text and "requires clear line of sight" in text
    assert "- Flask of Purple Liquid: no card; nobody knows" in text and "- Potion of Healing: " in text
    assert "SECRET" not in text and "Your notes" not in text
    assert "asks: Can the Dwarf use" in text.splitlines()[-1]


def test_the_report_for_a_question_has_the_whole_partys_cards():
    s = asking("How much damage does magic do?", **VOICE)
    s["items"] = {"dwarf": ["Heroic Brew"]}
    text = brief.question_brief(s, QUEST, s["requests"][0])
    for card in ("Fireball", "Firebolt", "Heroic Brew", "Shortsword"):       # the Wizard's, the Dwarf's, ...
        assert text.count(f"- {card}: ") == 1 and "nobody knows" not in text
    assert "free Attack Action" in text


def test_every_task_has_its_text():
    assert all(task_text(t).startswith("You are Malakor") for t in ("turn", "ending", "question"))
    both = task_text("question", "rules")
    assert "Rules come only from" in both and "The rules at this table" in both


def test_claudes_app_answers_on_the_same_scroll():
    async def run():
        store, auto = await at_table(asking(), Fake())
        assert (await gm_tools.resolve_request(store, ruling="Only with a longsword or a staff."))["ok"]
        assert game(store)["note"]["kind"] == "answer" and game(store)["note"]["title"] == "Can I attack diagonally?"
        await auto.stop()
    asyncio.run(run())


# ----- who ends a quest -----

def test_a_quest_ends_by_itself_only_when_nothing_is_left_to_do_or_decide():
    assert does_alone(won(autoZargon=True)) == "end_quest"
    assert next_step(won())["do"] == "end_quest" and does_alone(won()) is None       # the setting is off
    s = won("dwarf", autoZargon=True)                                                # whose things go where?
    assert does_alone(s) is None and ending.view(s)["ask"] is True
    assert hero_options(s)["ending"]["fallen"] == [{"hero": "dwarf", "heirs": ["barbarian", "elf", "wizard"]}]
    s = won(autoZargon=True)
    s["heroes"]["elf"].update(x=6, y=15)                   # won, but still in the dungeon (Quest 10's kind of goal)
    assert does_alone(s) is None and ending.view(s) == {"soon": False, "fallen": [], "ask": False}


def test_all_fallen_is_the_end_without_a_question():
    s = turn_of("elf") | {"autoZargon": True}
    for h in s["heroes"].values():
        h.update(alive=False, body=0)
    ending.check(s, QUEST)
    assert ending.view(s) == {"soon": True, "fallen": [], "ask": False} and next_step(s)["outcome"] == "failed"
    assert "Press End" not in s["log"][-1]["m"]


def test_the_players_must_say_who_carries_a_fallen_heros_things():
    s = won("dwarf")
    for bad in (None, {}, {"dwarf": "dwarf"}, {"dwarf": "gandalf"}, {"elf": "wizard"}):
        with pytest.raises(Illegal, match="the Dwarf's things"):
            actions.run_action(s, QUEST, "end_quest", {"give": bad}, FX)
    actions.run_action(s, QUEST, "end_quest", {"give": {"dwarf": None}}, FX)
    assert s["ending"] == {"give": {"dwarf": None}} and does_alone(s) == "end_quest"
    with pytest.raises(Illegal, match="already ending"):
        actions.run_action(s, QUEST, "end_quest", {"give": {"dwarf": None}}, FX)


def test_a_quest_still_going_cannot_be_ended():
    with pytest.raises(Illegal, match="not over"):
        actions.run_action(turn_of("elf"), QUEST, "end_quest", {}, FX)
    s = won()
    actions.run_action(s, QUEST, "end_quest", {}, FX)
    s["heroes"]["elf"].update(x=6, y=15)                   # somebody stepped off the stairs
    ending.check(s, QUEST)
    assert "ending" not in s and "questOver" not in s


def test_an_escaped_hero_can_carry_a_friends_things():
    s = won("dwarf")
    s["heroes"]["elf"].update(escaped=True, alive=False)
    assert "elf" in ending.fallen(s)[0]["heirs"]


# ----- the server does it -----

async def at_table(state: dict, fake: Fake) -> tuple[DocStore, AutoZargon]:
    store = DocStore()
    await start_quest(store, 1, "zargon")
    auto = AutoZargon(store, pause=0.0, voice=ZargonVoice(store, fake, 1.0))
    store.add_listener(auto)
    await store.set("game/state", state | {"rev": game(store)["rev"]})
    return store, auto


def test_his_answer_comes_as_a_scroll_and_aloud():
    async def run():
        fake = Fake({"answer": "Only with a longsword or a staff, little Elf."})
        store, auto = await at_table(asking(**VOICE), fake)
        await until(lambda: not game(store)["requests"])
        s = game(store)
        assert s["note"] | {"id": "", "ts": 0} == {
            "id": "", "ts": 0, "kind": "answer", "eyebrow": "The Elf asks Malakor", "title": "Can I attack diagonally?",
            "text": "Only with a longsword or a staff, little Elf.", "gold": 0, "hero": "elf"}
        assert s["speech"]["text"] == s["note"]["text"] and s["active"] == "elf"
        memory = store.get(MEMORY).data
        assert memory["calls"] == 1 and memory["cost"] == 0.006 and "notes" not in memory      # only its price
        await auto.stop()
    asyncio.run(run())


@pytest.mark.parametrize("data", [MindError("the Claude API could not be reached"), {"answer": ""}, {"line": "Hm."}])
def test_no_answer_leaves_the_question_for_go_and_is_not_asked_again(data):
    async def run():
        fake = Fake(data)
        store, auto = await at_table(asking(**VOICE), fake)
        await until(lambda: game(store)["requests"][0].get("unanswered"))
        await asyncio.sleep(0.05)
        assert len(fake.prompts) == 1 and next_step(game(store))["do"] == "resolve" and game(store)["autoZargon"] is True
        assert logged(store, "gives no answer to the Elf") == 1
        await auto.stop()
    asyncio.run(run())


def test_too_slow_an_answer_counts_as_none(monkeypatch):
    monkeypatch.setattr(zargon_voice, "QUESTION_LIMIT", 0.05)

    async def run():
        store, auto = await at_table(asking(**VOICE), Fake({"answer": "Late."}, wait=0.5))
        await until(lambda: game(store)["requests"][0].get("unanswered"))
        assert logged(store, "Late.") == 0
        await auto.stop()
    asyncio.run(run())


def test_a_step_taken_meanwhile_does_not_lose_the_answer():
    async def run():
        store, auto = await at_table(asking(**VOICE), Fake({"answer": "No."}, wait=0.1))
        await asyncio.sleep(0.03)
        await actions.act(store, "adjust_hp", {"hero": "elf", "delta": -1})
        await until(lambda: not game(store)["requests"])
        assert game(store)["note"]["text"] == "No." and game(store)["heroes"]["elf"]["hp"] == 9
        await auto.stop()
    asyncio.run(run())


def test_mentor_closes_the_quest_and_zargon_has_the_last_word():
    async def run():
        fake = Fake({"epilogue": "Well done, my friends.", "line": "Enjoy it while it lasts.",
                     "remember": ["They broke Verag in Quest 1."],
                     "forget": []})
        store, auto = await at_table(won(**VOICE), fake)
        await until(lambda: game(store)["phase"] == "armory")
        note = game(store)["note"]
        assert note["kind"] == "ending" and note["text"] == "Well done, my friends."
        assert game(store)["speech"]["text"] == "Enjoy it while it lasts." and logged(store, "Enjoy it while it lasts.") == 1
        assert logged(store, "Well done, my friends.") == 0
        assert store.get(MEMORY).data["lines"] == ["Enjoy it while it lasts."]          # Mentor's words are not his
        assert store.get("campaign").data["completed"] == [1] and "ending" not in game(store)
        assert store.get(MEMORY).data["notes"] == ["They broke Verag in Quest 1."]
        assert len(fake.prompts) == 1 and "The heroes have won" in fake.prompts[0]
        await auto.stop()
    asyncio.run(run())


@pytest.mark.parametrize("voice", [{}, {"autoZargon": True}, VOICE])
def test_the_button_ends_it_whatever_the_settings_and_without_claude(voice):
    """A hero fell, so nothing ends by itself. The players choose, and the quest ends with the plain words."""
    async def run():
        s = won("dwarf", **voice)
        s["items"] = {"dwarf": ["Potion of Healing"]}
        store, auto = await at_table(s, Fake(MindError("no account")))
        await asyncio.sleep(0.05)
        assert game(store)["phase"] == "heroes"
        await actions.act(store, "end_quest", {"give": {"dwarf": "elf"}})
        await until(lambda: game(store)["phase"] == "armory")
        assert "triumph" in game(store)["note"]["text"]
        assert "The Dwarf fell. The Elf carries their things home." in game(store)["note"]["lines"]
        assert "Potion of Healing" in store.get("campaign").data["heroes"]["elf"]["items"]
        await auto.stop()
    asyncio.run(run())


def test_an_ending_is_dropped_when_another_campaign_is_opened(tmp_path):
    async def run():
        store, auto = await at_table(won(**VOICE), Fake({"epilogue": "The end.", "line": "", "remember": [], "forget": []},
                                                     wait=0.1))
        await asyncio.sleep(0.03)
        await store.switch(tmp_path / "other.json")
        await start_quest(store, 1, "zargon")
        await asyncio.sleep(0.2)
        assert game(store)["phase"] == "heroes" and logged(store, "is over") == 0 and store.get(MEMORY) is None
        await auto.stop()
    asyncio.run(run())


def test_stepping_off_the_stairs_in_time_keeps_the_quest_open():
    async def run():
        store, auto = await at_table(won(**VOICE), Fake({"epilogue": "The end.", "line": "", "remember": [], "forget": []},
                                                     wait=0.1))
        await asyncio.sleep(0.03)
        await store.merge("game/state", {"heroes": {"elf": {"x": 6, "y": 15}}, "questOver": {"__delete__": True}})
        await asyncio.sleep(0.2)
        assert game(store)["phase"] == "heroes"
        await auto.stop()
    asyncio.run(run())

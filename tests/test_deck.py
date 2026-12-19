from hqgm import deck


def test_full_deck_has_24_cards():
    assert sum(deck.full_deck().values()) == 24


def test_the_deck_built_from_cards_json_is_the_2021_deck():
    """The 24-card GDD v1.4 Treasure Deck is built from data/cards.json."""
    assert deck.full_deck(["base"]) == {
        "Gold Coins (15)": 2, "Gold Coins (25)": 2, "Jewels": 2, "Gem": 2,
        "Potion of Healing": 3, "Potion of Strength": 1, "Potion of Defense": 1, "Heroic Brew": 1,
        "Hazard! (pit)": 2, "Hazard! (arrow)": 2, "Wandering Monster": 6}
    assert {n for n in deck.full_deck() if deck.returns_to_deck(n)} == {
        "Hazard! (pit)", "Hazard! (arrow)", "Wandering Monster"}
    assert "pit" in deck.card_of("Hazard! (pit)")["text"] and "arrow" in deck.card_of("Hazard! (arrow)")["text"]
    assert deck.new_deck(1, set_ids=["base"])["remaining"] == deck.full_deck()
    assert deck.full_deck([]) == {}                              # no set turned on: no cards


def test_draw_rules():
    d = deck.new_deck(1)
    for _ in range(200):
        card, patch = deck.draw(d, "elf", 1)
        before = d["remaining"][card]
        after = patch["remaining"][card]
        if deck.returns_to_deck(card):
            assert after == before
        else:
            assert after == before - 1
        assert patch["drawn"][-1] == {"round": 1, "hero": "elf", "card": card}
        d = {**d, **patch}
        if sum(d["remaining"].values()) == sum(n for c, n in d["remaining"].items() if deck.returns_to_deck(c)):
            break


def test_minus_carry_over():
    d = deck.new_deck(2, {"Potion of Healing": 1})
    assert d["remaining"]["Potion of Healing"] == 2

import autosfx
import systems

RULES = {"action_rules": [{"sfx": "sword", "words": ["longsword", "attack"]},
                          {"sfx": "spell", "words": ["fireball"]}],
         "result_sounds": {"crit": "big-hit"}, "result_delay_ms": 500}


def test_action_then_result_sting():
    picks = autosfx.choose("Longsword attack: 1d20 (**20**) + 7", RULES, systems.get("d20"))
    assert picks == [("sword", 0.0), ("big-hit", 0.5)]


def test_system_default_sound_when_campaign_has_none():
    picks = autosfx.choose("2 successes, 1 despair", {"action_rules": []}, systems.get("swffg"))
    assert picks == [("fail-sting", 0.0)]


def test_known_result_keys_from_our_own_roll():
    picks = autosfx.choose("", RULES, systems.get("d20"), result_keys=["crit"])
    assert picks == [("big-hit", 0.0)]


def test_nothing_matches():
    assert autosfx.choose("I walk to the shop", RULES, systems.get("d20")) == []

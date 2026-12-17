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


def test_every_default_sound_is_in_the_starter_library():
    """Any sound a system, genre or the starter campaign uses must be built by fetch_sfx.py."""
    import re

    import setup
    src = open(setup.os.path.join(setup.BASE, "fetch_sfx.py"), encoding="utf-8").read()
    provided = set(re.findall(r'^\s+"([a-z0-9-]+)":\s+\(', src, re.M))
    used = {"alarm-short"}  # Blades clock-full sound
    for cls in systems.SYSTEMS.values():
        used |= set(cls.result_sounds.values())
    for genre in setup.preset("genres.yaml")["genres"].values():
        used |= {r["sfx"] for r in genre["action_rules"]}
    _, _, _, scenes, trackers, _ = setup.starter()
    used |= {s["sfx"] for s in scenes.values() if "sfx" in s}
    for t in trackers.values():
        used |= {lvl["sfx"] for lvl in t["levels"].values() if "sfx" in lvl}
    assert used <= provided, sorted(used - provided)

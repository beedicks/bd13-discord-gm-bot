import pytest

import systems
from systems import blades, coc, pbta, swffg
from systems.base import roll_expression


def test_every_system_loads():
    for key, cls in systems.SYSTEMS.items():
        s = cls()
        assert s.key == key and s.name and s.blurb
        for res in s.result_sounds:
            assert res in s.results, f"{key}: sound for unknown result {res}"


def test_unknown_system_falls_back_to_generic():
    assert systems.get("nonsense").key == "generic"
    assert systems.get(None).key == "generic"


@pytest.mark.parametrize("expr", ["d20", "2d6+1", "4d6kh3", "2d20kl1", "d%", "3d8 - 2"])
def test_dice_expressions(expr):
    dice, kept, total, sides, mod = roll_expression(expr)
    assert all(1 <= d <= sides for d in dice)
    assert total == sum(dice[i] for i in kept) + mod


def test_bad_dice_expression():
    with pytest.raises(ValueError):
        roll_expression("banana")


def test_keep_highest_keeps_the_right_count():
    for _ in range(50):
        dice, kept, total, _, _ = roll_expression("4d6kh3")
        assert len(kept) == 3 and total == sum(sorted(dice)[1:])


def test_d20_detects_avrae_crits_and_words():
    d20 = systems.get("d20")
    assert d20.detect("Attack: 1d20 (**20**) + 5 = `25`")[0] == "crit"
    assert "fumble" in d20.detect("Attack: 1d20 (**1**) + 5 = `6`")
    assert d20.detect("rolled a natural 20!") == ["crit"]
    assert d20.detect("1d20 (12) + 3 = 15") == []


def test_d20_advantage():
    msg, keys = systems.get("d20").roll("d20+2", advantage="adv")
    assert "advantage" in msg and "+2" in msg


def test_swffg_dice_faces_and_net():
    assert len(swffg.DICE["proficiency"]) == 12 and len(swffg.DICE["ability"]) == 8
    assert sum(f[4] for f in swffg.DICE["proficiency"]) == 1      # one Triumph face
    assert sum(f[5] for f in swffg.DICE["challenge"]) == 1        # one Despair face
    net = swffg.roll_pool({"ability": 0})
    assert net == {"success": 0, "advantage": 0, "triumph": 0, "despair": 0}
    assert "Failure" in swffg.describe(net)
    assert systems.get("swffg").detect("2 Successes, 1 Triumph") == ["triumph"]


@pytest.mark.parametrize("roll,skill,key", [
    (1, 50, "critical"), (100, 60, "fumble"), (97, 40, "fumble"), (97, 60, "failure"),
    (10, 50, "extreme"), (25, 50, "hard"), (50, 50, "regular"), (51, 50, "failure")])
def test_coc_success_levels(roll, skill, key):
    assert coc.level(roll, skill)[0] == key


def test_coc_bonus_dice_pick_lowest():
    for _ in range(30):
        pick, vals = coc.d100(bonus=2)
        assert pick == min(vals) and len(vals) == 3


def test_pbta_bands():
    for _ in range(50):
        a, b, total, key, _ = pbta.roll_move(0)
        assert key == ("strong" if total >= 10 else "weak" if total >= 7 else "miss")


def test_blades_outcomes():
    for _ in range(50):
        dice, key, _ = blades.action(3)
        if dice.count(6) >= 2:
            assert key == "critical"
        elif max(dice) == 6:
            assert key == "success"
    dice, key, _ = blades.action(0)
    assert len(dice) == 2 and key != "critical"

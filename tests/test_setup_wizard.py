"""Runs the setup wizard with scripted answers (no Discord, no microphone)."""
import yaml
import pytest

import setup


@pytest.fixture
def wizard(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "CAMPAIGN", str(tmp_path / "campaign"))
    monkeypatch.setattr(setup, "ENV_FILE", str(tmp_path / ".env"))

    def feed(answers):
        it = iter(answers)
        monkeypatch.setattr(setup, "INPUT", lambda prompt="": next(it))
    return feed, tmp_path / "campaign"


def read(folder, name):
    with open(folder / name, encoding="utf-8") as f:
        return yaml.safe_load(f)


def test_defaults_write_a_complete_campaign(wizard):
    _, folder = wizard
    setup.save_all(*setup.starter())
    for name in ("settings.yaml", "npcs.yaml", "voices.yaml", "scenes.yaml", "trackers.yaml",
                 "autosfx.yaml", "handouts.yaml", "schedule.yaml", "jobs.yaml"):
        assert (folder / name).is_file(), name
    voices = read(folder, "voices.yaml")["voices"]
    assert set(voices) >= {"me", "bot", "innkeeper", "villain"}
    scenes = read(folder, "scenes.yaml")["scenes"]
    assert all((folder / s["music"]).is_dir() for s in scenes.values())


def test_scripted_walkthrough(wizard):
    feed, folder = wizard
    cfg, npcs, voices, scenes, trackers, autosfx = setup.starter()
    npcs = {"bot": npcs["bot"]}
    feed([
        # persona
        "The Salt Road", "Grim", "a sardonic raven who keeps the company's ledger", "Company Ledger", "Contract",
        "", "the traitor's name",
        # system: d20 is option 2, genre fantasy is option 1
        "2", "1",
        # npcs: add one, then stop
        "y", "Captain Vey", "vey", "", "n",
        # voices: bot -> robot (1), no preview; vey -> giant (2)
        "1", "n", "2",
        # scenes: add one, then no; trackers: none
        "y", "The Docks", "docks", "Fog and gulls", "", "wood-door", "Hook: a body in the water", "n", "n",
    ])
    cfg, npcs = setup.step_persona(cfg, npcs)
    cfg, autosfx = setup.step_system(cfg, autosfx)
    npcs = setup.step_npcs(npcs)
    voices = setup.step_voices(npcs, {})
    scenes, trackers = setup.step_scenes({}, {}, cfg)
    setup.save_all(cfg, npcs, voices, scenes, trackers, autosfx)

    s = read(folder, "settings.yaml")
    assert s["system"] == "d20" and s["bot_name"] == "Grim" and s["campaign_name"] == "The Salt Road"
    assert "traitor" in s["recap_rules"][0]
    assert read(folder, "npcs.yaml")["npcs"]["vey"]["name"] == "Captain Vey"
    v = read(folder, "voices.yaml")["voices"]
    assert v["bot"]["preset"] == "robot" and v["vey"]["preset"] == "giant" and v["vey"]["key"] == "2"
    sc = read(folder, "scenes.yaml")["scenes"]["docks"]
    assert sc["sfx"] == "wood-door" and (folder / "audio/music/docks").is_dir()
    a = read(folder, "autosfx.yaml")
    assert a["result_sounds"] == {"crit": "success-sting", "fumble": "fail-sting"}


def test_invite_url_has_bot_and_commands_scopes():
    url = setup.invite_url(123)
    assert "client_id=123" in url and "scope=bot+applications.commands" in url


def test_voice_presets_build(monkeypatch):
    pytest.importorskip("pedalboard")
    import numpy as np
    from voicefx import make_chain
    lib = setup.preset("voices.yaml")["presets"]
    x = (np.random.default_rng(0).standard_normal((1, 4800)) * 0.1).astype(np.float32)
    for key, p in lib.items():
        chain = make_chain(p["effects"])
        y = np.concatenate([chain.process(x[:, i:i + 480], 48000) for i in range(0, 4800, 480)], axis=1)
        assert y.shape == x.shape and np.isfinite(y).all(), key

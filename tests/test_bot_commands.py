"""Builds the slash-command tree for every game system (catches bad command definitions)."""
import asyncio

import pytest

import systems


@pytest.mark.parametrize("key", list(systems.SYSTEMS))
def test_commands_register(key, tmp_path, monkeypatch):
    import bot as botmod
    import setup

    monkeypatch.setattr(setup, "CAMPAIGN", str(tmp_path))
    cfg, *rest = setup.starter()
    cfg["system"] = key
    setup.save_all(cfg, *rest)
    monkeypatch.setattr(botmod, "CAMPAIGN", str(tmp_path))
    monkeypatch.setattr(botmod, "STATE_FILE", str(tmp_path / "state.json"))

    async def build():
        b = botmod.BD13()
        botmod.register_commands(b)
        names = {c.name for c in b.tree.get_commands()}
        await b.close()
        return names

    names = asyncio.run(build())
    assert {"roll", "scene", "npc", "recap", "job", "track", "voice"} <= names
    extra = {"d20": {"initiative"}, "swffg": {"destiny", "obligation"}, "blades": {"clock"}}
    assert extra.get(key, set()) <= names

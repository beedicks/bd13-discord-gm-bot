"""Auto sound effects: picks sounds for dice-roll posts from other dice bots.

Works with Avrae, RPG Sessions, Dice Maiden and anything else that posts rolls
as text or embeds. The game system (systems/) decides what a roll's result was
(a crit, a Triumph, a miss); campaign/autosfx.yaml says which sound goes with
each result and which words in a roll pick an action sound. bot.py plays them.
"""

import re

from systems.base import has_word


def message_text(message):
    """Collect every bit of readable text in a Discord message (content + embeds)."""
    parts = [message.content or ""]
    for e in message.embeds:
        parts += [e.title or "", e.description or ""]
        if e.author and e.author.name:
            parts.append(e.author.name)
        if e.footer and e.footer.text:
            parts.append(e.footer.text)
        for f in e.fields:
            parts += [f.name or "", f.value or ""]
    text = "\n".join(p for p in parts if p)
    text = re.sub(r"<a?:\w+:\d+>", " ", text)   # custom dice emoji
    return re.sub(r"<[@#&!]+\d+>", " ", text)     # user / channel mentions


def action_sound(text, rules):
    for rule in rules.get("action_rules", []) or []:
        if any(has_word(text, w) for w in rule.get("words", [])):
            return rule["sfx"]
    return None


def result_sound(keys, rules, system):
    mapping = {**system.result_sounds, **(rules.get("result_sounds") or {})}
    for k in keys:
        if mapping.get(k):
            return mapping[k]
    return None


def choose(text, rules, system, result_keys=None):
    """Return a list of (sfx_name, delay_seconds) for this roll.

    result_keys: already known (from our own /roll); otherwise the system reads them from the text.
    """
    picks = []
    act = action_sound(text, rules) if text else None
    if act:
        picks.append((act, 0.0))
    keys = result_keys if result_keys is not None else system.detect(text)
    res = result_sound(keys, rules, system)
    if res:
        delay = float(rules.get("result_delay_ms", 700)) / 1000.0
        picks.append((res, delay if picks else 0.0))
    return picks

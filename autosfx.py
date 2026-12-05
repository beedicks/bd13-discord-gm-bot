"""Auto sound effects: picks sounds for dice-roll posts from RPG Sessions.

The rules live in campaign/autosfx.yaml. This module only reads text and
decides which sounds to play; bot.py does the playing.
"""

import re

DICE_WORDS = ("success", "failure", "advantage", "threat", "triumph", "despair", "rolled")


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


def looks_like_roll(text):
    t = text.lower()
    return any(w in t for w in DICE_WORDS)


def _has_word(text, word):
    pat = r"(?<![a-z0-9])" + re.escape(word.lower()) + r"(?![a-z0-9])"
    return re.search(pat, text) is not None


def result_count(text, word):
    """How many of a result ('triumph', 'despair') the roll shows. 0 if none."""
    t = text.lower()
    nums = re.findall(r"(\d+)\s*(?:x\s*)?" + word + r"s?\b", t)
    if nums:
        return sum(int(n) for n in nums)
    nums = re.findall(word + r"s?\s*[:x]?\s*(\d+)", t)
    if nums:
        return sum(int(n) for n in nums)
    return 1 if _has_word(t, word) or _has_word(t, word + "s") else 0


def choose(text, rules):
    """Return a list of (sfx_name, delay_seconds) for this roll text."""
    t = text.lower()
    picks = []
    for rule in rules.get("action_rules", []) or []:
        if any(_has_word(t, w) for w in rule.get("words", [])):
            picks.append((rule["sfx"], 0.0))
            break
    delay = float(rules.get("result_delay_ms", 700)) / 1000.0
    results = rules.get("result_sounds", {}) or {}
    for word, sfx in results.items():
        if sfx and result_count(t, word) > 0:
            picks.append((sfx, delay if picks else 0.0))
            break  # one result sting per roll (triumph listed first wins)
    return picks

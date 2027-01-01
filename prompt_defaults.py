"""Per-workspace prompt pairs, keyed by the number of distinct characters."""
import json
from pathlib import Path

from roles import references


def prompt_key(params):
    return str(len({ref["character_id"] for ref in references(params)}))


def pair(params):
    return {key: params[key] for key in ("positive", "negative")}


def examples(workflow):
    result = {"0": pair(workflow.defaults)}
    if workflow.moss:
        folder = Path(__file__).with_name("prompts")
        for key, name in (("1", "single"), ("2", "dual")):
            text = (folder / f"moss-{name}.txt").read_text(encoding="utf-8").strip()
            result[key] = dict(positive=text, negative="")
        # Avoid reusing a two-person prompt when selecting a larger Moss group.
        for count in range(3, 8):
            result[str(count)] = dict(
                positive=f"{count} people gather around a cafe table beside a tall window in a Japanese anime illustration. "
                         "One holds up an open sketchbook while the others look at the drawing and smile. "
                         "Everyone is visible in a single wide shot, lit by warm afternoon sunlight.",
                negative="")
    else:
        negative = "worst quality, low quality, score_1, score_2, score_3, blurry, jpeg artifacts, bad anatomy, extra limbs, text, watermark, signature, split screen"
        result["1"] = dict(
            positive="masterpiece, best quality, score_7, safe, 1girl, solo, upper body, sitting at a cafe table, holding a teacup, looking at viewer, gentle smile, window, flower vase, afternoon sunlight",
            negative=negative)
        result["2"] = dict(
            positive="masterpiece, best quality, score_7, safe, 2girls, upper body, sitting across from each other at a cafe table, one showing an open sketchbook, the other smiling at the drawing, teacup, window, afternoon sunlight",
            negative=negative)
    return result


def load(db, key):
    return json.loads(db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()[0])


def save(db, key, value):
    db.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, json.dumps(value)))


def initialize(db, presets):
    defaults = load(db, "defaults")
    key = prompt_key(defaults)
    if db.execute("SELECT 1 FROM settings WHERE key='prompt_defaults'").fetchone():
        # Older Moss migrations may have updated the active text before this step.
        saved = load(db, "prompt_defaults")
        if saved[key] != pair(defaults):
            saved[key] = pair(defaults)
            save(db, "prompt_defaults", saved)
        return
    # Before per-mode defaults, even a selected character inherited the Style
    # prompt. Replace only untouched fields. Preserve any user-edited text.
    saved = dict(presets)
    saved[key] = {k: presets[key][k] if v == presets["0"][k] else v
                  for k, v in pair(defaults).items()}
    save(db, "prompt_defaults", saved)
    if saved[key] != pair(defaults):
        save(db, "defaults", dict(defaults, **saved[key]))


def update(db, key, prompt, defaults=None):
    """Keep the active snapshot used by the collector in the same transaction."""
    saved = load(db, "prompt_defaults")
    saved[key] = prompt
    save(db, "prompt_defaults", saved)
    if defaults is None:
        defaults = load(db, "defaults")
    if prompt_key(defaults) == key:
        save(db, "defaults", dict(defaults, **prompt))

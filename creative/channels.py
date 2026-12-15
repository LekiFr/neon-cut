"""Styles of real YouTube channels (creative/styly_kanalu.json): measured from their videos and checked by eye.

An entry sets the whole cut, not only a nudge: the base style, the options (memes, captions, effects, where the camera
sits and how big) and the producer's knobs (zooms, sounds per minute...), plus the reference videos for the tempo.
"""
import json
from pathlib import Path

FILE = Path(__file__).with_name("styly_kanalu.json")


def library():
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def knobs(style, name):
    """The style with the channel's own knobs on top (unknown channel: unchanged)."""
    ch = library().get(name or "")
    return dict(style, **ch["knobs"], label=f"{style['label']} · {name}") if ch and ch.get("knobs") else style

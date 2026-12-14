"""CREATIVE – the creative producer of NEON CUT, a program of its own (it imports nothing from neoncut).

NEON CUT is the working editor: transcript, sound analysis, camera, cutting at quiet points, mix and render.
The producer decides the content: which stories and the teaser (stories.py), where and how long memes go (memes.py),
and in producer.py camera motion and shots, effects, captions, pictures, sound effects, music and volumes.
The editor lends its hands (free slots, when the player talks, fetching and measuring files).
Stories and memes also run alone for testing: `python -m creative <task>`, facts (JSON) on stdin, plan on stdout.
"""
from .stories import plan_stories
from .memes import plan_memes
from .producer import Producer

TASKS = {"stories": plan_stories, "memes": plan_memes}

"""python -m creative <stories|memes>  –  facts (JSON) on stdin, plan (JSON) on stdout."""
import json
import sys

from . import TASKS


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in TASKS:
        sys.exit("použití: python -m creative " + "|".join(TASKS))
    facts = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    plan = TASKS[sys.argv[1]](facts)
    sys.stdout.buffer.write(json.dumps(plan, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()

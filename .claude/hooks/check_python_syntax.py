"""PostToolUse hook: syntax-check a Python file right after Claude edits it.

CLAUDE.md says the bot can't be run locally, and CI runs py_compile on every
file, so this catches the same errors the moment the file is saved instead
of after a CI round trip.

Reads the hook JSON on stdin. Exit 0 = fine (or not a .py file). Exit 2 =
syntax error; stderr goes back to Claude so it fixes the file.
Uses compile() rather than py_compile so no .pyc files are written.
Works the same on Windows (Git Bash) and Linux.
"""

import json
import sys


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0  # never get in the way if the input is odd
    tool_input = payload.get("tool_input") or {}
    path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    if not path.lower().endswith(".py"):
        return 0
    try:
        with open(path, "rb") as fh:
            source = fh.read()
    except OSError:
        return 0  # file was removed or moved; nothing to check
    try:
        compile(source, path, "exec")
    except SyntaxError as exc:
        print(
            f"Python syntax error in {path} line {exc.lineno}: {exc.msg}\n"
            f"{(exc.text or '').rstrip()}",
            file=sys.stderr,
        )
        return 2
    except ValueError as exc:  # e.g. null bytes in the file
        print(f"Python file {path} can't be compiled: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

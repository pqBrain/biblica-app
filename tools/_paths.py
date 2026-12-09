"""P8.5s: put tools/ and its groups on sys.path, so `import ledger` works from any folder.

The Mac-only tools live in groups (tools/ocr, tools/corpus, tools/eval); the modules the PC app
ships stay at the top of tools/. A script in a group does

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tools/
    import _paths  # noqa: E402,F401

and then imports any tool by its plain name. `script("pipeline.py")` gives a tool's path.
Standard library only.
"""
from __future__ import annotations

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
GROUPS = ("ocr", "corpus", "eval")

for _d in (TOOLS, *(TOOLS / g for g in GROUPS)):
    if str(_d) not in sys.path:
        sys.path.append(str(_d))


def script(name: str) -> Path:
    """The path of a tool file by name: tools/<name> or tools/<group>/<name>."""
    for d in (TOOLS, *(TOOLS / g for g in GROUPS)):
        if (d / name).exists():
            return d / name
    raise FileNotFoundError(name)

# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=1.9,<2"]
# ///
"""Write providers/tools.json from the FastMCP server of tools/biblica_mcp.py (P8.3l).

    uv run tools/webapp/providers/gen_tools.py          # rewrite tools.json
    uv run tools/webapp/providers/gen_tools.py --check  # exit 1 when tools.json is stale

tools.json holds the seven read-only Biblica tools (name, description, JSON schema) and the
server instructions. The web server (no `mcp` package) serves them to the Claude CLI through the
stdlib proxy chat_mcp.py and to the API providers, so every provider sees the same tools as
Claude Desktop. test_providers.py runs --check.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# run as a script, this folder is sys.path[0] and its http.py shadows the stdlib `http` that
# mcp (httpx) imports; drop it (PYTHONSAFEPATH=1 does the same)
if __name__ == "__main__":
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != HERE]
sys.path.insert(0, str(HERE.parent.parent))
import biblica_mcp as B  # noqa: E402

OUT = HERE / "tools.json"


def build() -> dict:
    srv = B.build_server()
    tools = asyncio.run(srv.list_tools())
    return {"instructions": B.INSTRUCTIONS,
            "tools": [{"name": t.name, "description": t.description or "",
                       "input_schema": t.inputSchema} for t in tools]}


def main() -> int:
    data = json.dumps(build(), ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if "--check" in sys.argv:
        ok = OUT.exists() and OUT.read_text(encoding="utf-8") == data
        print("tools.json up to date" if ok else "tools.json is stale: run gen_tools.py")
        return 0 if ok else 1
    OUT.write_text(data, encoding="utf-8")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""The seven read-only Biblica tools as one table for every chat provider (P8.3l).

tools.json (written by gen_tools.py from tools/biblica_mcp.py's FastMCP server) gives each
tool's name, description and JSON schema. `to_call` maps an MCP tool call (name, arguments) to
the tool function of biblica_mcp.py with the same arguments the FastMCP wrapper would pass, so
the Claude CLI (through chat_mcp.py) and the API providers run exactly the same code.
test_providers.py checks this mapping against the FastMCP wrappers.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS_JSON = HERE / "tools.json"
NAMES = ("search", "read", "positions", "word_study", "passage_map", "bible_text", "cite")
WEB_NAMES = ("catholic_search", "web_read")      # P8.8: chat-only web tools (providers/web.py)
FILE_NAMES = ("make_file", "file_content")      # P8.9: files for the user (chat_files.py)


@lru_cache(maxsize=1)
def spec() -> dict:
    return json.loads(TOOLS_JSON.read_text(encoding="utf-8"))


def tools(web: bool = True) -> list[dict]:
    """[{name, description, input_schema}] in a fixed order (prompt caching needs a stable list):
    the seven Biblica tools, then the two web tools of P8.8 unless `web` is False, then
    make_file (P8.9)."""
    by = {t["name"]: t for t in spec()["tools"]}
    out = [by[n] for n in NAMES]
    if web:
        from providers import web as W
        out += W.SPEC
    import chat_files as CF
    out += [CF.SPEC, CF.READ_SPEC]
    return out


def instructions() -> str:
    return spec()["instructions"]


def _defaults(name: str, arguments: dict) -> dict:
    props = next(t for t in spec()["tools"] if t["name"] == name)["input_schema"].get("properties", {})
    out = {k: v.get("default") for k, v in props.items()}
    out.update({k: v for k, v in arguments.items() if k in props})
    return out


def validate(name: str, arguments) -> str | None:
    """None when `arguments` fit the tool's schema, else a short reason."""
    if name in WEB_NAMES:
        from providers import web as W
        return W.validate(name, arguments)
    if name in FILE_NAMES:
        import chat_files as CF
        return CF.validate(arguments) if name == CF.NAME else CF.validate_read(arguments)
    if name not in NAMES:
        return f"unknown tool {name!r}"
    if not isinstance(arguments, dict):
        return "arguments must be an object"
    schema = next(t for t in spec()["tools"] if t["name"] == name)["input_schema"]
    unknown = set(arguments) - set(schema.get("properties", {}))
    if unknown:
        return f"unknown arguments: {', '.join(sorted(unknown))}"
    try:
        import jsonschema
    except ImportError:                      # pragma: no cover  (a dependency of server.py)
        return None
    try:
        jsonschema.validate(arguments, schema)
    except jsonschema.ValidationError as e:
        return f"invalid arguments: {e.message[:200]}"
    return None


def to_call(name: str, arguments: dict) -> tuple[str, list, dict]:
    """(biblica_mcp function name, args, kwargs) for one MCP tool call; mirrors build_server()."""
    a = _defaults(name, arguments or {})
    if name == "search":
        return "tool_search", [a["query"], a["mode"], a["gospel"], a["lang"], a["author"],
                               a["year_from"], a["year_to"], a["k"], a["ref"]], {
            "queries": a["queries"], "exclude_ids": a["exclude_ids"], "compact": True,
            "lemma": a["lemma"]}
    if name == "read":
        return "tool_read", [a["book"], a["printed_page"], a["pdf_page"], a["context_pages"],
                             a["line"]], {"chunk_id": a["chunk_id"], "neighbours": a["neighbours"]}
    if name == "positions":
        return "tool_positions", [a["claim"], a["ref"], a["k_authors"], a["mode"], a["gospel"],
                                  a["lang"], a["year_from"], a["year_to"]], {
            "queries": a["queries"], "exclude_ids": a["exclude_ids"]}
    if name == "word_study":
        return "tool_word_study", [a["word"], a["k"], a["gospel"], a["lang"]], {}
    if name == "passage_map":
        return "tool_passage_map", [a["ref"], a["limit"]], {}
    if name == "bible_text":
        return "tool_bible_text", [a["ref"], a["versions"]], {}
    if name == "cite":
        return "tool_cite", [a["book"], a["page"], a["pdf_page"], a["style"], a["ref"]], {}
    raise ValueError(f"unknown tool {name!r}")

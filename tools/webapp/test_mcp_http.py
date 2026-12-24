# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "jsonschema>=4"]
# ///
"""Tests for tools/webapp/mcp_http.py: token, read-only tool list, calls."""
from __future__ import annotations

import http.client
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mcp_http as H  # noqa: E402

TOKEN = "t" * 40


@pytest.fixture
def server(tmp_path):
    f = tmp_path / "token"
    f.write_text(TOKEN + "\n")
    seen = []

    def run(name, args):
        seen.append((name, args))
        return {"hits": []}

    srv = H.start(run, {"BIBLICA_MCP_HTTP_PORT": "0", "BIBLICA_MCP_TOKEN_FILE": str(f)},
                  log=lambda _m: None)
    yield srv.server_address[1], seen
    srv.shutdown()
    srv.server_close()


def call(port, body=None, token=TOKEN, method="POST", path="/mcp", **headers):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    c.request(method, path, json.dumps(body) if body is not None else None, headers)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, json.loads(data) if data else None


def rpc(method, params=None, mid=1):
    return {"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}}


def test_token_origin_and_method(server):
    port, seen = server
    assert call(port, rpc("tools/list"), token=None)[0] == 401
    assert call(port, rpc("tools/list"), token="x" * 40)[0] == 401
    assert call(port, rpc("tools/list"), Origin="https://example.org")[0] == 403
    assert call(port, rpc("tools/list"), path="/api/chat")[0] == 404
    assert call(port, method="GET")[0] == 405
    assert not seen


def test_only_read_only_tools(server):
    port, seen = server
    assert call(port, rpc("initialize"))[1]["result"]["serverInfo"]["name"] == "biblica"
    assert call(port, {"jsonrpc": "2.0", "method": "notifications/initialized"})[0] == 202
    names = [t["name"] for t in call(port, rpc("tools/list"))[1]["result"]["tools"]]
    assert sorted(names) == sorted(H.T.NAMES)
    for bad in ("make_file", "web_read", "catholic_search"):
        res = call(port, rpc("tools/call", {"name": bad, "arguments": {}}))[1]["result"]
        assert res["isError"]
    assert not seen
    res = call(port, rpc("tools/call", {"name": "search", "arguments": {"query": "regno"}}))[1]
    assert not res["result"]["isError"] and seen == [("search", {"query": "regno"})]


def test_off_without_a_good_token(tmp_path):
    f = tmp_path / "token"
    f.write_text("short")
    said = []
    assert H.start(None, {}, log=said.append) is None and not said
    env = {"BIBLICA_MCP_HTTP_PORT": "0", "BIBLICA_MCP_TOKEN_FILE": str(f)}
    assert H.start(None, env, log=said.append) is None
    assert H.start(None, {"BIBLICA_MCP_HTTP_PORT": "0"}, log=said.append) is None
    assert len(said) == 2

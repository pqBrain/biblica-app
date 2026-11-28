#!/usr/bin/env python3
"""A fake `claude -p` for the web UI end-to-end tests (P8.3j).

The test server runs with BIBLICA_CHAT_CLAUDE pointing here, so the Ask panel streams a canned
answer instead of calling Claude. It prints the same stream-json events as the real CLI (see
tools/webapp/test_chat.py, FAKE). The question (stdin) picks the behaviour:

- contains "slow": waits between the parts of the answer (for the reconnect and reload tests),
- contains "long": a long answer with headings, a list, a quote, a wide code line and an
  unbroken URL, for the phone layout tests (P8.3m),
- anything else: answers at once.

The answer cites a real library page (Geddert, Mark, printed page 98 = pdf 99), so the citation
chip can open the PDF pane.
"""
import json
import sys
import time

BOOK, PDF = "bed0d911bd2d", 99
QUOTE = "private instruction on how to understand parables"


def out(e):
    print(json.dumps(e), flush=True)


def main():
    msg = sys.stdin.read()
    slow = "slow" in msg.lower()
    sid = "11111111-2222-3333-4444-555555555555"
    out({"type": "system", "subtype": "init", "session_id": sid, "model": "claude-fake-e2e",
         "tools": ["mcp__biblica__search"], "mcp_servers": [{"name": "biblica", "status": "connected"}]})
    out({"type": "assistant", "message": {"model": "claude-fake-e2e", "content": [
        {"type": "tool_use", "id": "t1", "name": "mcp__biblica__search",
         "input": {"queries": ["parables private instruction"], "ref": "Mk 4,13"}}]}})
    out({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "{}"}]}})
    parts = ["Il ", "segreto ", "del regno: ", f'[Geddert, Mark (2001), p. 98](biblica:{BOOK}@{PDF} "{QUOTE}")', " fine."]
    if "long" in msg.lower():
        para = ("Il segreto messianico in Marco 4,10-12 riguarda la comprensione delle parabole; "
                "Gesù spiega in privato ai discepoli ciò che resta velato a quelli di fuori. ")
        parts = parts[:3] + ["\n\n## Sintesi\n\n"] + [para * 3 + "\n\n" for _ in range(8)] + [
            "- primo punto con una citazione ", parts[3], "\n- secondo punto\n\n",
            "> μυστήριον τῆς βασιλείας τοῦ θεοῦ\n\n",
            "`" + "x" * 140 + "`\n\n",
            "https://example.org/" + "a" * 160 + "\n\n", parts[4]]
    for w in parts:
        if slow:
            time.sleep(1.2)
        out({"type": "stream_event", "event": {"type": "content_block_delta",
                                               "delta": {"type": "text_delta", "text": w}}})
    out({"type": "result", "subtype": "success", "is_error": False, "session_id": sid,
         "usage": {"input_tokens": 10, "output_tokens": 20}, "total_cost_usd": 0.0})


if __name__ == "__main__":
    main()

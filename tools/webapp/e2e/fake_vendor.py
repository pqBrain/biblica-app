"""A fake OpenAI Responses endpoint for the e2e tests (P8.3p): the test server's OpenAI provider
points here through BIBLICA_OPENAI_BASE_URL, so Settings > AI and a chat turn run end to end
with no external call and no real key. A key ending in "good" is accepted; any other gets 401."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ANSWER = ["Risposta di prova ", "dal fornitore finto."]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code: int, obj: dict) -> None:
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if not (self.headers.get("Authorization") or "").endswith("good"):
            return self._json(401, {"error": {"message": "Incorrect API key provided", "type": "invalid_request_error",
                                              "code": "invalid_api_key"}})
        usage = {"input_tokens": 50, "output_tokens": 10}
        done = {"status": "completed", "model": body.get("model"), "usage": usage,
                "output": [{"type": "message", "content": [{"type": "output_text", "text": "".join(ANSWER)}]}]}
        if not body.get("stream"):
            return self._json(200, done)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for p in ANSWER:
            self.wfile.write(f"data: {json.dumps({'type': 'response.output_text.delta', 'delta': p})}\n\n".encode())
        self.wfile.write(f"data: {json.dumps({'type': 'response.completed', 'response': done})}\n\n".encode())


def start() -> tuple[ThreadingHTTPServer, str]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/v1"

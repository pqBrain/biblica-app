"""Plain HTTPS for the OpenAI, Gemini and OpenAI-compatible providers (P8.3p): stdlib only.

No vendor SDK: the PC bundle stays small and the three providers share one transport that
tests replace with a fake (FakeTransport in test_providers_http.py). A key goes only into a
request header; it never appears in a URL, an exception message or a log line.

    Transport().sse(url, headers, body, timeout) -> SseStream (iterate: dicts; .close())
    Transport().json(method, url, headers, body, timeout) -> dict
    HttpError(status, code, message)    raised for a non-2xx answer (message is safe to show)
"""
from __future__ import annotations

import json
import socket
import ssl
import urllib.error
import urllib.request


class HttpError(Exception):
    """A non-2xx answer: HTTP status, the vendor's error code/status/type, a short message."""

    def __init__(self, status: int, code: str = "", message: str = ""):
        super().__init__(f"HTTP {status} {code}".strip())
        self.status, self.code, self.message = status, code, message[:300]


class NetError(Exception):
    """No answer at all: DNS, refused connection, TLS, timeout."""

    def __init__(self, timeout: bool = False):
        super().__init__("timeout" if timeout else "connection")
        self.timeout = timeout


def _error_of(status: int, raw: bytes) -> HttpError:
    code, msg = "", ""
    try:
        j = json.loads(raw or b"{}")
        e = j[0].get("error") if isinstance(j, list) and j else j.get("error", j)
        if isinstance(e, dict):
            code = str(e.get("code") or e.get("status") or e.get("type") or "")
            msg = str(e.get("message") or "")
            # OpenAI puts the billing reason in `type` when `code` is generic
            if e.get("type") and str(e.get("type")) not in code:
                code = f"{code} {e.get('type')}".strip()
            for d in e.get("details") or []:          # Google: ErrorInfo.reason (API_KEY_INVALID)
                if isinstance(d, dict) and d.get("reason"):
                    code = f"{code} {d['reason']}".strip()
        elif isinstance(e, str):
            msg = e
    except (ValueError, AttributeError, IndexError, TypeError):
        msg = raw[:200].decode("utf-8", "replace") if raw else ""
    return HttpError(status, code, msg)


class SseStream:
    """Server-sent events of one response: yields each `data:` payload parsed as JSON (with
    `_event` set from an `event:` line when there is one); stops at `[DONE]`."""

    def __init__(self, resp):
        self.resp = resp
        self.closed = False

    def close(self) -> None:
        self.closed = True
        try:
            self.resp.close()
        except Exception:  # noqa: BLE001  closing from another thread (Stop) may race the read
            pass

    def __iter__(self):
        event, data = None, []
        try:
            for raw in self.resp:
                if self.closed:
                    return
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if not line:
                    if data:
                        payload = "\n".join(data)
                        data = []
                        if payload.strip() == "[DONE]":
                            return
                        try:
                            obj = json.loads(payload)
                        except ValueError:
                            obj = None
                        if isinstance(obj, dict):
                            if event:
                                obj.setdefault("_event", event)
                            yield obj
                    event = None
                    continue
                if line.startswith(":"):
                    continue
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    data.append(line[5:].lstrip(" "))
            if data and "\n".join(data).strip() not in ("", "[DONE]"):
                try:
                    obj = json.loads("\n".join(data))
                    if isinstance(obj, dict):
                        yield obj
                except ValueError:
                    pass
        except (OSError, ValueError, socket.timeout) as e:
            if self.closed:
                return
            raise NetError(timeout=isinstance(e, socket.timeout)) from None


class Transport:
    """urllib with a timeout; one instance is safe to share between threads."""

    def __init__(self):
        self.ctx = ssl.create_default_context()

    def _open(self, method: str, url: str, headers: dict, body, timeout: float):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        h = {"Content-Type": "application/json", "User-Agent": "biblica-webapp", **headers}
        req = urllib.request.Request(url, data=data, method=method, headers=h)
        try:
            return urllib.request.urlopen(req, timeout=timeout,
                                          context=self.ctx if url.startswith("https:") else None)
        except urllib.error.HTTPError as e:
            raw = b""
            try:
                raw = e.read()
            except OSError:
                pass
            raise _error_of(e.code, raw) from None
        except (urllib.error.URLError, OSError, socket.timeout) as e:
            reason = getattr(e, "reason", e)
            raise NetError(timeout=isinstance(reason, socket.timeout) or isinstance(e, socket.timeout)) from None

    def sse(self, url: str, headers: dict, body: dict, timeout: float = 120) -> SseStream:
        return SseStream(self._open("POST", url, {"Accept": "text/event-stream", **headers}, body, timeout))

    def json(self, method: str, url: str, headers: dict, body=None, timeout: float = 30) -> dict:
        with self._open(method, url, headers, body, timeout) as r:
            raw = r.read()
        try:
            out = json.loads(raw or b"{}")
        except ValueError:
            raise HttpError(502, "bad_json", "the answer was not JSON") from None
        return out if isinstance(out, dict) else {"data": out}


def classify(e: Exception, vendor: str) -> tuple[str, str]:
    """(error code of base.FALLBACK_ERRORS or no_credit, short English message) for a
    transport error. The UI maps the code to Vietnamese."""
    if isinstance(e, NetError):
        return "connection", (f"{vendor} did not answer in time" if e.timeout else f"{vendor} is not reachable")
    if not isinstance(e, HttpError):
        return "server", f"the {vendor} call failed ({type(e).__name__})"
    s, code, low = e.status, e.code.lower(), (e.code + " " + e.message).lower()
    if s in (401, 403) or "api_key_invalid" in low or "invalid api key" in low or "incorrect api key" in low \
            or ("api key" in low and "not valid" in low) or code.startswith("authentication"):
        return "auth", f"{vendor} refused the API key"
    if s == 402 or any(k in low for k in ("insufficient_quota", "credit_balance", "billing",
                                          "spend_limit", "usage_limit", "quota_exceeded")):
        return "no_credit", f"the {vendor} account has no credit or reached its quota"
    if s == 429:
        return "rate_limited", f"the {vendor} rate limit was reached"
    if s == 404:
        return "bad_request", f"{vendor} does not know this model"
    if s in (503, 529) or "overload" in low:
        return "overloaded", f"{vendor} is overloaded"
    if s >= 500:
        return "server", f"{vendor} failed ({s})"
    return "bad_request", f"{vendor} refused the request ({s}{' ' + e.code if e.code else ''})"

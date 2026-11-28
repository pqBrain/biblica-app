"""A fake SharePoint "Anyone with the link" folder, for tests and local checks of P8.3b.

It imitates what decision 0046 verified on the owner's tenant: the share link answers 302 to
`.../_layouts/15/onedrive.aspx?id=<server relative folder>` and sets an anonymous `FedAuth`
cookie; the REST calls `GetFolderByServerRelativePath(decodedurl='...')/Files|Folders` and
`_layouts/15/download.aspx?SourceUrl=` need that cookie (403 without it), and download.aspx
honours Range. `expire()` invalidates the cookie, to test the re-open on 401/403.

    uv run tools/webapp/fake_sharepoint.py <folder> [--port 8790]

prints the share link to paste in Settings (with BIBLICA_PDF_ALLOW_HOSTS=127.0.0.1).
"""
from __future__ import annotations

import argparse
import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

SITE = "/personal/test_user"
ROOT = SITE + "/Documents/Shared"
LINK_PATH = "/:f:/g/personal/test_user/EAbcdefSHARE"
FILE_LINK_PATH = "/:b:/g/personal/test_user/IQfileSHARE"     # a link to one file, not a folder


class FakeSharePoint:
    def __init__(self, folder: Path, port: int = 0, latency: float = 0.0, rate: float = 0.0):
        self.folder = Path(folder).absolute()
        self.latency = latency
        self.rate = rate                    # bytes per second of downloads (0: unlimited)
        self.cookie = secrets.token_hex(8)
        self.log: list[tuple[str, str, int]] = []      # (path kind, Range header, status)
        self.lock = threading.Lock()
        self.srv = ThreadingHTTPServer(("127.0.0.1", port), self._handler())
        self.srv.daemon_threads = True
        self.port = self.srv.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.link = self.base + LINK_PATH + "?e=abc123"
        self.file_link = self.base + FILE_LINK_PATH + "?e=fff111"
        self.shared_file = ""            # server relative URL the file link points at

    def start(self) -> "FakeSharePoint":
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()

    def expire(self) -> None:
        """The anonymous session ends: the old cookie now gets 403."""
        self.cookie = secrets.token_hex(8)

    def count(self, kind: str) -> int:
        return sum(1 for k, _, _ in self.log if k == kind)

    def local(self, server_rel: str) -> Path | None:
        """The local path of a server relative URL below ROOT (symlinked book folders work)."""
        if not (server_rel == ROOT or server_rel.startswith(ROOT + "/")):
            return None
        rest = [x for x in server_rel[len(ROOT):].split("/") if x]
        if any(x in (".", "..") for x in rest):
            return None
        return self.folder.joinpath(*rest)

    def _handler(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def note(self, kind, code):
                with fake.lock:
                    fake.log.append((kind, self.headers.get("Range") or "", code))

            def send(self, code, body=b"", ctype="text/plain", hdr=None):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for k, v in (hdr or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command == "HEAD":
                    return
                if not fake.rate or len(body) < 1 << 16:
                    self.wfile.write(body)
                    return
                step = 1 << 16
                for i in range(0, len(body), step):      # throttled, to see download progress
                    self.wfile.write(body[i:i + step])
                    time.sleep(step / fake.rate)

            def authed(self):
                c = self.headers.get("Cookie") or ""
                return f"FedAuth={fake.cookie}" in c

            def do_GET(self):
                if fake.latency:
                    time.sleep(fake.latency)
                u = urlparse(self.path)
                path = unquote(u.path)
                if u.path == LINK_PATH:
                    self.note("link", 302)
                    return self.send(302, hdr={
                        "Location": f"{SITE}/_layouts/15/onedrive.aspx?id={ROOT}&ga=1",
                        "Set-Cookie": f"FedAuth={fake.cookie}; path=/; HttpOnly"})
                if u.path == FILE_LINK_PATH:
                    self.note("link", 302)
                    parent = fake.shared_file.rsplit("/", 1)[0]
                    return self.send(302, hdr={
                        "Location": f"{SITE}/_layouts/15/onedrive.aspx?id={fake.shared_file}&parent={parent}&ga=1",
                        "Set-Cookie": f"FedAuth={fake.cookie}; path=/; HttpOnly"})
                fm = re.match(re.escape(SITE) + r"/_api/web/GetFileByServerRelativePath\(decodedurl='(.*)'\)$", path)
                if fm:
                    if not self.authed():
                        self.note("api", 403)
                        return self.send(403, b"{}", "application/json")
                    p = fake.local(fm.group(1).replace("''", "'"))
                    if p is None or not p.is_file():
                        self.note("api", 404)
                        return self.send(404, b"{}", "application/json")
                    self.note("api", 200)
                    return self.send(200, json.dumps({"Name": p.name, "Length": str(p.stat().st_size)}).encode(),
                                     "application/json")
                if u.path == SITE + "/_layouts/15/onedrive.aspx":
                    self.note("page", 200)
                    return self.send(200, b"<html>folder</html>", "text/html")
                m = re.match(re.escape(SITE) + r"/_api/web/GetFolderByServerRelativePath\(decodedurl='(.*)'\)(?:/(Files|Folders))?$", path)
                if m:
                    if not self.authed():
                        self.note("api", 403)
                        return self.send(403, b'{"error":"access denied"}', "application/json")
                    p = fake.local(m.group(1).replace("''", "'"))
                    if p is None or not p.is_dir():
                        self.note("api", 404)
                        return self.send(404, b"{}", "application/json")
                    rel = m.group(1).replace("''", "'")
                    files = [{"Name": c.name, "Length": str(c.stat().st_size),
                              "ServerRelativeUrl": f"{rel}/{c.name}", "ETag": f'"{{{c.stat().st_ino}}},1"',
                              "TimeLastModified": "2026-11-26T10:00:00Z"}
                             for c in sorted(p.iterdir()) if c.is_file() and not c.name.startswith(".")]
                    dirs = [{"Name": c.name, "ServerRelativeUrl": f"{rel}/{c.name}"}
                            for c in sorted(p.iterdir()) if c.is_dir() and not c.name.startswith(".")]
                    self.note("api", 200)
                    if m.group(2) is None:            # ?$expand=Folders,Files: one request per folder
                        body = {"Files": files, "Folders": dirs}
                    else:
                        body = {"value": files if m.group(2) == "Files" else dirs}
                    return self.send(200, json.dumps(body).encode(), "application/json")
                if u.path == SITE + "/_layouts/15/download.aspx":
                    if not self.authed():
                        self.note("download", 403)
                        return self.send(403, b"denied")
                    src = (parse_qs(u.query).get("SourceUrl") or [""])[0]
                    p = fake.local(src)
                    if p is None or not p.is_file():
                        self.note("download", 404)
                        return self.send(404, b"no file")
                    size = p.stat().st_size
                    rng = self.headers.get("Range")
                    mm = re.match(r"bytes=(\d+)-(\d*)$", rng or "")
                    with open(p, "rb") as f:
                        if mm:
                            a = int(mm.group(1))
                            b = min(size - 1, int(mm.group(2))) if mm.group(2) else size - 1
                            f.seek(a)
                            body = f.read(b - a + 1)
                            self.note("download", 206)
                            return self.send(206, body, "application/pdf", {
                                "Content-Range": f"bytes {a}-{b}/{size}", "Accept-Ranges": "bytes"})
                        body = f.read()
                    self.note("download", 200)
                    return self.send(200, body, "application/pdf", {"Accept-Ranges": "bytes"})
                self.note("other", 404)
                return self.send(404, b"not found")

        return H


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--latency", type=float, default=0.0, help="seconds added to every request")
    ap.add_argument("--rate", type=float, default=0.0, help="download speed limit, MB/s")
    a = ap.parse_args()
    fake = FakeSharePoint(Path(a.folder), a.port, a.latency, a.rate * 1e6)
    print(f"fake SharePoint folder link: {fake.link}", flush=True)
    try:
        fake.srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

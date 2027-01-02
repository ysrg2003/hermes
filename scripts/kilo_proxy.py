#!/usr/bin/env python3
"""Local relay that makes the Kilo route truly anonymous.

Kilo accepts requests with no ``Authorization`` header (HTTP 200) but rejects any
request that carries one, including an empty value, with HTTP 401 invalid_token.
Hermes' OpenAI client requires a non-empty api_key and would otherwise send
``Bearer no-key-required``. This loopback relay strips the header before
forwarding, so the Kilo custom provider can stay keyless.

Set KILO_UPSTREAM to override the destination (used by tests); the default is
the public Kilo OpenAI-compatible base.
"""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

UPSTREAM = os.environ.get("KILO_UPSTREAM", "https://ai-gateway.kilo.ai").rstrip("/")
HOST = os.environ.get("KILO_PROXY_HOST", "127.0.0.1")
PORT = int(os.environ.get("KILO_PROXY_PORT", "8787"))
FORWARD_HEADERS = {"content-type", "accept", "content-encoding"}


def forward_request(method: str, path: str, headers, body: bytes | None, upstream: str | None = None):
    """Forward one request to Kilo without Authorization; return (status, headers, body)."""
    base = (upstream or UPSTREAM).rstrip("/")
    passthrough = {k: v for k, v in headers.items() if k.lower() in FORWARD_HEADERS and v is not None}
    request = Request(f"{base}{path}", data=body, method=method, headers=passthrough)
    try:
        with urlopen(request, timeout=120) as response:
            return response.status, dict(response.headers), response.read()
    except HTTPError as exc:
        return exc.code, dict(exc.headers or {}), exc.read()
    except (URLError, OSError) as exc:
        payload = json.dumps({"error": "kilo_upstream_unreachable", "detail": str(exc)[:200]}).encode()
        return 502, {"content-type": "application/json"}, payload


class Handler(BaseHTTPRequestHandler):
    def _handle(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length) if length else None
        status, headers, data = forward_request(self.command, self.path, self.headers, body)
        self.send_response(status)
        for key, value in headers.items():
            if key.lower() in ("transfer-encoding", "connection", "content-length", "authorization"):
                continue
            self.send_header(key, value)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path.rstrip("/") == "/healthz":
            body = b"ok"
            self.send_response(200)
            self.send_header("content-type", "text/plain")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self._handle()

    def do_POST(self) -> None:
        self._handle()

    def log_message(self, *args) -> None:
        pass


def main() -> int:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"kilo relay on http://{HOST}:{PORT} -> {UPSTREAM}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
#!/usr/bin/env python3
"""Optional Supabase snapshot/restore for the Hermes runner state.

The Linux GitHub runner is the bot's "local" machine, but it is ephemeral between
jobs. This script packs the Hermes home (config/state/sessions/skills/memory/auth)
into one JSON payload and stores it in a Supabase table. When Supabase is not
configured, it exits 0 and the workflow falls back to the private state repo.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
TABLE = "hermes_state"
HOME = Path(os.environ.get("HERMES_HOME", ".hermes"))
ITEMS = [
    "config.yaml",
    "state.db",
    "sessions",
    "skills",
    "memory",
    "memories",
    "auth.json",
    "telegram-state.json",
    ".env",
]


def configured() -> bool:
    return bool(URL and KEY)


def api(path: str, method: str = "GET", body: object | None = None) -> object:
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        f"{URL}/rest/v1/{path}",
        data=data,
        method=method,
        headers={
            "apikey": KEY,
            "Authorization": f"Bearer {KEY}",
            "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            raw = response.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:2000]
        raise RuntimeError(f"supabase {method} {path} failed: {exc.code} {detail}") from exc


def snapshot() -> dict:
    files: dict[str, str] = {}
    for item in ITEMS:
        path = HOME / item
        if path.is_dir():
            for file in path.rglob("*"):
                if file.is_file():
                    rel = str(file.relative_to(HOME))
                    files[rel] = base64.b64encode(file.read_bytes()).decode("ascii")
        elif path.exists():
            rel = str(path.relative_to(HOME))
            files[rel] = base64.b64encode(path.read_bytes()).decode("ascii")
    return {
        "version": 1,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "files": files,
    }


def restore(payload: dict) -> None:
    for rel, encoded in (payload.get("files") or {}).items():
        target = HOME / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(base64.b64decode(encoded))


def fallback(reason: str) -> int:
    print(f"supabase unavailable ({reason}); using state repo fallback")
    return 0


def main() -> int:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if not configured():
        return fallback("not configured")
    if command == "save":
        try:
            api(f"{TABLE}?on_conflict=key", "POST", [{"key": "home", "payload": snapshot()}])
            print("supabase state saved")
            return 0
        except RuntimeError as exc:
            if "Could not find the table" in str(exc) or "404" in str(exc):
                return fallback("table/schema missing")
            raise
    if command == "restore":
        try:
            rows = api(f"{TABLE}?key=eq.home&select=payload")
            if rows:
                restore(rows[0].get("payload") or {})
                print("supabase state restored")
            else:
                print("supabase state empty; using state repo fallback")
            return 0
        except RuntimeError as exc:
            if "Could not find the table" in str(exc) or "404" in str(exc):
                return fallback("table/schema missing")
            raise
    print("usage: supabase_sync.py save|restore", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

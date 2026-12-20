#!/usr/bin/env python3
"""Apply supabase/schema.sql through the Supabase Management API.

The runner only has the project URL and API keys in GitHub Secrets.  The
Management API accepts a personal access token (or another credential Supabase
accepts for project administration), so this tries the available secrets in
order and stops at the first successful DDL.  If none can execute DDL it exits 0
so the workflow keeps the private state repo as its fallback.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

SCHEMA = Path(__file__).resolve().parents[1] / "supabase" / "schema.sql"
KEY_ENVS = ("SERVICE_ROLE", "SUPABASE_SERVICE_ROLE_KEY")


def candidate_keys() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for name in KEY_ENVS:
        value = os.environ.get(name, "").strip()
        if value:
            out.append((name, value))
    return out


def project_ref(url: str) -> str | None:
    # https://<ref>.supabase.co
    if url.startswith("https://"):
        rest = url[len("https://"):]
        ref = rest.split(".", 1)[0]
        return ref or None
    return None


def apply(ref: str, key: str, sql: str) -> tuple[int, str]:
    payload = json.dumps({"query": sql, "name": "hermes_state"}).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.supabase.com/v1/projects/{ref}/database/migrations",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, response.read().decode("utf-8", "replace")[:2000]
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")[:2000]
    except urllib.error.URLError as exc:
        return 0, str(exc)[:2000]


def main() -> int:
    if not SCHEMA.is_file():
        print("supabase/schema.sql not found", file=sys.stderr)
        return 1
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    if not url:
        print("SUPABASE_URL is not set; nothing to apply")
        return 0
    ref = project_ref(url)
    if not ref:
        print("Could not derive project ref from SUPABASE_URL", file=sys.stderr)
        return 1
    sql = SCHEMA.read_text(encoding="utf-8")
    keys = candidate_keys()
    if not keys:
        print("No Supabase administration credential is set; schema not applied")
        return 0
    for name, key in keys:
        print(f"Trying {name} for DDL")
        code, body = apply(ref, key, sql)
        print(f"HTTP {code}")
        if 200 <= code < 300:
            print("APPLIED_WITH " + name)
            return 0
        print(body[:1200])
    print("No available Supabase credential can execute DDL; schema remains optional.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

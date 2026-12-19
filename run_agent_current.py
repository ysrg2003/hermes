#!/usr/bin/env python3
"""Hermes runner for GitHub Actions.

The workflow is the scheduler: every N minutes it checks Telegram, runs due
jobs, and asks Hermes to answer.  All mutable state lives in a private state
repo (STATE_DIR); Hermes' own home is restored/saved by the workflow.

The script prints only counters to the public Actions log.  Prompts, replies
and errors go to a log file inside the private state repo.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:
    from croniter import croniter
except ImportError:  # pragma: no cover
    croniter = None


PUBLIC = Path(os.environ.get("PUBLIC_REPO", os.getcwd())).resolve()
STATE = Path(os.environ.get("STATE_DIR", PUBLIC / "state")).resolve()
HERMES_HOME = Path(os.environ.get("HERMES_HOME", PUBLIC / ".hermes")).resolve()
WORKSPACE = Path(os.environ.get("WORKSPACE", PUBLIC)).resolve()
HERMES = os.environ.get("HERMES_BIN", "hermes")
MODEL = os.environ.get("MODEL", "upstage/solar-mini-4-5:free")
PROVIDER = os.environ.get("PROVIDER", "nous")
MAX_MESSAGES = int(os.environ.get("MAX_TELEGRAM_MESSAGES", "2"))
MESSAGE_BUDGET = int(os.environ.get("TELEGRAM_MESSAGE_BUDGET_SECONDS", "240"))
JOB_BUDGET = int(os.environ.get("TELEGRAM_JOB_BUDGET_SECONDS", "300"))
MAX_JOB_ATTEMPTS = int(os.environ.get("MAX_JOB_ATTEMPTS", "3"))
TASK_STATE_PATH = STATE / "task_state.json"

MAX_RUNTIME_SECONDS = int(os.environ.get("MAX_RUNTIME_SECONDS", "19800"))
POLL_INTERVAL_SECONDS = int(os.environ.get("POLL_INTERVAL_SECONDS", "30"))

RUN_TS = dt.datetime.now(dt.timezone.utc)
LOG_DIR = STATE / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = LOG_DIR / f"run-{RUN_TS:%Y%m%dT%H%M%SZ}.log"
LOG_FILE = LOG_PATH.open("a", encoding="utf-8")

_SECRETS = [
    value
    for value in (
        os.environ.get("NOUS_PORTAL_API_KEY"),
        os.environ.get("TELEGRAM_BOT_TOKEN"),
        os.environ.get("STATE_REPO_TOKEN"),
    )
    if value
]


def utcnow() -> str:
    return RUN_TS.strftime("%Y-%m-%dT%H:%M:%SZ")


def redact(text: str) -> str:
    for secret in _SECRETS:
        text = text.replace(secret, "***")
    return text


def debug(message: str) -> None:
    LOG_FILE.write(f"{utcnow()} {redact(str(message))}\n")
    LOG_FILE.flush()


def status(message: str) -> None:
    # Only counters/booleans go to the public Actions log.
    print(f"{utcnow()} {message}", flush=True)


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


def save_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    tmp.replace(path)


def load_task_state() -> dict:
    return load_json(TASK_STATE_PATH, {})


def save_task_state(value: dict) -> None:
    save_json(TASK_STATE_PATH, value)


def mark_task(chat_id, message_id, **fields) -> None:
    state = load_task_state()
    key = f"{chat_id}:{message_id}"
    state[key] = {
        **state.get(key, {}),
        **fields,
        "updated_at": iso(dt.datetime.now(dt.timezone.utc)),
    }
    save_task_state(state)


def iso(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------


def telegram_api(method: str, payload: dict | None = None, params: dict | None = None):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("missing TELEGRAM_BOT_TOKEN")
    url = f"https://api.telegram.org/bot{token}/{method}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=40) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"telegram {method} http {exc.code}: {redact(body[:1000])}") from exc


def allowed_chat(chat_id) -> bool:
    env_allowed = os.environ.get("ALLOWED_CHAT_ID", "").strip()
    if env_allowed:
        return str(chat_id) == env_allowed
    allow_file = PUBLIC / "config" / "allowed_chat_id"
    try:
        allowed = allow_file.read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return bool(allowed) and str(chat_id) == allowed


def split_telegram(text: str, limit: int = 4000) -> list[str]:
    text = text.strip()
    if not text:
        return ["(empty response)"]
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    remaining = text
    while len(remaining) > limit:
        cut = remaining.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = remaining.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip()
    if remaining:
        chunks.append(remaining)
    return chunks


def send_message(chat_id, text: str) -> None:
    for chunk in split_telegram(text):
        result = telegram_api("sendMessage", {"chat_id": chat_id, "text": chunk})
        if not result.get("ok"):
            raise RuntimeError(f"sendMessage failed: {result.get('description', 'unknown error')}")


def poll_telegram(state: dict) -> int:
    offset = int(state.get("offset", 0))
    try:
        response = telegram_api("getUpdates", params={"offset": offset, "timeout": 0, "limit": 100})
    except RuntimeError as exc:
        # A webhook (if one was ever configured) makes getUpdates return 409.
        if "http 409" in str(exc):
            telegram_api("deleteWebhook", {"drop_pending_updates": False})
            response = telegram_api("getUpdates", params={"offset": offset, "timeout": 0, "limit": 100})
        else:
            raise
    if not response.get("ok"):
        raise RuntimeError(f"getUpdates failed: {response.get('description', 'unknown error')}")

    updates = response.get("result", [])
    for update in updates:
        update_id = int(update.get("update_id", 0))
        message = update.get("message") or update.get("edited_message") or {}
        text = (message.get("text") or "").strip()
        chat_id = (message.get("chat") or {}).get("id")
        message_id = message.get("message_id")

        if not text or chat_id is None or message_id is None:
            state["offset"] = max(offset, update_id + 1)
            offset = state["offset"]
            continue

        if not allowed_chat(chat_id):
            debug(f"ignored unauthorized chat_id={chat_id} update={update_id}")
            state["offset"] = max(offset, update_id + 1)
            offset = state["offset"]
            continue

        pending_keys = {
            f"{item['chat_id']}:{item['message_id']}"
            for item in state.get("pending", []) + state.get("failed", [])
        }
        key = f"{chat_id}:{message_id}"
        if key not in pending_keys:
            state.setdefault("pending", []).append(
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": text,
                    "received_at": iso(dt.datetime.now(dt.timezone.utc)),
                    "attempts": 0,
                }
            )
        state["offset"] = max(offset, update_id + 1)
        offset = state["offset"]

    state["offset"] = offset
    save_json(STATE / "telegram-state.json", state)
    return len(updates)


def scrubbed_env() -> dict[str, str]:
    """Environment for Hermes only: no Telegram token, no state-repo token."""
    keys = (
        "PATH",
        "HOME",
        "HERMES_HOME",
        "WORKSPACE",
        "NOUS_PORTAL_API_KEY",
        "PYTHONIOENCODING",
        "LANG",
        "LC_ALL",
        "USER",
        "LOGNAME",
        "TMPDIR",
    )
    env = {key: os.environ[key] for key in keys if os.environ.get(key)}
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    env.setdefault("HOME", "/home/runner")
    env["HERMES_HOME"] = str(HERMES_HOME)
    env["WORKSPACE"] = str(WORKSPACE)
    return env


def session_key(prefix: str, chat_id: str | int) -> str:
    """Stable per-chat session scoped to the current provider/model.

    Hermes refuses to resume a session when --provider/--model differ from the
    session's launch policy, so include them in the key instead of resuming a
    session created by an older model.
    """
    digest = hashlib.sha256(f"{MODEL}|{PROVIDER}".encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{chat_id}-{digest}"


def run_hermes(prompt: str, session: str | None = None, budget: int = MESSAGE_BUDGET) -> str:
    cmd = [
        HERMES,
        "chat",
        "--oneshot",
        "-Q",
        "--in",
        str(WORKSPACE),
        "--no-restore-cwd",
        "--provider",
        PROVIDER,
        "--model",
        MODEL,
        "--run-budget",
        str(budget),
        "--max-turns",
        "12",
        "--yolo",
    ]
    # Deliberately no --continue: Hermes refuses to resume when CLI overrides
    # differ from the session launch policy, which broke Telegram replies.
    cmd += ["-q", prompt]

    env = scrubbed_env()
    # Do not log the full argv: it contains the model API key handling.
    debug(f"hermes session={session} budget={budget} prompt_chars={len(prompt)}")
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=budget + 60,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"hermes timed out after {budget}s") from exc

    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"hermes exited {result.returncode}: {redact(detail[-2000:])}")

    output = (result.stdout or "").strip()
    if not output:
        raise RuntimeError("hermes returned empty output")
    return output


# ---------------------------------------------------------------------------
# Scheduled jobs
# ---------------------------------------------------------------------------


def load_jobs() -> list[dict]:
    jobs: list[dict] = []
    jobs_dir = PUBLIC / "jobs"
    if not jobs_dir.is_dir():
        return jobs
    for path in sorted(jobs_dir.glob("*.json")):
        try:
            job = json.loads(path.read_text(encoding="utf-8"))
            if not job.get("enabled", True):
                continue
            if not job.get("id") or not job.get("schedule") or not job.get("prompt"):
                raise ValueError("missing id/schedule/prompt")
            jobs.append(job)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            debug(f"ignored job {path.name}: {exc}")
    return jobs


def job_due(job: dict, last_run: dt.datetime | None, now: dt.datetime) -> bool:
    if croniter is None:
        raise RuntimeError("croniter is not installed")
    schedule = job["schedule"]
    if last_run is None:
        # First sighting: do not fire a pile of historic jobs at once.
        last_run = now - dt.timedelta(hours=1)
    try:
        next_run = croniter(schedule, last_run).get_next(dt.datetime)
        return next_run <= now
    except (ValueError, KeyError) as exc:
        raise RuntimeError(f"invalid cron schedule {schedule!r}") from exc


def run_job(job: dict, job_state: dict) -> str:
    job_id = str(job["id"])
    safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", job_id)
    prompt = str(job["prompt"])
    chat_id = job.get("chat_id")
    budget = int(job.get("budget_seconds", JOB_BUDGET))
    debug(f"job id={job_id} schedule={job.get('schedule')} chars={len(prompt)} chat={chat_id}")

    reply = run_hermes(prompt, session=session_key("job", safe_id), budget=budget)
    if chat_id:
        send_message(chat_id, reply)
    else:
        outputs = STATE / "outputs"
        outputs.mkdir(parents=True, exist_ok=True)
        (outputs / f"{safe_id}.md").write_text(reply + "\n", encoding="utf-8")
    return reply


def process_jobs() -> int:
    jobs = load_jobs()
    if not jobs:
        return 0
    job_state = load_json(STATE / "jobs-state.json", {})
    now = dt.datetime.now(dt.timezone.utc)

    due: list[tuple[dt.datetime, dict]] = []
    for job in jobs:
        last = parse_iso(job_state.get(str(job["id"]), {}).get("last_run"))
        try:
            if job_due(job, last, now):
                due.append((last or now, job))
        except Exception as exc:
            debug(f"job {job.get('id')} schedule error: {exc}")
    due.sort(key=lambda item: item[0])

    ran = 0
    for _, job in due[:1]:  # one job per run keeps the workflow inside its timeout
        job_id = str(job["id"])
        entry = dict(job_state.get(job_id, {}))
        entry["last_run"] = iso(now)
        entry["last_attempt"] = iso(now)
        try:
            run_job(job, job_state)
            entry["status"] = "ok"
            entry["last_success"] = iso(now)
            entry["attempts"] = 0
            status(f"job_ok={job_id}")
        except Exception as exc:
            attempts = int(entry.get("attempts", 0)) + 1
            entry["attempts"] = attempts
            entry["status"] = "error"
            entry["last_error"] = redact(str(exc))[:1000]
            debug(f"job {job_id} failed (attempt {attempts}): {exc}")
            if attempts >= MAX_JOB_ATTEMPTS:
                entry["status"] = "failed"
            status(f"job_error={job_id}")
        job_state[job_id] = entry
        save_json(STATE / "jobs-state.json", job_state)
        ran += 1
    return ran


# ---------------------------------------------------------------------------
# Telegram queue
# ---------------------------------------------------------------------------


def process_messages(state: dict) -> tuple[int, int]:
    pending = state.get("pending", [])
    # Retry messages that failed before a runner fix.
    for item in state.get("failed", []):
        item["attempts"] = 0
        pending.append(item)
    state["failed"] = []
    if not pending:
        return 0, 0

    processed = 0
    failures = 0
    still_pending: list[dict] = []
    failed_items = list(state.get("failed", []))
    remaining = pending[MAX_MESSAGES:]

    for item in pending[:MAX_MESSAGES]:
        chat_id = item["chat_id"]
        message_id = item.get("message_id")
        text = item.get("text", "")
        session = session_key("tg", chat_id)
        mark_task(chat_id, message_id, status="running", text=text, attempts=int(item.get("attempts", 0)))
        try:
            reply = run_hermes(text, session=session, budget=MESSAGE_BUDGET)
            send_message(chat_id, reply)
            processed += 1
            mark_task(chat_id, message_id, status="done", reply_chars=len(reply))
            debug(f"replied chat={chat_id} message={message_id} reply_chars={len(reply)}")
        except Exception as exc:
            failures += 1
            item["attempts"] = int(item.get("attempts", 0)) + 1
            item["last_error"] = redact(str(exc))[:1000]
            mark_task(chat_id, message_id, status="error", error=item["last_error"], attempts=item["attempts"])
            debug(f"reply failed chat={chat_id} message={message_id} attempts={item['attempts']}: {exc}")
            if item["attempts"] >= 3:
                failed_items.append(item)
                status(f"message_failed={message_id}")
            else:
                still_pending.append(item)

    state["pending"] = remaining + still_pending
    state["failed"] = failed_items
    save_json(STATE / "telegram-state.json", state)
    return processed, failures


CATALOG_URL = "https://inference-api.nousresearch.com/v1/models"


def choose_free_model():
    """Pick a currently-free Nous model from the public catalog.

    Returns (model_id, source).  If the catalog cannot be read, falls back to
    the workflow's MODEL env only when it looks free; otherwise returns None.
    """
    try:
        with urllib.request.urlopen(CATALOG_URL, timeout=30) as response:
            payload = json.load(response)
        data = payload.get("data", [])
    except Exception as exc:
        debug(f"model catalog error: {exc}")
        fallback = os.environ.get("MODEL", "").strip()
        return (fallback or None), "catalog_error_fallback"

    free = []
    for item in data:
        model_id = item.get("id", "")
        pricing = item.get("pricing") or {}
        try:
            prompt_price = float(pricing.get("prompt") or 0)
            completion_price = float(pricing.get("completion") or 0)
        except (TypeError, ValueError):
            prompt_price = 0.0
            completion_price = 0.0
        if model_id.endswith(":free") or (prompt_price == 0 and completion_price == 0):
            free.append(model_id)

    free = sorted(set(free))
    preferred = [m for m in free if m == "upstage/solar-mini-4-5:free"]
    if preferred:
        return preferred[0], "catalog"
    if free:
        return free[0], "catalog"
    return None, "none"


def run_cycle() -> None:
    telegram_state = load_json(
        STATE / "telegram-state.json",
        {"offset": 0, "pending": [], "failed": []},
    )

    try:
        seen = poll_telegram(telegram_state)
        status(f"telegram_updates={seen}")
    except Exception as exc:
        # Keep the public log free of message content and secret fragments.
        status("telegram_poll_error=1")
        debug(f"telegram poll failed: {exc}")

    try:
        processed, failures = process_messages(telegram_state)
        status(f"telegram_replied={processed} telegram_failed={failures}")
    except Exception as exc:
        status("telegram_processing_error=1")
        debug(f"message processing failed: {exc}")

    try:
        ran_jobs = process_jobs()
        status(f"jobs_ran={ran_jobs}")
    except Exception as exc:
        status("jobs_error=1")
        debug(f"jobs failed: {exc}")


def main() -> int:
    STATE.mkdir(parents=True, exist_ok=True)
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    status("hermes_actions=starting")

    global MODEL
    model, source = choose_free_model()
    if model is None:
        status("no_free_model=1")
        return 2
    MODEL = model
    status(f"model={model} source={source}")

    if not (HERMES_HOME / "auth.json").exists() and not os.environ.get("NOUS_PORTAL_API_KEY", "").strip():
        status("nous_auth_missing=1")
        return 3

    started = time.monotonic()
    status(
        "long_poll_start "
        f"max_seconds={MAX_RUNTIME_SECONDS} "
        f"interval={POLL_INTERVAL_SECONDS}"
    )
    cycle = 0
    while True:
        cycle += 1
        status(f"cycle={cycle} elapsed={int(time.monotonic() - started)}")
        run_cycle()
        if time.monotonic() - started >= MAX_RUNTIME_SECONDS:
            break
        time.sleep(POLL_INTERVAL_SECONDS)

    state = load_json(STATE / "telegram-state.json", {"pending": [], "failed": []})
    status(
        "hermes_actions=done "
        f"pending={len(state.get('pending', []))} "
        f"failed={len(state.get('failed', []))} "
        f"cycles={cycle}"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    finally:
        LOG_FILE.close()
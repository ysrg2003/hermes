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

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from context_guard import evaluate_usage, write_handoff
except ImportError:  # pragma: no cover - when run from an installed copy
    evaluate_usage = None  # type: ignore[assignment]
    write_handoff = None  # type: ignore[assignment]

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
CONTEXT_MAX_TOKENS = int(os.environ.get("CONTEXT_MAX_TOKENS", "0") or 0)
CONTEXT_WARN_PERCENT = int(os.environ.get("CONTEXT_WARN_PERCENT", "60") or 60)
CONTEXT_BRANCH_PERCENT = int(os.environ.get("CONTEXT_BRANCH_PERCENT", "70") or 70)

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


def session_key(prefix: str, chat_id: str | int, branch: int = 0) -> str:
    """Stable per-chat session scoped to the current provider/model and branch."""
    digest = hashlib.sha256(f"{MODEL}|{PROVIDER}|{branch}".encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{chat_id}-{branch}-{digest}"


def run_hermes(
    prompt: str,
    session: str | None = None,
    budget: int = MESSAGE_BUDGET,
) -> tuple[str, dict]:
    """Run one Hermes turn and return (reply, usage).

    Usage is written by Hermes' `--usage-file` so the context guard can measure
    the real input pressure for this turn instead of guessing from characters.
    """
    usage_path = STATE / "logs" / f"usage-{os.getpid()}-{uuid.uuid4().hex[:8]}.json"
    usage_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        HERMES,
        "--usage-file",
        str(usage_path),
        "-z",
        prompt,
        "--provider",
        PROVIDER,
        "--model",
        MODEL,
        "--yolo",
    ]
    # Deliberately no --continue: Hermes refuses to resume when CLI overrides
    # differ from the session launch policy, which broke Telegram replies.
    # `session` is kept for callers that need the stable key; the branch key is
    # baked into the session name by the caller.
    debug(f"hermes budget={budget} prompt_chars={len(prompt)} usage={usage_path.name}")
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=budget + 60,
            env=scrubbed_env(),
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
    usage = load_json(usage_path, {})
    if not isinstance(usage, dict):
        usage = {}
    return output, usage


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


def handoff_prompt(chat_id: str | int, state: dict) -> str:
    handoff = state.get("handoffs", {}).get(str(chat_id))
    if not handoff:
        return ""
    lines = [
        "",
        "HANDOFF FROM THE PREVIOUS BRANCH",
        f"branch: {handoff.get('branch')}",
        f"context: {handoff.get('context_percent')}% of {handoff.get('context_max')} tokens",
    ]
    if handoff.get("goal"):
        lines.append(f"goal: {handoff['goal']}")
    if handoff.get("current_step"):
        lines.append(f"current_step: {handoff['current_step']}")
    if handoff.get("decisions"):
        lines.append("decisions: " + " | ".join(str(x) for x in handoff["decisions"]))
    if handoff.get("files"):
        lines.append("files: " + " | ".join(str(x) for x in handoff["files"]))
    if handoff.get("next_step"):
        lines.append(f"next_step: {handoff['next_step']}")
    if handoff.get("blockers"):
        lines.append("blockers: " + " | ".join(str(x) for x in handoff["blockers"]))
    lines.append("Continue from this state; do not repeat completed work.")
    return "\n".join(lines)


def branch_context(
    chat_id: str | int,
    usage: dict,
    state: dict,
    current_text: str,
) -> dict:
    branch = int(state.get("branches", {}).get(str(chat_id), 0)) + 1
    path = STATE / "handoffs" / f"{chat_id}-{branch}.json"
    task = load_task_state()
    entry = task.get(f"{chat_id}:", {}) or {}
    # The current Telegram entry is keyed by message id; fall back to its text.
    current_step = current_text[:1000]
    for key, item in task.items():
        if str(item.get("chat_id")) == str(chat_id) and item.get("status") in {"running", "done"}:
            current_step = str(item.get("text") or current_step)[:1000]
            break
    record = write_handoff(
        path,
        chat_id=chat_id,
        branch=branch,
        usage=usage,
        maximum=CONTEXT_MAX_TOKENS,
        goal=str(entry.get("goal") or current_text[:500]),
        current_step=current_step,
        decisions=entry.get("decisions") if isinstance(entry.get("decisions"), list) else [],
        files=entry.get("files") if isinstance(entry.get("files"), list) else [],
        next_step="Continue from the last completed step and the handoff above.",
        blockers=entry.get("blockers") if isinstance(entry.get("blockers"), list) else [],
    )
    state.setdefault("branches", {})[str(chat_id)] = branch
    state.setdefault("handoffs", {})[str(chat_id)] = record
    return record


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
        branch = int(state.get("branches", {}).get(str(chat_id), 0))
        session = session_key("tg", chat_id, branch)
        prompt = text
        handoff = handoff_prompt(chat_id, state)
        if handoff:
            prompt = handoff + "\n\n" + text
        mark_task(chat_id, message_id, status="running", text=text, attempts=int(item.get("attempts", 0)))
        try:
            reply, usage = run_hermes(prompt, session=session, budget=MESSAGE_BUDGET)
            send_message(chat_id, reply)
            processed += 1
            mark_task(chat_id, message_id, status="done", reply_chars=len(reply))
            debug(f"replied chat={chat_id} message={message_id} reply_chars={len(reply)}")

            if CONTEXT_MAX_TOKENS > 0 and evaluate_usage is not None:
                action = evaluate_usage(usage, CONTEXT_MAX_TOKENS)
                if action == "remind":
                    send_message(
                        chat_id,
                        "Context is at 60%: branching the conversation is recommended "
                        "to keep quality and avoid hallucination. Say 'branch' and I will start a clean branch.",
                    )
                    debug(f"context_remind chat={chat_id} usage={usage}")
                elif action == "branch":
                    record = branch_context(chat_id, usage, state, text)
                    send_message(
                        chat_id,
                        f"Context reached 70%: I branched to branch {record.get('branch')} and "
                        "will continue from the handoff in the new branch.",
                    )
                    debug(f"context_branch chat={chat_id} branch={record.get('branch')} usage={usage}")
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
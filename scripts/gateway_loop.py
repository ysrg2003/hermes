import json
import os
import platform
import signal
import subprocess
import time
import urllib.request
from pathlib import Path

HERMES = os.environ.get("HERMES_BIN", "hermes")
HOME = Path(os.environ["HERMES_HOME"])
STATE = Path(os.environ["STATE_DIR"])
WORKSPACE = Path(os.environ.get("WORKSPACE") or os.getcwd()).resolve()
MAX_SECONDS = int(os.environ.get("GATEWAY_MAX_SECONDS", "19800"))
POLL_SECONDS = int(os.environ.get("GATEWAY_POLL_SECONDS", "30"))
STATE_SAVE_SECONDS = int(os.environ.get("STATE_SAVE_SECONDS", "300"))
LOG_DIR = STATE / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = LOG_DIR / "gateway.log"


def log(message: str) -> None:
    print(f"gateway_loop {message}", flush=True)


def _env_setting(name: str) -> str:
    path = HOME / ".env"
    try:
        for line in path.read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                if key.strip() == name:
                    return value.strip().strip("'")
    except Exception:
        pass
    return os.environ.get(name, "")


def _send_telegram(text: str) -> None:
    token = _env_setting("TELEGRAM_BOT_TOKEN")
    chat = _env_setting("ALLOWED_CHAT_ID")
    if not token or not chat:
        log("startup notice skipped: missing bot token/chat")
        return
    payload = json.dumps({"chat_id": chat, "text": text}).encode()
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            log(f"startup notice sent http={response.status}")
    except Exception as exc:
        log(f"startup notice failed: {exc}")


def main() -> int:
    if not WORKSPACE.is_dir():
        log(f"workspace is not a directory: {WORKSPACE}")
        return 2
    started = time.monotonic()
    last_save = started
    process: subprocess.Popen | None = None
    restarts = 0
    gateway_started = time.monotonic()
    startup_notified = False
    log(
        f"start budget={MAX_SECONDS}s hermes={HERMES} "
        f"os={platform.system()} workspace={WORKSPACE}"
    )

    while True:
        elapsed = time.monotonic() - started
        if elapsed >= MAX_SECONDS:
            log("budget reached; stopping gateway")
            if process is not None and process.poll() is None:
                process.send_signal(signal.SIGTERM)
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            break

        if process is None or process.poll() is not None:
            if process is not None:
                restarts += 1
                log(f"gateway exited code={process.returncode}; restarts={restarts}")
                if restarts > 3:
                    log("too many gateway restarts; failing")
                    return 1
            log("starting gateway")
            log_handle = open(LOG_PATH, "ab", buffering=0)
            command = [
                HERMES, "gateway", "run",
                "--accept-hooks",
                "--external-supervisor",
            ]
            process = subprocess.Popen(
                command,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                env=os.environ.copy(),
                cwd=WORKSPACE,
            )
            log_handle.close()
            gateway_started = time.monotonic()
            startup_notified = False

        if not startup_notified and time.monotonic() - gateway_started >= 20:
            _send_telegram("✅ Hermes bot online — جاهز للاستمرار. للبدء بدليل إعداد اختياري للحسابات والنماذج أرسل /tutorial.")
            startup_notified = True

        time.sleep(POLL_SECONDS)
        if time.monotonic() - last_save >= STATE_SAVE_SECONDS:
            log("periodic state save")
            subprocess.run(
                ["bash", str(Path(__file__).with_name("save_hermes_state.sh"))],
                env=os.environ.copy(),
                check=False,
            )
            last_save = time.monotonic()
        log(f"alive={process.poll() is None} uptime={int(time.monotonic() - started)}s")

    log("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

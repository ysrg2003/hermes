import os
import signal
import subprocess
import time
from pathlib import Path

HERMES = os.environ.get("HERMES_BIN", "hermes")
HOME = Path(os.environ["HERMES_HOME"])
STATE = Path(os.environ["STATE_DIR"])
MAX_SECONDS = int(os.environ.get("GATEWAY_MAX_SECONDS", "19800"))
POLL_SECONDS = int(os.environ.get("GATEWAY_POLL_SECONDS", "30"))
STATE_SAVE_SECONDS = int(os.environ.get("STATE_SAVE_SECONDS", "300"))
LOG_DIR = STATE / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = LOG_DIR / "gateway.log"


def log(message: str) -> None:
    print(f"gateway_loop {message}", flush=True)


def main() -> int:
    started = time.monotonic()
    last_save = started
    process: subprocess.Popen | None = None
    restarts = 0
    log(f"start budget={MAX_SECONDS}s hmes={HERMES}")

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
            )
            log_handle.close()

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

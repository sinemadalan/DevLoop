import os
from pathlib import Path
import signal
from subprocess import DEVNULL, PIPE, STDOUT, Popen, TimeoutExpired
import sys
from threading import Event, Thread


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.config import Settings


def forward_output(process: Popen, name: str) -> None:
    with process.stdout:
        for line in process.stdout:
            print(f"[{name}] {line}", end="", flush=True)


def main() -> int:
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    commands = {
        "api": ["-m", "uvicorn", "app.main:app", "--port", "8000"],
        "worker": ["-u", "-m", "app.worker"],
        "preview": ["-m", "uvicorn", "app.preview_main:app", "--port", "8001"],
    }
    stopped = Event()

    def request_stop(_signum, _frame):
        stopped.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    processes = []
    readers = []
    exit_code = 0
    try:
        for name, command in commands.items():
            process = Popen(
                [sys.executable, *command], stdin=DEVNULL, stdout=PIPE,
                stderr=STDOUT, text=True, start_new_session=True,
            )
            processes.append(process)
            reader = Thread(target=forward_output, args=(process, name), daemon=True)
            reader.start()
            readers.append(reader)
        print(f"[dev] PIPELINE_MODE={settings.pipeline_mode}", flush=True)
        if settings.pipeline_mode == "fake" and settings.model_api_key:
            print(
                "[dev] WARNING: MODEL_API_KEY is set, but PIPELINE_MODE=fake (mock mode). "
                "Use PIPELINE_MODE=real to run with the model.",
                flush=True,
            )
        while not stopped.wait(0.2):
            for process in processes:
                if process.poll() is not None:
                    exit_code = process.returncode or 1
                    stopped.set()
                    break
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=12)
            except TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        for reader in readers:
            reader.join(timeout=1)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())

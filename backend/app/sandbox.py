from pathlib import Path
import re
from shutil import which
from subprocess import DEVNULL, PIPE, Popen, TimeoutExpired, run as subprocess_run
from threading import Thread
from time import monotonic
from uuid import uuid4

from .engine.contract import SandboxResult


RUNNER_IMAGE = "devloop-runner:dev"
MAX_OUTPUT_BYTES = 1024 * 1024
CPU_LIMIT = "1.5"
MEMORY_LIMIT = "2g"
PIDS_LIMIT = "256"
TMP_SIZE = "256m"
RUNNER_USER = "10001:10001"


def _docker(*args: str):
    try:
        return subprocess_run(
            ["docker", *args], stdin=DEVNULL, capture_output=True, text=True,
            timeout=5, check=False,
        )
    except (OSError, TimeoutExpired):
        return None


def _read_output(pipe, output: bytearray) -> None:
    with pipe:
        for chunk in iter(lambda: pipe.read(64 * 1024), b""):
            remaining = MAX_OUTPUT_BYTES - len(output)
            if remaining:
                output.extend(chunk[:remaining])


class DockerSandbox:
    def __init__(self, run_id: str | None = None, *, availability_ttl: int = 0):
        self.run_id = run_id if run_id is not None else str(uuid4())
        self.availability_ttl = availability_ttl
        self._checked_until = 0.0
        self._digest: str | None = None

    def available(self) -> bool:
        now = monotonic()
        if now >= self._checked_until:
            result = _docker("image", "inspect", "--format", "{{.Id}}", RUNNER_IMAGE) if which("docker") else None
            self._digest = (result.stdout.strip() or None) if result is not None and result.returncode == 0 else None
            self._checked_until = monotonic() + self.availability_ttl
        return self._digest is not None

    def isolation_info(self) -> dict:
        available = self.available()
        return {
            "available": available, "image": RUNNER_IMAGE, "image_digest": self._digest,
            "cpus": float(CPU_LIMIT), "memory": MEMORY_LIMIT, "pids_limit": int(PIDS_LIMIT),
            "tmpfs": TMP_SIZE, "network": "none", "user": RUNNER_USER, "read_only": True,
        }

    def kill_run(self) -> None:
        if not which("docker"):
            return
        result = _docker("ps", "-q", "--filter", f"name=^/devloop-{re.escape(self.run_id)}-")
        if result is not None and result.returncode == 0:
            containers = result.stdout.split()
            if containers:
                _docker("kill", *containers)

    def run(
        self, workdir: str, cmd: list[str], timeout_sec: int, env: dict | None = None
    ) -> SandboxResult:
        if not cmd or timeout_sec <= 0:
            raise ValueError("Sandbox needs a command and a positive timeout.")
        workspace = Path(workdir).resolve(strict=True)
        if not workspace.is_dir() or ":" in str(workspace):
            raise ValueError("Sandbox workdir must be a bind-mountable directory.")

        env_args = []
        for key, value in (env or {}).items():
            if key == "NODE_PATH" or not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", key) or not isinstance(value, str):
                raise ValueError("Invalid sandbox environment.")
            env_args.extend(("-e", f"{key}={value}"))

        name = f"devloop-{self.run_id}-{uuid4()}"
        args = [
            "docker", "run", "--rm", "--network", "none", "--user", RUNNER_USER, "--read-only",
            "--tmpfs", f"/tmp:rw,size={TMP_SIZE}", "--cpus", CPU_LIMIT, "--memory", MEMORY_LIMIT,
            "--pids-limit", PIDS_LIMIT, "--security-opt", "no-new-privileges", "--cap-drop", "ALL",
            "-v", f"{workspace}:/work:rw", "-w", "/work",
            "-e", "NODE_PATH=/opt/template/node_modules", *env_args,
            "--name", name, "--pull", "never", "--log-driver", "none", RUNNER_IMAGE, *cmd,
        ]
        stdout, stderr = bytearray(), bytearray()
        timed_out = False
        try:
            process = Popen(args, stdin=DEVNULL, stdout=PIPE, stderr=PIPE)
        except OSError as exc:
            return SandboxResult(125, "", str(exc), False)

        readers = [
            Thread(target=_read_output, args=(pipe, output))
            for pipe, output in ((process.stdout, stdout), (process.stderr, stderr))
        ]
        for reader in readers:
            reader.start()
        try:
            process.wait(timeout=timeout_sec)
        except TimeoutExpired:
            timed_out = True
        finally:
            if process.poll() is None:
                killed = _docker("kill", name)
                if process.poll() is None:
                    process.kill()
                process.wait()
                if killed is None or killed.returncode != 0:
                    _docker("kill", name)
            for reader in readers:
                reader.join()

        return SandboxResult(
            124 if timed_out else process.returncode,
            stdout.decode("utf-8", "ignore"), stderr.decode("utf-8", "ignore"), timed_out,
        )

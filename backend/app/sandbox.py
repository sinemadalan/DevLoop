from dataclasses import dataclass
from pathlib import Path
import re
from shutil import which
from subprocess import DEVNULL, PIPE, Popen, TimeoutExpired, run as subprocess_run
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4

from .engine.contract import SandboxResult


RUNNER_IMAGE = "devloop-runner:dev"
MAX_OUTPUT_BYTES = 1024 * 1024
CPU_LIMIT = "1.5"
MEMORY_LIMIT = "2g"
PIDS_LIMIT = "256"
TMP_SIZE = "256m"
RUNNER_USER = "10001:10001"
# Docker's default seccomp profile plus clone/unshare/setns/chroot without
# capabilities, so Chromium can build its own user-namespace sandbox inside a
# container that runs with --cap-drop ALL. Derived from Playwright v1.66.0's
# utils/docker/seccomp_profile.json (Apache-2.0); chroot added because the
# upstream profile only grants it with CAP_SYS_CHROOT.
SECCOMP_PROFILE = Path(__file__).resolve().parents[2] / "infra" / "runner" / "seccomp-chromium.json"


DAEMON_WAKE_TIMEOUT_SEC = 20
IMAGE_INSPECT_ATTEMPTS = 3
IMAGE_INSPECT_INTERVAL_SEC = 2.0

DOCKER_CLI_MISSING = "docker_cli_missing"
DAEMON_UNREACHABLE = "daemon_unreachable"
IMAGE_MISSING = "image_missing"
REASON_DETAILS = {
    DOCKER_CLI_MISSING: "Docker CLI not found in PATH.",
    DAEMON_UNREACHABLE: "Docker daemon did not respond to `docker info`.",
    IMAGE_MISSING: f"Docker runner image {RUNNER_IMAGE} was not found.",
}


@dataclass(frozen=True)
class _Availability:
    digest: str | None
    reason: str | None
    expires_at: float


def _docker(*args: str, timeout: float = 5):
    try:
        return subprocess_run(
            ["docker", *args], stdin=DEVNULL, capture_output=True, text=True,
            timeout=timeout, check=False,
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
    def __init__(
        self, run_id: str | None = None, *, availability_ttl: int = 0, unavailable_ttl: int = 0
    ):
        self.run_id = run_id if run_id is not None else str(uuid4())
        self.availability_ttl = availability_ttl
        self.unavailable_ttl = unavailable_ttl
        self._availability: _Availability | None = None

    def _probe(self) -> tuple[str | None, str | None]:
        """Return (image digest, None) or (None, reason code)."""
        if not which("docker"):
            return None, DOCKER_CLI_MISSING

        # Docker Desktop's Resource Saver stops the VM when idle; while it is
        # asleep `image inspect` can answer 404 for an image that exists.
        # `docker info` blocks until the engine is up, so wake it first.
        info = _docker("info", "--format", "{{.ServerVersion}}", timeout=DAEMON_WAKE_TIMEOUT_SEC)
        if info is None or info.returncode != 0:
            return None, DAEMON_UNREACHABLE

        for attempt in range(IMAGE_INSPECT_ATTEMPTS):
            if attempt:
                sleep(IMAGE_INSPECT_INTERVAL_SEC)
            result = _docker("image", "inspect", "--format", "{{.Id}}", RUNNER_IMAGE)
            if result is not None and result.returncode == 0 and (digest := result.stdout.strip()):
                return digest, None
        return None, IMAGE_MISSING

    def available(self, *, fresh: bool = False) -> bool:
        observed = self._availability
        if fresh or observed is None or monotonic() >= observed.expires_at:
            digest, reason = self._probe()
            ttl = self.availability_ttl if digest is not None else self.unavailable_ttl
            observed = _Availability(digest, reason, monotonic() + ttl)
            self._availability = observed
        return observed.digest is not None

    def isolation_info(self) -> dict:
        """Describe the last probe, including the reason for a negative result."""
        if self._availability is None:
            self.available()
        observed = self._availability
        assert observed is not None
        return {
            "available": observed.digest is not None, "image": RUNNER_IMAGE,
            "image_digest": observed.digest, "reason": observed.reason,
            "reason_detail": REASON_DETAILS.get(observed.reason) if observed.reason else None,
            "cpus": float(CPU_LIMIT), "memory": MEMORY_LIMIT, "pids_limit": int(PIDS_LIMIT),
            "tmpfs": TMP_SIZE, "network": "none", "user": RUNNER_USER, "read_only": True,
            "seccomp": SECCOMP_PROFILE.name,
        }

    def _containers(self):
        return _docker("ps", "-q", "--filter", f"name=^/devloop-{re.escape(self.run_id)}-")

    def kill_run(self) -> None:
        if not which("docker"):
            return
        result = self._containers()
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
            "--security-opt", f"seccomp={SECCOMP_PROFILE}",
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

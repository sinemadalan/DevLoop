from concurrent.futures import ThreadPoolExecutor
import json
from subprocess import CompletedProcess, TimeoutExpired, run
from time import monotonic, sleep

import pytest

from app import sandbox
from app.sandbox import DockerSandbox, MAX_OUTPUT_BYTES


@pytest.fixture
def docker(tmp_path):
    runner = DockerSandbox()
    if not runner.available():
        pytest.skip("Docker daemon or devloop-runner:dev image unavailable.")
    tmp_path.chmod(0o777)
    yield runner
    runner.kill_run()


IMAGE = ("image", "inspect", "--format", "{{.Id}}", sandbox.RUNNER_IMAGE)
INFO = ("info", "--format", "{{.ServerVersion}}")


@pytest.fixture
def no_sleep(monkeypatch):
    sleeps = []
    monkeypatch.setattr(sandbox, "sleep", sleeps.append)
    return sleeps


def test_health_sandbox_check_is_cached(monkeypatch, no_sleep):
    calls = []
    now = 1
    monkeypatch.setattr(sandbox, "monotonic", lambda: now)
    monkeypatch.setattr(sandbox, "which", lambda _: "/bin/docker")

    def docker(*args, **_):
        calls.append(args)
        return CompletedProcess(args, 0, "sha256:example\n", "")

    monkeypatch.setattr(sandbox, "_docker", docker)
    runner = DockerSandbox(availability_ttl=30, unavailable_ttl=5)
    assert runner.available()
    assert runner.isolation_info()["image_digest"] == "sha256:example"
    now = 30
    assert runner.available()
    assert calls == [INFO, IMAGE]
    now = 31
    assert runner.available()
    assert calls == [INFO, IMAGE, INFO, IMAGE]


def test_unavailable_health_probe_expires_after_five_seconds(monkeypatch, no_sleep):
    now = 1
    docker_cli = None
    monkeypatch.setattr(sandbox, "monotonic", lambda: now)
    monkeypatch.setattr(sandbox, "which", lambda _: docker_cli)
    monkeypatch.setattr(sandbox, "_docker", lambda *args, **_: CompletedProcess(args, 0, "sha256:ready\n", ""))
    runner = DockerSandbox(availability_ttl=30, unavailable_ttl=5)
    assert not runner.available()
    assert runner.isolation_info()["reason"] == "docker_cli_missing"
    docker_cli = "/bin/docker"
    now = 5.99
    assert not runner.available()
    now = 6
    assert runner.available()
    info = runner.isolation_info()
    assert info["reason"] is None and info["reason_detail"] is None


def test_fresh_probe_bypasses_negative_cache(monkeypatch, no_sleep):
    docker_cli = None
    monkeypatch.setattr(sandbox, "which", lambda _: docker_cli)
    monkeypatch.setattr(sandbox, "_docker", lambda *args, **_: CompletedProcess(args, 0, "sha256:ready\n", ""))
    runner = DockerSandbox(availability_ttl=60, unavailable_ttl=60)
    assert not runner.available()
    docker_cli = "/bin/docker"
    assert not runner.available()
    assert runner.available(fresh=True)


def test_sleeping_docker_desktop_is_woken_before_image_is_declared_missing(monkeypatch, no_sleep):
    """Resource Saver: the first inspect 404s while the VM boots, the second finds the image."""
    calls = []
    monkeypatch.setattr(sandbox, "which", lambda _: "/bin/docker")
    responses = iter([
        CompletedProcess(["docker", *INFO], 0, "29.1.0\n", ""),
        CompletedProcess(["docker", *IMAGE], 1, "", "Error response from daemon: No such image"),
        CompletedProcess(["docker", *IMAGE], 0, "sha256:awake\n", ""),
    ])

    def fake_run(cmd, **kwargs):
        calls.append((tuple(cmd[1:]), kwargs["timeout"]))
        return next(responses)

    monkeypatch.setattr(sandbox, "subprocess_run", fake_run)
    runner = DockerSandbox("readiness")
    assert runner.available()
    assert runner.isolation_info()["image_digest"] == "sha256:awake"
    assert calls == [(INFO, 20), (IMAGE, 5), (IMAGE, 5)]
    assert no_sleep == [2.0]


def test_daemon_timeout_reports_daemon_unreachable(monkeypatch, no_sleep):
    calls = []
    monkeypatch.setattr(sandbox, "which", lambda _: "/bin/docker")

    def fake_run(cmd, **kwargs):
        calls.append(tuple(cmd[1:]))
        raise TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(sandbox, "subprocess_run", fake_run)
    runner = DockerSandbox()
    assert not runner.available()
    info = runner.isolation_info()
    assert info["reason"] == "daemon_unreachable"
    assert info["reason_detail"] == "Docker daemon did not respond to `docker info`."
    assert calls == [INFO]


def test_image_missing_after_three_attempts(monkeypatch, no_sleep):
    calls = []
    monkeypatch.setattr(sandbox, "which", lambda _: "/bin/docker")

    def docker(*args, **_):
        calls.append(args)
        if args[0] == "info":
            return CompletedProcess(args, 0, "29.1.0\n", "")
        return CompletedProcess(args, 1, "", "Error response from daemon: No such image")

    monkeypatch.setattr(sandbox, "_docker", docker)
    runner = DockerSandbox()
    assert not runner.available()
    info = runner.isolation_info()
    assert info["reason"] == "image_missing"
    assert info["reason_detail"] == "Docker runner image devloop-runner:dev was not found."
    assert calls == [INFO, IMAGE, IMAGE, IMAGE]
    assert no_sleep == [2.0, 2.0]


def test_missing_cli_reason_detail(monkeypatch):
    monkeypatch.setattr(sandbox, "which", lambda _: None)
    info = DockerSandbox().isolation_info()
    assert info["available"] is False
    assert (info["reason"], info["reason_detail"]) == ("docker_cli_missing", "Docker CLI not found in PATH.")



def test_docker_runs_without_root_and_does_not_pass_host_env(docker, tmp_path, monkeypatch):
    monkeypatch.setenv("DEVLOOP_SANDBOX_TEST_HOST_ONLY", "host-value")
    result = docker.run(str(tmp_path), [
        "sh", "-ec",
        'echo ok; whoami; id -u; test -z "$DEVLOOP_SANDBOX_TEST_HOST_ONLY"; '
        'printf "%s" "$PROVIDED" > /work/created.txt',
    ], 15, env={"PROVIDED": "runner-value"})
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == ["ok", "devloop", "10001"]
    assert (tmp_path / "created.txt").read_text() == "runner-value"


def test_docker_blocks_network_and_writes_outside_mount(docker, tmp_path):
    script = (
        "const fs = require('node:fs');"
        "const interfaces = Object.values(require('node:os').networkInterfaces()).flat();"
        "if (interfaces.some(address => !address.internal)) process.exit(2);"
        "try { fs.writeFileSync('/opt/template/outside.txt', 'blocked'); process.exit(3); }"
        "catch (e) { if (e.code !== 'EROFS' && e.code !== 'EACCES') throw e; }"
        "fetch('http://192.0.2.1/', {signal: AbortSignal.timeout(3000)})"
        ".then(() => process.exit(4), () => console.log('blocked'));"
    )
    result = docker.run(str(tmp_path), ["node", "-e", script], 15)
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == "blocked"


def test_docker_timeout_removes_container(docker, tmp_path):
    result = docker.run(str(tmp_path), ["sh", "-c", "echo started; sleep 60"], 2)
    assert result.timed_out and result.exit_code == 124
    assert result.stdout.strip() == "started"
    active = run(["docker", "ps", "-q", "--filter", f"name=devloop-{docker.run_id}"],
                 check=True, capture_output=True, text=True)
    assert not active.stdout.strip()


def test_docker_caps_stdout_and_stderr(docker, tmp_path):
    script = "process.stdout.write('a'.repeat(1500000)); process.stderr.write('b'.repeat(1500000));"
    result = docker.run(str(tmp_path), ["node", "-e", script], 15)
    assert result.exit_code == 0
    assert len(result.stdout) == len(result.stderr) == MAX_OUTPUT_BYTES


def test_worker_container_cleanup_targets_active_run(docker, tmp_path):
    marker = tmp_path / "started"
    with ThreadPoolExecutor() as executor:
        result = executor.submit(
            docker.run, str(tmp_path), ["sh", "-c", "touch /work/started; exec sleep 60"], 15,
        )
        deadline = monotonic() + 8
        while not marker.exists() and not result.done() and monotonic() < deadline:
            sleep(0.1)
        try:
            assert marker.exists(), "Container failed to start."
        finally:
            docker.kill_run()
        stopped = result.result(timeout=5)
    assert stopped.exit_code > 0 and not stopped.timed_out


def test_docker_builds_vite_config_without_host_node_modules(docker, tmp_path):
    (tmp_path / "package.json").write_text(
        '{"name":"offline-build","type":"module","scripts":{"build":"vite build"}}'
    )
    (tmp_path / "vite.config.ts").write_text(
        "import { defineConfig } from 'vite'; export default defineConfig({base:'./'});"
    )
    (tmp_path / "index.html").write_text(
        '<div id="root"></div><script type="module" src="/app.tsx"></script>'
    )
    (tmp_path / "app.tsx").write_text(
        "import React from 'react'; import { createRoot } from 'react-dom/client'; "
        "createRoot(document.getElementById('root')!).render(<h1>Runner smoke</h1>);"
    )
    result = docker.run(str(tmp_path), ["npm", "run", "build"], timeout_sec=30)
    assert result.exit_code == 0, result.stderr
    assert "./assets/" in (tmp_path / "dist" / "index.html").read_text()
    assert not (tmp_path / "node_modules").is_symlink()


def test_seccomp_profile_denies_by_default_and_allows_chromium_namespaces():
    profile = json.loads(sandbox.SECCOMP_PROFILE.read_text())
    assert profile["defaultAction"] == "SCMP_ACT_ERRNO"
    unconditional = {
        name for rule in profile["syscalls"]
        if rule["action"] == "SCMP_ACT_ALLOW" and not rule.get("includes") and not rule.get("args")
        for name in rule["names"]
    }
    assert {"clone", "unshare", "setns", "chroot"} <= unconditional
    assert not {"mount", "bpf", "init_module", "kexec_load", "reboot"} & unconditional
    assert ":" not in str(sandbox.SECCOMP_PROFILE)


def test_docker_run_applies_the_seccomp_profile(monkeypatch, tmp_path):
    seen = []

    class FakeProcess:
        stdout = stderr = None

        def __init__(self, args, **_):
            seen.append(args)
            from io import BytesIO
            self.stdout, self.stderr = BytesIO(), BytesIO()
            self.returncode = 0

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return 0

    monkeypatch.setattr(sandbox, "Popen", FakeProcess)
    DockerSandbox().run(str(tmp_path), ["true"], 5)
    args = seen[0]
    assert args[args.index(f"seccomp={sandbox.SECCOMP_PROFILE}") - 1] == "--security-opt"
    assert {"--cap-drop", "ALL", "no-new-privileges", "--read-only"} <= set(args)


CHROMIUM_PROBE = """
import { createRequire } from 'node:module'
const req = createRequire('/opt/template/package.json')
const { chromium } = req('playwright')
const browser = await chromium.launch({ headless: true, chromiumSandbox: true, timeout: 20000 })
const page = await browser.newPage()
await page.setContent('<h1>sandboxed</h1>')
console.log(await page.textContent('h1'))
await browser.close()
"""


def test_chromium_launches_with_its_own_sandbox(docker, tmp_path):
    (tmp_path / "probe.mjs").write_text(CHROMIUM_PROBE)
    result = docker.run(str(tmp_path), ["node", "probe.mjs"], 120)
    assert result.exit_code == 0, result.stderr[-2000:]
    assert result.stdout.strip() == "sandboxed"

from concurrent.futures import ThreadPoolExecutor
from subprocess import CompletedProcess, run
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


def test_health_sandbox_check_is_cached(monkeypatch):
    calls = []
    times = iter([1, 1, 12, 31, 31])
    monkeypatch.setattr(sandbox, "monotonic", lambda: next(times))
    monkeypatch.setattr(sandbox, "which", lambda _: "/bin/docker")

    def docker(*args):
        calls.append(args)
        return CompletedProcess(args, 0, "sha256:example\n", "")

    monkeypatch.setattr(sandbox, "_docker", docker)
    runner = DockerSandbox(availability_ttl=30)
    assert runner.available()
    assert runner.isolation_info()["image_digest"] == "sha256:example"
    assert len(calls) == 1
    assert runner.available()
    assert len(calls) == 2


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

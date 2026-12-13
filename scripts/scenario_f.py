from argparse import ArgumentParser
from contextlib import contextmanager
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
from socket import socket
from subprocess import DEVNULL, STDOUT, Popen, TimeoutExpired, run
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from zipfile import ZipFile

import httpx


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.sandbox import DockerSandbox


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def docker_running() -> bool:
    try:
        result = run(["docker", "info", "--format", "{{.ServerVersion}}"], stdout=DEVNULL,
                     stderr=DEVNULL, timeout=5, check=False)
    except (OSError, TimeoutExpired):
        return False
    return result.returncode == 0


def wait_for(check, timeout=30):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        try:
            result = check()
        except httpx.TransportError:
            result = None
        if result is not None:
            return result
        sleep(0.2)
    raise TimeoutError("Servis veya run süre içinde hazır olmadı.")


@contextmanager
def services(root: Path, port: int, env: dict):
    processes = []
    logs = []
    try:
        for name, command in {
            "api": ["-m", "uvicorn", "app.main:app", "--port", str(port)],
            "worker": ["-m", "app.worker"],
        }.items():
            log = root / f"{name}.log"
            logs.append(log)
            with log.open("w") as output:
                processes.append(Popen([sys.executable, *command], env=env, stdin=DEVNULL,
                                       stdout=output, stderr=STDOUT))
        yield
    except Exception:
        for log in logs:
            print(f"[{log.stem}] {log.read_text()}", end="", file=sys.stderr)
        raise
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=10)
            except TimeoutExpired:
                process.kill()
                process.wait()


def fixture_export(root: Path) -> tuple[dict, bytes]:
    with socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = os.environ | {
        "PIPELINE_MODE": "fixture", "DATA_DIR": str(root / "data"),
        "DATABASE_URL": f"sqlite:///{root / 'test.db'}",
    }
    with services(root, port, env), httpx.Client(base_url=f"http://127.0.0.1:{port}") as client:
        health = wait_for(lambda: client.get("/health").raise_for_status().json())
        print(f"[F] health={json.dumps(health, separators=(',', ':'))}")
        project = client.post("/projects", json={"name": "Senaryo F"}).raise_for_status().json()
        run_id = client.post(
            f"/projects/{project['id']}/runs", headers={"Idempotency-Key": "scenario-f"},
            files={"prompt": (None, "Etkinlik keşfi fixture'ını oluştur.")},
        ).raise_for_status().json()["run_id"]

        def completed():
            state = client.get(f"/runs/{run_id}").raise_for_status().json()
            return state if state["status"] in {"completed", "failed", "cancelled", "interrupted"} else None

        state = wait_for(completed)
        print(f"[F] run={state['status']} mode={state['mode']}")
        require(state["status"] == "completed", f"Fixture run tamamlanmadı: {state['error']}")
        require(state["mode"] == "recorded", "Run recorded modunda değil.")
        version = state["latest_version_id"]
        zip_response = client.get(f"/versions/{version}/export").raise_for_status()
        return {"version_id": version}, zip_response.content


def passed_version_export(version_id: str) -> tuple[dict, bytes]:
    with httpx.Client(base_url="http://localhost:8000") as client:
        report = client.get(f"/versions/{version_id}/report").raise_for_status().json()
        require(report["mode"] == "real" and bool(report["model_id"]), "Gerçek model raporu bulunamadı.")
        archive = client.get(f"/versions/{version_id}/export").raise_for_status()
    print(f"[F] export HTTP {archive.status_code} {len(archive.content)} bayt")
    return {
        "version_id": version_id, "status": "passed", "mode": "real", "model_id": report["model_id"],
    }, archive.content


def verify_and_extract(archive_bytes: bytes, workspace: Path, expected_manifest: dict) -> None:
    with ZipFile(BytesIO(archive_bytes)) as archive:
        names = archive.namelist()
        for name in names:
            path = PurePosixPath(name)
            require(not path.is_absolute() and ".." not in path.parts and "\\" not in name and ":" not in name,
                    f"Geçersiz ZIP yolu: {name}")
            require(all(part.casefold() != "node_modules" and not part.casefold().startswith(".env")
                        and not part.casefold().endswith((".pem", ".key"))
                        for part in path.parts), f"ZIP içinde yasak dosya: {name}")
        manifest = json.loads(archive.read("DEVLOOP_VERSION.json"))
        for field, expected in expected_manifest.items():
            require(manifest.get(field) == expected, f"Manifest {field} API ile eşleşmiyor.")
        print(f"[F] manifest {json.dumps(expected_manifest)} eşleşti; node_modules, .env, .pem ve .key yok.")
        archive.extractall(workspace)


def main() -> int:
    parser = ArgumentParser()
    parser.add_argument("--version-id", help="Yerel API'deki mevcut, gerçek ve passed bir sürümü doğrula.")
    args = parser.parse_args()
    if not docker_running():
        print("F SKIP — Docker çalışmıyor.")
        return 0
    sandbox = DockerSandbox()
    require(sandbox.available(), "devloop-runner:dev bulunamadı. Önce ./infra/runner/build.sh çalıştır.")
    with TemporaryDirectory(prefix="devloop-scenario-f-") as directory:
        root = Path(directory)
        manifest, archive = passed_version_export(args.version_id) if args.version_id else fixture_export(root)
        workspace = root / "export"
        workspace.mkdir(mode=0o777)
        workspace.chmod(0o777)
        verify_and_extract(archive, workspace, manifest)

        result = sandbox.run(
            str(workspace),
            ["sh", "-ec", "trap 'chmod -R a+rwX /work/node_modules /work/dist 2>/dev/null || :' EXIT; "
             'npm_cache=$(mktemp -d /tmp/devloop-npm-cache.XXXXXX); '
             'cp -R /opt/devloop-npm-cache/. "$npm_cache/"; '
             'npm ci --offline --cache "$npm_cache" --no-audit --no-fund; npm run build'],
            timeout_sec=60,
        )
        print(result.stdout)
        if result.stderr:
            print(result.stderr, file=sys.stderr)
        require(result.exit_code == 0 and (workspace / "dist" / "index.html").is_file(),
                f"Çevrimdışı build başarısız, exit_code={result.exit_code}.")
        print("F PASS — npm ci --offline ve npm run build (Docker --network none).")
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"F FAIL — {error}", file=sys.stderr)
        raise SystemExit(1)

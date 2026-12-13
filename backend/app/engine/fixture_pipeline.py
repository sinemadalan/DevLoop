from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

from ..services.storage import ensure_directory
from .contract import Ports, RunContext, RunOutcome, Sandbox


SOURCE = Path(__file__).with_name("fixtures") / "event-discovery"
FILES = ("index.html", "package.json", "package-lock.json", "vite.config.ts",
         "src/App.tsx", "src/dateBadge.ts", "src/styles.css")


class FixturePipeline:
    def __init__(self, data_dir: Path, timeout_sec: int):
        self.data_dir = data_dir
        self.timeout_sec = timeout_sec

    def run_pipeline(self, ctx: RunContext, ports: Ports, runner: Sandbox) -> RunOutcome:
        started = monotonic()
        if ports.is_cancelled():
            return RunOutcome("cancelled", None, None, None)

        ports.emit("planning", 0, "Gözden geçirilmiş etkinlik fixture'ı hazırlanıyor.")
        files = {name: (SOURCE / name).read_text(encoding="utf-8") for name in FILES}
        prompt = ctx.prompt.casefold()
        add_badge = ctx.base_version is not None and ("rozet" in prompt or "badge" in prompt)
        if add_badge:
            files["src/dateBadge.ts"] = "export const showDateBadge = true;\n"

        requirements = [
            ("R1", "Keşfet sayfasında üç etkinlik ve kategori filtresi gösterilir."),
            ("R2", "Etkinlik ayrıntıları ve favoriler açılır, favoriler tarayıcıda saklanır."),
            ("R3", "Kartlar mobil ekranda tek sütun gösterilir."),
        ]
        if add_badge:
            requirements.append(("R4", "Kartlarda tarih rozeti gösterilir."))
        plan = {
            "pages": [
                {"route": "/discover", "purpose": "Etkinlik keşfi", "actions": ["Kategori seç", "Etkinliği aç"]},
                {"route": "/events/:id", "purpose": "Etkinlik ayrıntısı", "actions": ["Favoriye ekle veya çıkar"]},
                {"route": "/favorites", "purpose": "Kaydedilen etkinlikler", "actions": ["Etkinliği aç"]},
            ],
            "components": ["Etkinlik kartı", "Kategori filtresi", "Favori düğmesi"],
            "data": {"event_count": 3, "favorites": "localStorage"},
            "visual": {"observed": [], "decisions": ["Koyu tema", "Mobilde tek sütun"]},
            "behavior": ["Tarayıcı geçmişiyle sayfalar arasında gezinilir."],
            "assumptions": ["Etkinlikler gözden geçirilmiş örnek veridir."],
            "requirements": [{"id": id_, "description": text, "mandatory": True} for id_, text in requirements],
            "file_plan": list(files),
        }
        meta = {"source": "fixture", "affected_requirements": ["R4"] if add_badge else [], "deleted_paths": []}
        base_id = ctx.base_version.id if ctx.base_version is not None else None
        summary = "Tarih rozetli etkinlik fixture'ı" if add_badge else "Etkinlik keşfi fixture'ı"
        version = ports.save_version(files, plan, summary, base_id, round=0, meta=meta)
        if ports.is_cancelled():
            return RunOutcome("cancelled", version.id, None, None)

        ports.emit("testing", 0, "Fixture build'i değerlendiriliyor.", version.id)
        error = None
        if runner.available():
            workspace = ensure_directory(self.data_dir, Path("tmp", ctx.run_id))
            with TemporaryDirectory(dir=workspace, prefix="fixture-build-") as directory:
                work = Path(directory)
                work.chmod(0o777)
                for name, content in files.items():
                    path = work / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(content, encoding="utf-8")

                result = runner.run(
                    directory, ["sh", "-ec", "umask 000; exec npm run build"], self.timeout_sec,
                    env={"DEVLOOP_PREVIEW_BASE": f"/v/{version.id}/"},
                )
                if ports.is_cancelled():
                    return RunOutcome("cancelled", version.id, None, None)
                logs = "\n".join(part for part in (result.stdout.strip(), result.stderr.strip()) if part)
                if result.timed_out:
                    error = {"code": "RUN_TIMEOUT", "message": "Fixture build exceeded the timeout."}
                elif result.exit_code != 0:
                    error = {"code": "BUILD_FAILED", "message": f"Fixture build exited with {result.exit_code}."}
                else:
                    ports.save_build(version.id, str(work / "dist"))
                build = {"status": "failed" if error else "passed", "logs": logs}
        else:
            error = {"code": "ISOLATION_UNAVAILABLE", "message": "Sandbox isolation is unavailable."}
            build = {"status": "not_run", "logs": error["message"]}

        checks = [
            {"id": str(uuid4()), "requirement_id": id_, "expected": text, "severity": "major"}
            for id_, text in requirements
        ]
        report = {
            "version_id": version.id, "round": 0, "duration_ms": int((monotonic() - started) * 1000),
            "build": build,
            "checks": [check | {"observed": "Dinamik test çalıştırılmadı.", "status": "not_run",
                                "evidence_ids": []} for check in checks],
            "findings": ["FIXTURE MODE — model kullanılmadı"], "artifacts": [], "design_spec": plan,
            "test_plan": {"checks": checks}, "expectation_changes": [],
            "model_id": None, "mode": "recorded", "fix_rounds": 0,
        }
        ports.save_report(version.id, report, [])
        ports.set_version_status(version.id, "not_run")
        if error is not None:
            return RunOutcome("failed", version.id, None, error)

        ports.emit("completed", 0, "Fixture build'i tamamlandı.", version.id)
        return RunOutcome("completed", version.id, None, None)

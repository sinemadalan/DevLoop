from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from uuid import uuid4

from .contract import Ports, RunContext, RunOutcome, Sandbox


FILES = {
    "index.html": """<!doctype html>
<html lang="tr">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Etkinlik Keşfi</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/App.tsx"></script>
  </body>
</html>
""",
    "package.json": """{
  "name": "devloop-mock",
  "private": true,
  "type": "module",
  "scripts": {"dev": "vite", "build": "vite build"},
  "dependencies": {"react": "19.1.0", "react-dom": "19.1.0"},
  "devDependencies": {"vite": "7.0.0"}
}
""",
    "src/App.tsx": """import React from 'react';
import { createRoot } from 'react-dom/client';

function App() {
  return (
    <main>
      <h1>Etkinlikleri keşfet</h1>
      <ul>
        <li>Gece Cazı · Moda Sahnesi</li>
        <li>Tasarım Pazarı · Karaköy</li>
      </ul>
    </main>
  );
}

createRoot(document.getElementById('root')!).render(<App />);
""",
}


def _cancelled_after_pause(ports: Ports) -> bool:
    sleep(0.5)
    return ports.is_cancelled()


class FakePipeline:
    def run_pipeline(self, ctx: RunContext, ports: Ports, runner: Sandbox) -> RunOutcome:
        if ports.is_cancelled():
            return RunOutcome("cancelled", None, None, None)

        ports.emit("planning", 0, "Sabit örnek uygulama planlanıyor.")
        if _cancelled_after_pause(ports):
            return RunOutcome("cancelled", None, None, None)

        ports.emit("coding", 0, "Örnek React dosyaları hazırlanıyor.")
        if _cancelled_after_pause(ports):
            return RunOutcome("cancelled", None, None, None)

        requirement = {
            "id": "R1",
            "description": "Örnek etkinlikleri listele.",
            "mandatory": True,
        }
        plan = {
            "pages": [{"route": "/", "purpose": "Etkinlikleri görme", "actions": []}],
            "components": ["App"],
            "data": {"events": ["title", "venue"]},
            "visual": {"observed": [], "decisions": []},
            "behavior": [],
            "assumptions": ["Etkinlikler sabit örnek veridir."],
            "requirements": [requirement],
            "file_plan": list(FILES),
        }
        base_id = ctx.base_version.id if ctx.base_version is not None else None
        version = ports.save_version(FILES.copy(), plan, "Örnek etkinlik listesi", base_id, round=0)
        if _cancelled_after_pause(ports):
            return RunOutcome("cancelled", version.id, None, None)

        with TemporaryDirectory(prefix="devloop-mock-dist-") as dist_dir:
            dist = Path(dist_dir)
            (dist / "assets").mkdir()
            (dist / "assets" / "preview.css").write_text(
                "body { font-family: system-ui; margin: 3rem; background: #111827; color: white; }\n",
                encoding="utf-8",
            )
            (dist / "index.html").write_text(
                "<!doctype html><html lang=\"tr\"><head><meta charset=\"utf-8\">"
                "<title>DevLoop örnek önizleme</title>"
                "<link rel=\"stylesheet\" href=\"./assets/preview.css\"></head>"
                "<body><main><h1>Etkinlikleri keşfet</h1><p>Gece Cazı · Moda Sahnesi</p>"
                "</main></body></html>\n",
                encoding="utf-8",
            )
            ports.save_build(version.id, dist_dir)

        ports.emit("testing", 0, "Mock raporu hazırlanıyor.", version.id)
        if _cancelled_after_pause(ports):
            return RunOutcome("cancelled", version.id, None, None)

        check = {
            "id": str(uuid4()),
            "requirement_id": requirement["id"],
            "expected": requirement["description"],
            "severity": "major",
        }
        report = {
            "version_id": version.id,
            "round": 0,
            "duration_ms": 0,
            "build": {"status": "not_run", "logs": "Build was not run in mock mode."},
            "checks": [check | {
                "observed": "Kontrol çalıştırılmadı.", "status": "not_run", "evidence_ids": [],
            }],
            "findings": ["MOCK MODE"],
            "artifacts": [],
            "design_spec": plan,
            "test_plan": {"checks": [check]},
            "expectation_changes": [],
            "model_id": ctx.model_id,
            "mode": "mock",
            "fix_rounds": 0,
        }
        ports.save_report(version.id, report, [])
        ports.set_version_status(version.id, "not_run")
        if _cancelled_after_pause(ports):
            return RunOutcome("cancelled", version.id, None, None)

        ports.emit("completed", 0, "Mock çalıştırma tamamlandı.", version.id)
        return RunOutcome("completed", version.id, None, None)

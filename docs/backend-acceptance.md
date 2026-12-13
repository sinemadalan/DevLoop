# Backend kabul kontrolü

Senaryo E gerçek Uvicorn bağlantısı ve ayrı worker süreci kullanır. Worker
FakePipeline'ı child process'te çalıştırır.

```sh
(cd backend && . .venv/bin/activate && pytest -q -s tests/test_scenario_e.py)
./scripts/scenario_f.sh
```

## E — Hata, iptal ve yeniden bağlanma

| Kontrol | Komut / test | Beklenen | Gözlenen |
| --- | --- | --- | --- |
| Okunamayan görsel | `pytest -q -s tests/test_scenario_e.py -k invalid-image` | HTTP 415 | `415 UNSUPPORTED_IMAGE` |
| 5 MiB üzeri görsel | `pytest -q -s tests/test_scenario_e.py -k oversized-image` | HTTP 413 | `413 IMAGE_TOO_LARGE` |
| Boş prompt | `pytest -q -s tests/test_scenario_e.py -k empty-prompt` | HTTP 422 | `422 VALIDATION_ERROR` |
| Aynı anahtar, aynı payload | `pytest -q -s tests/test_scenario_e.py -k idempotency` | İki HTTP 202, aynı run | `202 + 202`, SQLite'ta tek run |
| Aynı anahtar, farklı payload | `pytest -q -s tests/test_scenario_e.py -k idempotency` | HTTP 409 | `409 IDEMPOTENCY_CONFLICT` |
| Aktif run iptali | `pytest -q -s tests/test_scenario_e.py -k active_cancel` | `cancelled` ve run çalışma alanı temizlenir | `cancelled`, tmp silindi, run'a ait container kalmadı |
| Run timeout | `pytest -q -s tests/test_scenario_e.py -k worker_run_timeout` | `RUN_TIMEOUT_SEC=1` ile terminal hata | `failed RUN_TIMEOUT` |
| SSE yeniden bağlanma | `pytest -q -s tests/test_scenario_e.py -k real_disconnect` | `Last-Event-ID` sonrası kesintisiz, tekrarsız sıra | Cursor `2`, toplam sıra `[1, 2, 3, 4, 5]`, son olay `completed` |
| Worker SIGKILL ve restart | `pytest -q -s tests/test_scenario_e.py -k sigkill` | Aktif run `interrupted` | İlk worker çıkış kodu `-9`, yeni worker `interrupted INTERRUPTED` yazdı |
| Başka projeye ait base sürümü | `pytest -q -s tests/test_scenario_e.py -k cross_project` | HTTP 409 | `409 BASE_VERSION_CONFLICT` |
| Files, artifacts, preview ve export traversal | `pytest -q -s tests/test_scenario_e.py -k cross_project` | Her istek HTTP 404 | `files=404 artifacts=404 preview=404 export=404` |

`pytest -q -s tests/test_scenario_e.py` ilk kabul koşusunda 9 test geçti.

## F — Fixture export ve çevrimdışı build

| Kontrol | Komut | Beklenen | Gözlenen |
| --- | --- | --- | --- |
| Fixture run | `./scripts/scenario_f.sh` | Docker kullanılabilir, run `recorded` ve `completed` | `isolation_available=true`, `run=completed mode=recorded` |
| ZIP manifesti ve içerik | Aynı komut | `DEVLOOP_VERSION.json` içindeki sürüm run ile eşleşir, `node_modules` ve `.env*` dışarıda kalır | `manifest version_id=41ede0c4-a13a-400c-a614-05758cbbec1a eşleşti; node_modules ve .env yok` |
| Çevrimdışı kurulum | Aynı komut | `npm ci --offline` ağsız sandbox'ta tamamlanır | `added 20 packages in 557ms` |
| Export build | Aynı komut | `npm run build` çıktısı `dist/index.html` oluşturur | Vite `16 modules transformed`, `F PASS — npm ci --offline ve npm run build (Docker --network none).` |

Docker çalışmadığında betik `F SKIP` döndürür. Bu kabul koşusunda ARM64 Docker
daemon'ı çalışıyordu ve testler runner imajıyla yürütüldü.

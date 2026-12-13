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
| ZIP manifesti ve içerik | Aynı komut | `DEVLOOP_VERSION.json` içindeki sürüm run ile eşleşir, `node_modules` ve `.env*` dışarıda kalır | `manifest version_id=403ffb15-d66d-4a47-85be-449b1dcf96c2 eşleşti; node_modules ve .env yok` |
| Çevrimdışı kurulum | Aynı komut | `npm ci --offline` ağsız sandbox'ta tamamlanır | `added 20 packages in 632ms` |
| Export build | Aynı komut | `npm run build` çıktısı `dist/index.html` oluşturur | Vite `16 modules transformed`, `F PASS — npm ci --offline ve npm run build (Docker --network none).` |

Docker çalışmadığında betik `F SKIP` döndürür. Bu kabul koşusunda ARM64 Docker
daemon'ı çalışıyordu ve testler runner imajıyla yürütüldü.

## Temiz klon provası

`3794fdadbe772fd5a94614c8e904a6531bdb2293` commit'i geçici bir dizine
klonlandı. Başlangıçta klonda `.env` ve `backend/.venv` yoktu. README'deki
`cp .env.example .env`, `./infra/runner/build.sh` ve
`PIPELINE_MODE=fixture ./scripts/dev.sh` komutları Python 3.14.6 ve Node
v25.8.0 olan makinede çalıştırıldı. Ardından README'deki curl komutları uygulandı.

```text
Health {"status":"ok","pipeline_mode":"real","isolation_available":true}
SSE queued → planning → testing → completed
Preview http://localhost:8001/v/1d4826e1-0fd4-438c-90a5-444034d27bb5/ → 200
Variant diff ['src/dateBadge.ts']
Ctrl+C → çıkış 0
```

Chromium'da Keşfet sayfası üç kart gösterdi. Doğrudan etkinlik ayrıntı adresi
açıldı. İkinci sürüm üç tarih rozeti gösterdi. `Ctrl+C` sonrasında API, worker
ve preview kapandı.

`docker compose up --build` provasında üç servis de çalıştı. Health
`pipeline_mode=fake` ve `isolation_available=false` döndürdü. Worker'ın
bağlantıları arasında Docker soketi yoktu.

Geçici bir veri diziniyle provada `./scripts/reset-data.sh` reddedilen
onaydan sonra veriyi bıraktı. `./scripts/reset-data.sh --yes` veri dizinini,
ayrı konumdaki SQLite dosyasını ve WAL dosyasını sildi.

Son koşuda `pytest -q` ile 94 backend testi ve frozen fixture tutarlılık
kontrolünde 4 test geçti.

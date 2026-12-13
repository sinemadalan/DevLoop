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

## Real mode pilot

13 Aralık 2026, `integration/day1` `bffe239` (AI motoru `23fdfbd` dahil).
`PIPELINE_MODE=real`, `MODEL_PROVIDER=gemini`, `MODEL_ID=gemini-3.8-flash`.
Runner imajı `devloop-runner:dev` (`sha256:01417d0d570a`): Node v26.15.0,
vite 8.4.2, react 19.3.1, typescript 7.0.2, Playwright 1.66.0.

### Hazırlık

- Şablon kopyası ağsız sandbox'ta `npm run build` ile derlendi.
  `dist/index.html` göreli yollar kullandı (`./assets/...`).
- Etkinlik fixture'ı ve `runner/fixtures/event-discovery.json` gerçek
  sandbox'ta koşuldu. Build `passed`, 5 kontrol `passed`, görsel kontrol
  `review_required`, 15 kanıt dosyası.
- Bu sonuç iki backend düzeltmesinden sonra alındı:
  - `d7ebda7`: Docker'ın varsayılan seccomp profili Chromium'un kendi
    sandbox'ını engelliyordu, bu yüzden tüm tarayıcı kontrolleri `not_run`
    dönüyordu. Sandbox artık `infra/runner/seccomp-chromium.json` ile çalışıyor.
  - `294a17a`: `.env` değerleri `os.environ`'a geçmiyordu, motor model
    anahtarını göremiyordu. Run süreci bu değerleri artık motora aktarıyor.

### Senaryo A — görev listesi

İstek: "İki sayfalı görev listesi yap. Görev ekleyeyim, tamamlananları
filtreleyeyim." Proje `118f1621-2611-4511-b646-8fd7ac357e4f`.

| Run | Provider timeout | Süre | Sonuç | Son aşama |
| --- | --- | --- | --- | --- |
| `05ac0bda-c897-4289-8401-87a963c7862e` | 120 s | 240 s | `failed PROVIDER_TIMEOUT` | coding, round 0 |
| `dd43cb17-2cff-47fa-baef-cdba2c0eff3a` | 300 s | 116 s | `failed SCHEMA_ERROR` | planning |
| `5ddc84fe-190d-49cb-9a77-8e70c8535aaa` | 300 s | 180 s | `failed SCHEMA_ERROR` | planning |

Üç run'da da sürüm oluşmadı. Bu yüzden build logu, test raporu ve 8001
önizlemesi yok. Hepsi round 0'da kaldı. Run'larda `mode=real`,
`model_id=gemini-3.8-flash`.

- İlk run'da planlama yaklaşık 120 s sürdü. Kod üretimi isteği 120 s'lik
  provider sınırını aştı.
- Sonraki iki run'da test planı doğrulamadan geçmedi: model tarayıcı
  aksiyonlarını `{"open": "#/"}` biçiminde yazdı, doğrulayıcı
  `{"type": "open", "route": "#/"}` bekliyor.
- Aynı istekle ayrı bir planlama denemesinde de aynı hata iki kez çıktı.
  Tasarım çağrısı 20 s, test planı çağrıları 36 s ve 77 s sürdü.

Senaryo B, A geçmediği için koşulmadı.

### Açık noktalar

- Kod üretimi için 120 s'lik `PROVIDER_TIMEOUT_SEC` yetersiz kaldı. Pilot
  300 s provider ve 1800 s run sınırıyla tekrarlandı.
- Test planı biçim sorunu AI motoru tarafında. Çözülene kadar gerçek mod
  sürüm üretmiyor.

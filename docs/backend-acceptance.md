# Backend kabul kontrolü

## Özet

Demo: main üzerindeki `demo-day1` etiketi

| Senaryo | Mod | Son durum | Run | Sürüm | Kanıt | Sorumlu |
| --- | --- | --- | --- | --- | --- | --- |
| A — Metin (A5) | real | `completed`, 8/8 geçti | `550d7b21-8f1d-4768-8fbe-3e8f8e2bfead` | `de2ca789-6eec-40ae-81b5-af6b9d5df4a9` | [A5 raporu](#senaryo-a5--görev-listesi) · [Önizleme](demo/real-pilot/pilot-a5-root-desktop.png) | Kişi 1 |
| B — Referans (B7) | real | `REVIEW_REQUIRED`, 8 geçti, 1 görsel inceleme bekliyor | `a5454b97-9ec7-4b46-8df8-37f6416151de` | `38ab376f-89f7-4282-8db9-ed5c9ff51d53` | [B7 raporu ve görüntüler](#b7--gece-atlası) | Kişi 3 |
| C — Revizyon | real | `completed`, 8/8 geçti | `2ddb07d6-07a6-4b56-a00e-beee82541aad` | `51b0563b-8910-45d8-8014-ba9b59618b01` | [Base, diff ve önce/sonra](#c--b5-üzerine-tarih-rozeti-1) | Kişi 1 |
| D — Düzeltme (A3) | real | Gerçek düzeltme döngüsünde geçenler 1 → 2 → 3. Tam geçiş yok, 3. turda `PROVIDER_TIMEOUT` | `54e21e85-e126-4366-9db5-7fd2febd2608` | `0360ad22-c8a6-4733-8ab0-b9f74fc1c14b` (son) | [Üç sürümün raporu](#senaryo-a3) · [Önizleme](demo/real-pilot/pilot-a3-root-desktop.png) | Kişi 3 |
| E — Kesinti ve sınırlar | test | 9 test geçti | — | — | [Kontrol tablosu](#e--hata-iptal-ve-yeniden-bağlanma) · [Testler](../backend/tests/test_scenario_e.py) | Kişi 2 |
| F — ZIP teslimi | real (A5 ZIP) | **PASS**, çevrimdışı kurulum ve build geçti | `550d7b21-8f1d-4768-8fbe-3e8f8e2bfead` (A5) | `de2ca789-6eec-40ae-81b5-af6b9d5df4a9` | [F tekrar kaydı](#f-tekrar--a5-zipi-pass) | Kişi 2 |

### Açık bulgular

| Bulgu | Etki | Sorumlu |
| --- | --- | --- |
| B7 alt başlığı, üretilen `src/pages/DiscoverPage.tsx:61` | `İstanbul\'un` ters eğik çizgiyle görünüyor. `5a3c70a` ile prompt'ta düzeltildi, gerçek modda tekrar koşulmadı | Kişi 3 |
| C revizyonu, üretilen `src/data/eventsData.ts` | Tarih rozeti eklenirken kayıt sayısı 8'den 7'ye indi ve etkinlik kimlikleri değişti. Örneğin `istanbul-yayli` → `1`. `5a3c70a` ile prompt'ta düzeltildi, gerçek modda tekrar koşulmadı | Kişi 3 |
| Gemini kotası | Önceki denemelerde HTTP 429 `RESOURCE_EXHAUSTED` görüldü. Canlı koşu kotaya takılırsa kayıtlı gerçek pilotlar ve fixture provası kullanılabilir | Kişi 3 |

### Teslim provası

`integration/day1` dalı `d8251ef179b5099371a49acd0861fef42b7f68e8`
üzerinde `/tmp` altına klonlandı. README'deki kurulum ve API komutlarıyla
fixture run `ce274aaf-cab8-434a-9a54-18f9ceeca978`, sürüm
`150139de-be81-4800-9ddb-cfa2c3917fa5` üretildi. SSE akışı
`queued → planning → testing → completed`, rapor `recorded` ve build
`passed`. API önizlemeye 307 döndü. Chromium, 8001 portundaki
önizlemeyi HTTP 200 ile açtı ve üç etkinlik kartı gösterdi.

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

### Tur 2 — AI düzeltmesi `e63f874` sonrası

13 Aralık 2026, `integration/day1` `738cc67`. Bu sürüm frontend `6f47462` ve
AI `e63f874` birleşmelerini içeriyor. Sınırlar config ve `.env`'den geliyor:
provider 300 s, run 1800 s, sandbox 300 s. `/health` `isolation_available: true`
döndü. Tüm run'larda `mode=real`, `model_id=gemini-3.8-flash`.

| Senaryo | Proje | Run | Süre | Round | Sonuç |
| --- | --- | --- | --- | --- | --- |
| A | `3f1abb99-171d-45ce-a064-7eb1699af97c` | `39af14bf-75a3-48e1-b241-d4e88f804dd6` | 507 s | 1 | `failed INTERNAL` (backend hatası, düzeltildi) |
| B | `bafff43f-02f2-4d2a-b282-b6a45d96c774` | `ddc1c80d-be09-4f7d-a5d6-24293b9781b8` | 75 s | 0 | `failed PROVIDER_ERROR` (HTTP 429, planning) |
| A tekrar | `11278d7f-68e4-4dc1-aef2-1c297a41f8f1` | `1112f838-0007-4879-96c0-8ca2e0f53535` | 1 s | 0 | `failed PROVIDER_ERROR` (HTTP 429) |
| B tekrar | `7a8d6f66-88a1-44d3-a8a6-7ddb615b134d` | `43bf6a28-fdd1-434f-8a98-5d57e312fdfd` | 2 s | 0 | `failed PROVIDER_ERROR` (HTTP 429) |
| A tekrar, 3 dk sonra | `11278d7f-68e4-4dc1-aef2-1c297a41f8f1` | `5c746fe1-e275-4dee-9e58-8931bf593762` | 1 s | 0 | `failed PROVIDER_ERROR` (HTTP 429) |

B'nin referans görseli `docs/demo/reference-dark.png` (Gece Atlası). Tekrar
denemesi sırasında `45d62d4b-e7c5-4613-8d72-6f7f1e796ff8` adlı boş bir proje
de oluştu, ona run bağlanmadı.

#### Senaryo A, run `39af14bf`

Planlama 94 s, ilk kod üretimi 173 s, düzeltme turundaki kod üretimi 219 s sürdü.

| Sürüm | Round | Durum | Build | Kontroller (passed/failed/not_run/review_required) | fix_rounds |
| --- | --- | --- | --- | --- | --- |
| `eb9d1e24-0523-417f-bc24-c1f0cf4ce7aa` | 0 | `failed` | `failed` | 0 / 0 / 8 / 0 | 0 |
| `2679d435-b8d3-42f5-8ac9-0e3f12efe0fe` | 1 | `testing` (rapor kaydedilemedi) | `passed` | 0 / 8 / 0 / 0 (worker logundan) | 1 |

- **Round 0:** model `src/index.css`'e `@import "tailwindcss"` yazdı. Şablonda
  Tailwind yok, bu yüzden Vite build'i `ENOENT: tailwindcss` ile düştü. Bu hata
  AI tarafında.
- **Round 1:** model Tailwind'i `src/main.tsx:10`'da çalışma anında
  `https://cdn.tailwindcss.com` script'i ekleyerek yüklemeye çalıştı. Build
  geçti. Ama sandbox ağsız, önizlemenin CSP'si de `script-src 'self'`, yani
  script engellendi ve sayfa stilsiz kaldı. Sekiz kontrolün hepsi
  `Console: Failed to load resource: net::ERR_FAILED` yüzünden `failed` oldu.
  Bu da AI tarafında.
- **Backend hatası:** round 1 raporu kaydedilirken run çöktü. Hata
  `UNIQUE constraint failed: test_results.id`, olay mesajı "Pipeline exited
  unexpectedly.". Kontrol kimlikleri dondurulmuş test planından geliyor ve
  her turda aynı kalıyor. `test_results` tablosu ise `id`'yi global anahtar
  olarak tutuyordu.
  - `9918a6f` anahtarı `(id, version_id)` yaptı. Eski SQLite tablosu yerinde
    yeniden kuruluyor.
- **Backend hatası:** çöken run'ın round 1 sürümü `testing` durumunda kaldı.
  - `f7157e9` ile worker'ın bitirdiği run'larda (çökme, zaman aşımı, kesinti,
    iptal) `created` ve `testing` durumundaki sürümler artık `not_run` oluyor.
  - Bu run düzeltmeden önce bittiği için kaydında `testing` görünüyor.
- **8001 önizlemesi:** round 1 sürümü açıldı. Adres
  `http://localhost:8001/v/2679d435-b8d3-42f5-8ac9-0e3f12efe0fe/`, rotalar
  `#/` ve `#/tamamlananlar`, masaüstü ve mobil.
  - Her rota HTTP 200 döndü, metin geldi, yatay taşma yok.
  - Konsolda Tailwind CDN için CSP ihlali var.
  - Sayfa stilsiz: ilk ekranı dev boyutta bir SVG ikonu kaplıyor.
  - Kanıtlar: `docs/demo/real-pilot/pilot-a-v2-*.png` ve
    `docs/demo/real-pilot/pilot-a-v2-preview.json`.

#### Senaryo B ve tekrarlar

B, A'dan sonra kuyruktan çıktı. Planlamanın 74. saniyesinde Gemini HTTP 429
döndü, sürüm oluşmadı. Backend iki düzeltmeyle yeniden başlatıldıktan sonra
A ve B tekrar kuyruğa alındı. Üç dakika beklenip A bir kez daha denendi. Üç
tekrarın hepsi ilk provider çağrısında, 1–2 s içinde 429 aldı. Bu bir kota ya
da hız sınırı, kod hatası değil. Kota yenilenene ya da artırılana kadar gerçek
mod sürüm üretemiyor.

#### AI motoru için bulgular (Kişi 3)

| Dosya:satır | Beklenen | Gözlenen |
| --- | --- | --- |
| `backend/agents/prompts/__init__.py:38` | Model yalnızca React/React DOM ve düz CSS kullanır; CDN, Tailwind, harici font yüklemez | Round 0'da `@import "tailwindcss"`, round 1'de `cdn.tailwindcss.com` script'i |
| `backend/agents/source.py:76` (`validate_snapshot`) | Şablonda olmayan paket importları ve `http(s)://` kaynakları build'den önce `SCHEMA_ERROR` ya da bulgu olarak yakalanır | Bu durum build hatası ya da tüm kontrollerin konsol hatasıyla düşmesi olarak ortaya çıkıyor, bir düzeltme turu boşa gidiyor |
| `backend/agents/provider.py:87-90` | 429/503 için `Retry-After`'a uyan sınırlı yeniden deneme; mesajda kota mı hız sınırı mı olduğu ayırt edilir | İlk 429'da run `PROVIDER_ERROR` ile bitiyor, gövde atılıyor, neden görünmüyor |

#### Açık noktalar

- Gemini kotası. Gerçek mod pilotu kota yenilendikten sonra aynı iki
  istekle tekrarlanacak.
- A'nın geçmesi için yukarıdaki prompt veya doğrulayıcı düzeltmesi gerekiyor.
  Yoksa model büyük olasılıkla yine Tailwind'e yönelir.

### Tur 3 — URL engeli `f981f77` sonrası

13 Aralık 2026, `integration/day1` `86a6100`. Gemini anahtarı yenilendi.
`GeminiProvider.from_env()` ile tek bir `generate_json` bağlantı testi yapıldı:
HTTP 200, tek deneme, 2.7 s. Yeni kaynak doğrulayıcısı denendi: inline SVG
`xmlns` (`.tsx`, `.ts`, CSS `data:` URL) kabul ediliyor,
`https://cdn.tailwindcss.com` reddediliyor. Provider 300 s, run 1800 s.
`mode=real`, `model_id=gemini-3.8-flash`.

| Senaryo | Proje | Run | Süre | Round | Sonuç |
| --- | --- | --- | --- | --- | --- |
| A3 | `9bd011ea-6fee-4adb-9048-cf80c0347db1` | `54e21e85-e126-4366-9db5-7fd2febd2608` | 992 s | 3 | `failed PROVIDER_TIMEOUT` (round 3 kod üretimi) |
| B3 | `f4925703-2998-4899-9405-3d53a2c90c67` | `5b2b77af-4a71-4022-a3fc-22642d1c3e06` | 194 s | 0 | `cancelled` (coding sırasında, bilerek) |

#### Senaryo A3

Planlama 60 s sürdü. Kod üretimi round 0'da 108 s, round 1'de 290 s, round
2'de 204 s sürdü. Round 3'te 300 s'lik provider sınırına takıldı.

| Sürüm | Round | Durum | Build | p / f / nr / rr | fix_rounds |
| --- | --- | --- | --- | --- | --- |
| `de038526-6d7b-4f02-b364-a1873c36996b` | 0 | `failed` | `passed` | 1 / 6 / 0 / 0 | 0 |
| `007e27d0-8c0f-4622-b910-ae4d8810db2d` | 1 | `failed` | `passed` | 2 / 5 / 0 / 0 | 1 |
| `0360ad22-c8a6-4733-8ab0-b9f74fc1c14b` | 2 | `failed` | `passed` | 3 / 4 / 0 / 0 | 2 |

- Build her turda geçti. Tailwind ya da CDN kullanılmadı, CSS düz yazıldı.
- Geçen kontrol sayısı turdan tura arttı: 1 → 2 → 3.
- Kalan dört hatanın hepsi Playwright strict mode ihlali. Test planındaki
  seçiciler (`main`, `input[type='checkbox']`, `:is(li, article, div):has-text(...)`,
  `:is(section, div):has-text('%')`) birden fazla öğeyle eşleşiyor. Test planı
  dondurulmuş olduğu için düzeltme turları bunu değiştiremiyor, uygulama
  doğru çalışsa bile kontrol düşüyor.
- Round 3'te kod üretimi çağrısı 300 s'yi aştı, run `PROVIDER_TIMEOUT` ile
  bitti. Round 1 de 290 s ile sınıra yaklaşmıştı.
- **8001 önizlemesi** (son sürüm `0360ad22`): `#/` ve `#/tamamlananlar`,
  masaüstü ve mobil.
  - Her rota HTTP 200 döndü, yatay taşma yok.
  - Görev formu, kategori ve öncelik filtreleri, sekmeler ve istatistik
    kartları stilli ve kullanılabilir.
  - Konsolda tek bir 404 var: tarayıcının otomatik favicon isteği.
  - Kanıtlar: `docs/demo/real-pilot/pilot-a3-{root,tamamlananlar}-{desktop,mobile}.png`
    ve `pilot-a3-preview.json`.

#### Senaryo B3

A3 bittikten 1 dk sonra kuyruğa alındı. Planlama 70 s sürdü. Kod üretimi
sırasında iptal edildi (`POST /runs/{id}/cancel` → 202, 12:56:27'de
`cancelled`). Gerekçe: A3'teki seçici sorunu düzeltilmeden aynı biçimde
takılacaktı. Sürüm oluşmadı. İptalden sonra runner container'ı,
`data/tmp/<run>` çalışma alanı ve run alt süreci kalmadı.

#### AI motoru için bulgular (Kişi 3)

| Dosya:satır | Beklenen | Gözlenen |
| --- | --- | --- |
| `runner/browser.mjs:67-83` | `click`, `fill`, `select`, `visible` tek öğeye çözülür, ör. `.first()` ya da benzersizlik kontrolü | Strict locator kullanılıyor, çoklu eşleşme kontrolü her turda düşürüyor |
| `backend/agents/prompts/__init__.py:76` | Test planı tek öğeyle eşleşen seçiciler üretir (ör. `data-testid`) ve kod bu kimlikleri koyar | `main`, `select`, `h1, h2, h3` gibi geniş seçiciler |
| `backend/agents/provider.py` (timeout) | Büyük düzeltme turlarında kod üretimi provider sınırına sığar | Round 3 kod üretimi 300 s'yi aştı. `.env`'de `PROVIDER_TIMEOUT_SEC=600` ile tekrarlanacak |

### Tur 4 — test planı kod üretimine verildi (`496e721`)

13 Aralık 2026, `integration/day1` `1ed1202`. AI `496e721` iki şey ekledi:
test planı benzersiz `data-testid` seçicileri istiyor ve dondurulmuş test
planı kod üretimine veriliyor. Runner'daki `.first()` düzeltmesi bu sürümde
yok. `.env`'de `PROVIDER_TIMEOUT_SEC=600`. Settings ve `engine_environment`
600 / 1800 / 300 veriyor. Worker `.env` değişikliğinden sonra başlatıldı.
`/health` `isolation_available: true`. `mode=real`,
`model_id=gemini-3.8-flash`.

| Senaryo | Proje | Run | Süre | Round | Sonuç |
| --- | --- | --- | --- | --- | --- |
| A4 | `1ce952f4-9d28-4188-8b35-59867070eceb` | `caeb0cc5-1325-42d6-87cd-230446b2825b` | 60 s | 0 | `failed SCHEMA_ERROR` (planning) |
| B4 | — | — | — | — | koşulmadı |

- **A4:** planlama aşamasında test planı doğrulamadan geçmedi: "Tester
  action count requires a valid integer value." Sürüm, rapor ve önizleme
  oluşmadı. Bu yüzden `data-testid`'nin planda kullanılıp kodda karşılanıp
  karşılanmadığı bu turda gözlenemedi.
- **Kök neden (AI):**
  - `backend/agents/tester.py:25` `count` ve `columns` için alan listesini
    yalnızca `("selector",)` olarak tanımlıyor.
  - Bu yüzden `tester.py:29-46`'daki `ACTION_RESPONSE_SCHEMA` bu aksiyonlarda
    `value` alanı içermiyor ve `additionalProperties: false`.
  - Gemini şemaya uyunca `value` üretemiyor, ama `tester.py:143` tamsayı
    `value` istiyor.
  - `tester.py:37`'deki `"integer" if field == "value" and kind in ("count", "columns")`
    dalı hiç çalışmıyor. Bu hata yalnız model `count` veya `columns`
    planladığında ortaya çıkıyor, A3'te çıkmamıştı.
- **B4:** koşulmadı. İstek "mobilde tek sütun" istiyor ve plan büyük olasılıkla
  `columns` aksiyonu kullanacak, yani aynı hataya takılacak. B3 de aynı
  gerekçeyle iptal edilmişti.

#### AI motoru için bulgular (Kişi 3)

| Dosya:satır | Beklenen | Gözlenen |
| --- | --- | --- |
| `backend/agents/tester.py:25` | `count` ve `columns` için alanlar `("selector", "value")`, şemada `value` tamsayı | Alanlar `("selector",)`. Şema `value`'yu dışlıyor, doğrulama (`:143`) `value` istiyor, plan `SCHEMA_ERROR` ile düşüyor |
| `backend/agents/tests` | `count` ve `columns` için `ACTION_RESPONSE_SCHEMA` ile doğrulayıcının uyumunu sınayan bir test | Böyle bir test yok |
| `runner/browser.mjs:67-83` | Tur 3'teki `.first()` ya da benzersizlik düzeltmesi | Henüz push'lanmadı |

### Tur 5 — `count`/`columns` şeması ve runner `.first()` sonrası

13 Aralık 2026, `integration/day1` `64557f9`. Bu sürümde iki AI düzeltmesi
var: `e8e124f` runner aksiyonlarında ilk eşleşmeyi kullanıyor, `979bc5e`
`count` ve `columns` için tamsayı `value` istiyor. `ACTION_RESPONSE_SCHEMA`
içinde `count` → `{"type":"integer","minimum":0}`, `columns` →
`{"type":"integer","minimum":1}`, ikisinde de `value` zorunlu. Settings ve
`engine_environment` 600 / 3000 / 300. `/health` `isolation_available: true`.
`mode=real`, `model_id=gemini-3.8-flash`. B önce koşuldu, bittikten 1 dk sonra
A kuyruğa alındı.

| Senaryo | Proje | Run | Süre | Round | Sonuç |
| --- | --- | --- | --- | --- | --- |
| B5 | `465d3a3b-2404-4ff0-9b42-08047b7b4515` | `de109e14-9fc7-4a60-9b69-1f7a58ad49a2` | 356 s | 0 | `failed REVIEW_REQUIRED` |
| A5 | `ba197959-eda0-4307-9fca-2d7de7c869ee` | `550d7b21-8f1d-4768-8fbe-3e8f8e2bfead` | 153 s | 0 | **`completed`** |

| Sürüm | Senaryo | Round | Durum | Build | p / f / nr / rr | fix_rounds |
| --- | --- | --- | --- | --- | --- | --- |
| `d380d4cc-13b1-4df9-8b88-f99695d23103` | B5 | 0 | `review_required` | `passed` | 7 / 1 / 0 / 1 | 0 |
| `de2ca789-6eec-40ae-81b5-af6b9d5df4a9` | A5 | 0 | `passed` | `passed` | 8 / 0 / 0 / 0 | 0 |

#### Senaryo A5 — görev listesi

- Planlama 33 s, kod üretimi 116 s, build ve kontroller 3 s sürdü. İlk turda
  geçti. Run'ın `last_successful_version_id` değeri `de2ca789`.
- Sekiz kontrolün hepsi geçti. R1–R7 masaüstünde, R1 mobilde bir kez daha
  koşuldu.
- **`data-testid`:** test planındaki 37 seçicinin hepsi `data-testid`.
  23 farklı kimliğin 13'ü kodda sabit olarak var. Diğer 10'u
  `task-toggle-${task.title}` gibi başlıktan üretilen şablonlarla karşılanıyor.
  Hepsi koşuda çözüldü.
- **8001 önizlemesi:** `#/` ve `#/tamamlananlar`, masaüstü ve mobil.
  - Her rota HTTP 200 döndü, yatay taşma yok.
  - Konsolda yalnız tarayıcının otomatik favicon isteğinden gelen 404 var.
  - İlerleme paneli, görev formu, arama ve filtreler, tamamlananlar arşivi ve
    geri yükleme stilli ve çalışır durumda.
  - Kanıtlar: `docs/demo/real-pilot/pilot-a5-{root,tamamlananlar}-{desktop,mobile}.png`
    ve `pilot-a5-preview.json`.

#### Senaryo B5 — Gece Atlası (referans görselli)

- Referans görsel `docs/demo/reference-dark.png`. Planlama 49 s, kod üretimi
  288 s, build ve kontroller 18 s sürdü.
- Build geçti. Kontrollerin 7'si geçti: keşif, detay, kategori filtresi,
  favori kalıcılığı, mobilde 1 sütun ve masaüstünde 2 sütun (`columns`
  aksiyonu ile ölçüldü), bilet akışı.
- R6 (favoriler, blocker) `failed`. R1 görsel inceleme `review_required`.
- **`data-testid`:** test planındaki 29 seçicinin hepsi `data-testid`.
  21 farklı kimliğin 19'u kodda sabit olarak var. `favorite-btn-<id>` ve
  `event-card-<id>` ise `event.id` ile şablondan üretiliyor.
- **R6'nın kök nedeni (AI):**
  - Kontrol `#/favorites`'i yeni bir tarayıcı bağlamında açıyor ve
    `favorite-btn-istanbul-yayli`'nin hazır olmasını bekliyor.
  - Design spec başlangıç favorisi tanımlamıyor, sadece `localStorage`
    kullanıyor. Bu yüzden liste boş geliyor ve buton bulunamıyor
    (3500 ms zaman aşımı).
  - Test planında "önce favoriye ekle" ön koşulu eksik.
- **Düzeltme turu neden açılmadı (AI):** `backend/agents/pipeline.py:127-134`
  herhangi bir `review_required` kontrolde run'ı hemen bitiriyor. Başarısız
  zorunlu kontrolleri değerlendirmiyor. Referans görselli her run'da plan
  zorunlu bir `visual_review` içerdiği için B senaryosu hiçbir zaman düzeltme
  turuna giremiyor.
- **Görsel inceleme bulgusu:** kategori düğmeleri başlığın sağında değil alt
  satırda. Referansta olmayan bir arama çubuğu eklenmiş.
- **8001 önizlemesi:** `#/discover`, `#/events/istanbul-yayli` ve `#/favorites`,
  masaüstü ve mobil.
  - Her rota HTTP 200 döndü, yatay taşma yok.
  - Koyu tema, Gece Atlası logosu, kategori hapları, öne çıkan kart ve
    sarı-yeşil vurgu referansa çok yakın.
  - Mobilde tek sütun var. Boş favoriler ekranı bir "Etkinlikleri Keşfet"
    düğmesi gösteriyor.
  - Kusur: alt başlıkta `İstanbul\'da` görünüyor, JSX metnine kaçışlı tırnak
    sızmış.
  - Kanıtlar: `docs/demo/real-pilot/pilot-b5-{discover,events-istanbul-yayli,favorites}-{desktop,mobile}.png`
    ve `pilot-b5-preview.json`.

#### AI motoru için bulgular (Kişi 3)

| Dosya:satır | Beklenen | Gözlenen |
| --- | --- | --- |
| `backend/agents/pipeline.py:127-134` | Başarısız zorunlu kontrol varsa önce düzeltme turu çalışır. `REVIEW_REQUIRED` ile bitiş yalnız geri kalan tüm zorunlu kontroller geçtiğinde olur | İlk `review_required`'da run round 0'da bitiyor. B5'te başarısız R6 düzeltilemedi |
| `backend/agents/prompts/__init__.py` (test planı talimatı) | Her kontrol kendi ön koşulunu kurar, ör. favoriler sayfasından önce kartı favoriye ekler, ya da spec'teki başlangıç verisine dayanır | R6, spec'te olmayan bir başlangıç favorisi varsayıyor |
| Üretilen kod, B5 `DiscoverPage` alt başlığı | `İstanbul'da` | `İstanbul\'da`. JSX metninde kaçışlı tırnak görünür kalmış |

### Tur 6 — Senaryo C ve F (gerçek)

13 Aralık 2026, `integration/day1` `a4d4b44`. API ve preview yerelde
çalışıyordu. `/health` izolasyonun kullanılabildiğini doğruladı.

| Senaryo | Run / sürüm | SSE round'ları | p / f / nr / rr | fix_rounds | Süre | Sonuç |
| --- | --- | --- | --- | --- | --- | --- |
| C ilk deneme | `7abe8c1e-30f5-409c-94f5-4b3526042937` | 0 | — | — | 54,0 sn | **FAIL** · `failed SCHEMA_ERROR` |
| C aynı girdilerle tekrar | `50f6d518-9000-4033-ac71-fcfc2e0a8856` | 0 | — | — | 68,8 sn | **FAIL** · `failed SCHEMA_ERROR` |
| F, A5 export | `de2ca789-6eec-40ae-81b5-af6b9d5df4a9` | — | 8 / 0 / 0 / 0 | 0 | — | **FAIL** · export ve manifest geçti, çevrimdışı kurulum `ENOTCACHED` |

#### C — B5 üzerine tarih rozeti

- Proje `465d3a3b-2404-4ff0-9b42-08047b7b4515`, base
  `d380d4cc-13b1-4df9-8b88-f99695d23103`. Her iki istek de
  `Kartlara tarih rozeti ekle.` prompt'u ve ayrı bir `pilotC-` idempotency
  anahtarı gönderildi. İsteklere görsel eklenmedi. SSE iki koşuda da
  `queued → planning → failed` sırasıyla kapandı.
- İki koşu da `DesignSpec.visual.observed must be empty without a reference image.`
  hatasını verdi. `latest_version_id` ve `last_successful_version_id`
  ikisinde de `null` kaldı. Yeni sürümün base ilişkisi, diff'i, rozeti,
  favori ve filtre kontrolleri ile yeni sürüm ekran görüntüleri bu nedenle alınamadı.
- B5 proje listesindeki tek sürüm olarak kaldı. Rozetsiz `#/discover`
  önizlemesi masaüstü ve mobilde HTTP 200 döndü. Yatay taşma yoktu.
  Masaüstü konsolunda bir kaynak 404'ü, mobilde konsol hatası görülmedi.
  B5'in mevcut raporunda R2 (kategori filtresi) ve R5 (favori kalıcılığı)
  geçti. R6 (favoriler listesi) başarısız kaldı.
  [Masaüstü](demo/real-pilot/pilot-c-old-discover-desktop.png) ·
  [Mobil](demo/real-pilot/pilot-c-old-discover-mobile.png)

#### F — A5 ZIP'i çevrimdışı yeniden derleme

- Export HTTP 200 döndü. `devloop-pilot-a5-gorev-listesi-v1-passed.zip`
  25.394 bayt ve 19 dosya içeriyordu. Arşivde `package-lock.json` vardı.
  `DEVLOOP_VERSION.json` sürüm ve proje kimliklerini, `status=passed`,
  `mode=real` ve `model_id=gemini-3.8-flash` değerlerini API ile eşleştirdi.
- Arşiv yolları güvenliydi. `node_modules`, `dist`, `.env*`, anahtar
  dosyaları veya bilinen kimlik bilgisi kalıpları bulunmadı.
- `devloop-runner:dev` içinde ağ arayüzleri yalnız loopback'ti.
  `npm ci --offline --no-audit --no-fund`, `csstype@3.2.4` tarball'ı
  önbellekte bulunmadığı için çıkış kodu 1 verdi. Kurulum tamamlanmadığı
  için `npm run build` aşamasına geçilemedi.

| Dosya:satır | Beklenen | Gözlenen |
| --- | --- | --- |
| `backend/agents/developer.py:21-28`, `backend/agents/prompts/__init__.py:12-14` | Görselsiz revizyonda mevcut tasarım korunur ve yeni planın `visual.observed` alanı boş kalır | B5 planındaki sekiz görsel gözlem planlama girdisine taşınıyor. Model iki istekte de dolu `visual.observed` döndürdü ve doğrulama sürüm üretiminden önce durdu |
| `infra/runner/Dockerfile:12-16` | Gerçek export'un lockfile bağımlılıkları ağsız kurulum için runner önbelleğinde bulunur | `/opt/devloop-npm-cache` fixture lockfile'ıyla dolduruluyor. Gerçek A5 lockfile'ındaki `csstype@3.2.4` bu önbellekte yok |

#### F tekrar — A5 ZIP'i (**PASS**)

`1c1e2d6` ile runner imajı seçilen template veya fallback lockfile'ının
bağımlılıklarını fixture bağımlılıklarıyla birlikte `/opt/devloop-npm-cache`
dizinine alıyor. Senaryo F, salt okunur imajdaki önbelleği konteynerin
yazılabilir `/tmp` dizinine kopyalayıp `npm ci --offline --cache` ile kullanıyor.

```sh
./infra/runner/build.sh
./scripts/scenario_f.sh --version-id de2ca789-6eec-40ae-81b5-af6b9d5df4a9
```

| Kontrol | Gözlenen |
| --- | --- |
| A5 export ve manifest | HTTP 200, 25.394 bayt. `version_id`, `status=passed`, `mode=real` ve `model_id=gemini-3.8-flash` eşleşti. `node_modules`, `.env*`, `.pem` ve `.key` yok |
| A5 ağsız kurulum ve build | `--network none` altında `npm ci --offline` 26 paket kurdu. `npm run build` tamamlandı ve `dist/index.html` üretildi |
| Fallback ve fixture | Fallback lockfile ağ kapalıyken 23 paket kurdu. `./scripts/scenario_f.sh` fixture ZIP'ini 20 paketle kurup derledi |
| Backend testleri | Runner ve sandbox testleri dahil 156 test ve 51 alt test geçti |

### Tur 7 — B6

13 Aralık 2026. AI commit'i `5f1aa9fd834b0bf9b54dae633d19913c83c434af`
`integration/day1` dalına `2ee7472` ile alındı. Merge yalnızca
`backend/agents/pipeline.py`, `backend/agents/prompts/__init__.py` ve
`backend/agents/tests/test_pipeline.py` dosyalarını değiştirdi.
Backend'de 156 test ve 51 alt test geçti. Aktif run bulunmadığı
doğrulandıktan sonra backend yeniden başlatıldı. `/health` sonucu
`{"status":"ok","pipeline_mode":"real","isolation_available":true}`.

`Pilot B6 Gece Atlası` projesi `5fca74e6-84ac-4d48-8e21-a656c723e840`.
Referans `docs/demo/reference-dark.png` (PNG, 1536 × 1024, 1.985.473 bayt).
API referansı HTTP 200 ve `image/png` ile sundu. Model
`gemini-3.8-flash`. Her denemede ayrı bir idempotency anahtarıyla
aynı referans ve prompt gönderildi.

> Referanstaki koyu temayla keşif, detay ve favoriler ekranlarını oluştur: /discover, /events/:id, /favorites. Kategori filtresi, favoriler ve mobilde tek sütun olsun.

| Deneme | Run | SSE round'ları | Süre | Sonuç |
| --- | --- | --- | --- | --- |
| İlk | `4b20f8ce-22e0-42c4-9ffd-559a71be2d8c` | 0 | 337,5 sn | `failed / SCHEMA_ERROR` |
| İkinci | `0416e0e3-7809-4859-90a7-cc2b9e238fc0` | 0 | 25,3 sn | `failed / PROVIDER_ERROR` (HTTP 429) |
| 120 sn bekleme sonrası | `b4a39634-cc6f-417a-8b64-478ad07886af` | 0 | 23,3 sn | `failed / PROVIDER_ERROR` (HTTP 429) |

| Kontrol | Beklenen | Gözlenen |
| --- | --- | --- |
| SSE | Run son olaya kadar izlenir | İlk deneme `queued → planning → coding → failed`. Diğer iki deneme `queued → planning → failed`. Her akış terminal olayla kapandı |
| Sürüm, düzeltme ve kontroller | Başarısız zorunlu kontroller düzeltme turunu açar. Her sürümde p / f / nr / rr ve `fix_rounds` kaydedilir | Üç denemede de `latest_version_id=null` ve sürüm listesi boş. Düzeltme turu, kontrol sayıları ve `fix_rounds` gözlenemedi |
| Görsel inceleme | Diğer zorunlu kontroller geçince run `error.code=REVIEW_REQUIRED` ile biter. `visual_review` sonucu `review_required` olur ve rapora referans ile tarayıcı ekran görüntüsü eklenir | Yüklenen referans run API'sinden okunabildi. Sürüm ve rapor oluşmadığı için görsel kontrol ve rapor ekleri doğrulanamadı |
| R6 ve alt başlık | Favori kontrolü kendi aksiyonlarıyla önkoşulunu kurar. Keşif alt başlığında `İstanbul\\'da` görünmez | Test planı ve önizleme sunulmadığı için doğrulanamadı |
| 8001 önizlemesi | Keşif, favoriler ve bir etkinlik rotası masaüstü ve mobilde açılır | B6 sürümü oluşmadığından altı ekran görüntüsü alınamadı |

#### Bulgular

| Dosya:satır | Beklenen | Gözlenen |
| --- | --- | --- |
| `backend/agents/prompts/__init__.py:40-44`, `backend/agents/developer.py:66-79`, `backend/agents/source.py:115-123` | Üretilen kaynak yerel varlıklar kullanır ve doğrulamadan sonra sürüm kaydedilir | İlk deneme `External URLs are not allowed in generated source (src/data/eventsData.ts).` hatasıyla kayıttan önce durdu |
| `backend/agents/provider.py:95-103` | Model sağlayıcısı planlamayı tamamlar | Sonraki iki deneme sağlayıcının tekrarlarından sonra `HTTP 429 (RESOURCE_EXHAUSTED)` ile bitti. `/health` izolasyonu kullanılabilir göstermeye devam etti |

`backend/agents/tests/test_pipeline.py:211-238` içindeki test, görsel
inceleme beklerken başarısız zorunlu kontrolün düzeltme turuna girdiğini ve
kontrol geçtikten sonra `REVIEW_REQUIRED` döndüğünü doğruladı. B6 bunu
gerçek model ve tarayıcıyla sınama aşamasına ulaşamadı.

### Tur 8 — C tekrar ve B7

13 Aralık 2026. AI commit'i `687647561bad99a3a6ea97692cc6f7bd10d42188`
`integration/day1` dalına `aecfc80` ile alındı. Altı değişen dosyanın
tamamı `backend/agents/` altında. Backend'de 157 test ve 53 alt test geçti.
Aktif run bulunmadığında backend gerçek modda yeniden başlatıldı.
`/health` sonucu `{"status":"ok","pipeline_mode":"real","isolation_available":true}`.
Tek `generate_json` isteği HTTP 200 döndü ve beklenen JSON 53,26 sn'de
doğrulandı. İki pilotun modeli `gemini-3.8-flash`.

| Senaryo | Run | Round'lar | Süre | Sonuç |
| --- | --- | --- | --- | --- |
| C tekrar | `2ddb07d6-07a6-4b56-a00e-beee82541aad` | 0 | 458,0 sn | `completed` |
| B7 | `a5454b97-9ec7-4b46-8df8-37f6416151de` | 0 | 361,1 sn | `failed / REVIEW_REQUIRED` (beklenen) |

| Sürüm | Senaryo | Round | Durum | Build | p / f / nr / rr | fix_rounds |
| --- | --- | --- | --- | --- | --- | --- |
| `51b0563b-8910-45d8-8014-ba9b59618b01` | C | 0 | `passed` | `passed` | 8 / 0 / 0 / 0 | 0 |
| `38ab376f-89f7-4282-8db9-ed5c9ff51d53` | B7 | 0 | `review_required` | `passed` | 8 / 0 / 0 / 1 | 0 |

#### C — B5 üzerine tarih rozeti

- Proje `465d3a3b-2404-4ff0-9b42-08047b7b4515`. İstek
  `Kartlara tarih rozeti ekle.` prompt'u, base
  `d380d4cc-13b1-4df9-8b88-f99695d23103` ve görselsiz gönderildi.
  `reference_url=null`. SSE `queued → planning → coding → testing → completed`
  sırasıyla kapandı (seq 1–5). Planlama 175 sn, kod üretimi 279 sn, build ve
  kontroller yaklaşık 4 sn sürdü.
- Yeni Version ve diff aynı base kimliğini döndürdü. Diff'te eklenen veya
  silinen dosya yok, dokuz değişen dosya var. Tarih rozeti `EventCard.tsx`,
  `HeroFeaturedCard.tsx` ve `EventDetailPage.tsx` bileşenlerinde,
  tarih değerleri `src/data/eventsData.ts` içinde. Keşif önizlemesinde
  `date-badge-1` öğesi `24 Mayıs Cuma` gösterdi. Base sürümün kartlarında
  kategori rozeti gözlendi, tarih rozeti yoktu.
- R2 kategori filtresi, R5 favori ekleme ve kalıcılık, R6 favoriler listesi
  ve R8 tarih rozeti dahil sekiz kontrol geçti. `fix_rounds=0`,
  `expectation_changes=[]`.
- Base ve yeni sürüm `#/discover` önizlemeleri masaüstü ve mobilde HTTP 200
  döndü, yatay taşma görülmedi. Her iki sürümde masaüstü konsolunda bir
  kaynak 404'ü, mobilde konsol hatası yoktu. Revizyon tamamlandıktan sonra
  yeniden alınan base ekran görüntüleri mevcut dosyalarla bayt düzeyinde aynı.
- Revizyon etkinlik veri kimliklerini de değiştirdi. Örnek olarak base'deki
  `istanbul-yayli` yeni sürümde `1` oldu. Veri kaydı sayısı 8'den 7'ye indi.
  Bu ek değişiklikler tarih rozeti isteğinin kapsamını aşıyor.

[Eski masaüstü](demo/real-pilot/pilot-c-old-discover-desktop.png) ·
[Eski mobil](demo/real-pilot/pilot-c-old-discover-mobile.png) ·
[Yeni masaüstü](demo/real-pilot/pilot-c-new-discover-desktop.png) ·
[Yeni mobil](demo/real-pilot/pilot-c-new-discover-mobile.png)

#### B7 — Gece Atlası

- Proje `7e46fea6-0be7-48d3-9f5f-7c7be522707a`. B6 ile aynı prompt ve
  `docs/demo/reference-dark.png` kullanıldı. Referans PNG 1536 × 1024 ve
  1.985.473 bayt. B7, C'nin terminal durumundan 60,5 sn sonra kuyruğa alındı.
  SSE `queued → planning → coding → testing → failed` sırasıyla kapandı
  (seq 1–5). Planlama 150 sn, kod üretimi 162 sn, test ve görsel
  inceleme aşaması 49 sn sürdü.
- Sekiz zorunlu tarayıcı kontrolü geçti. Görsel R3 `review_required`
  döndü ve run beklenen `error.code=REVIEW_REQUIRED` ile sonlandı.
  Başarısız tarayıcı kontrolü olmadığı için düzeltme turu tetiklenmedi.
  `expectation_changes=[]`.
- R6, B7 planında etkinlik detayına ait ve geçti. B5'teki favori listesi
  kontrolü B7'de R5 olarak adlandırıldı. Bu kontrol `#/discover` açıyor,
  `favorite-btn-hero` ile favori ekliyor, `nav-favorites` ile listeye
  geçiyor ve `favorite-card-hero` öğesini doğruluyor. Ardından favoriyi
  kaldırıp boş durumu doğruluyor. Boş listeyi sınayan ayrı R5 ve kalıcılığı
  sınayan R4 de geçti.
- R3 görsel kontrolündeki iki kanıt API üzerinden HTTP 200 döndü.
  Tarayıcı ekran görüntüsü `28e02517-9725-42c5-8e79-f40106956c56`
  (1440 × 900). Referans `d8183580-bf8b-4e27-b45c-9caf0c7a8b7f`
  (1536 × 1024) ve run referansıyla bayt düzeyinde eşleşiyor. Görsel
  karşılaştırma hero fotoğrafı yerine koyu bir grafik kullanıldığını ve
  tarih/konum yerleşiminin referanstan farklı olduğunu kaydetti.
- `src/` ve `public/` altındaki 14 metin dosyasında harici URL bulunmadı.
  Keşif, favoriler ve Açık Hava Sineması detayının masaüstü ve mobil
  önizlemeleri ayrı sayfa yüklemelerinde HTTP 200 döndü. Yatay taşma ve
  dış origin isteği görülmedi. Keşfin masaüstü konsolunda bir kaynak 404'ü vardı.
- Alt başlıktaki kaçış karakteri duruyor. Üretilen
  `src/pages/DiscoverPage.tsx:61` satırındaki `İstanbul\'un` ekrana ters
  eğik çizgiyle yansıyor. Bu davranış
  `backend/agents/prompts/__init__.py` içindeki JSX apostrof talimatıyla uyuşmuyor.

| Rota | Masaüstü | Mobil |
| --- | --- | --- |
| `#/discover` | [Görüntü](demo/real-pilot/pilot-b7-discover-desktop.png) | [Görüntü](demo/real-pilot/pilot-b7-discover-mobile.png) |
| `#/favorites` | [Görüntü](demo/real-pilot/pilot-b7-favorites-desktop.png) | [Görüntü](demo/real-pilot/pilot-b7-favorites-mobile.png) |
| `#/events/acik-hava-sinemasi` | [Görüntü](demo/real-pilot/pilot-b7-events-acik-hava-sinemasi-desktop.png) | [Görüntü](demo/real-pilot/pilot-b7-events-acik-hava-sinemasi-mobile.png) |

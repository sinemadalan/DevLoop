v1 — FROZEN. Değişiklik yalnızca bug fix, Kişi 2 onayıyla.

# DevLoop HTTP API

Bu dosya frontend, backend ve demo arasındaki HTTP sözleşmesinin tek kaynağıdır.
[JSON fixture'ları](fixtures/) aynı etkinlik keşfi senaryosunu farklı anlarda
gösterir.

## Ortak kurallar

- JSON alan adları `snake_case` biçimindedir. Kaynak, check ve artifact kimlikleri
  UUID4 string'dir. Gereksinim referansları `R1` gibi DesignSpec etiketleridir.
- Tarihler ISO 8601 UTC biçiminde ve `Z` sonekiyle gelir.
- Yanıtlardaki nullable alanlar `null` değerle taşınır. Liste uçları boş sonuçta
  `{"items":[]}` döndürür.
- Kuyruk ve ilk üretim (planlama, kodlama, test) için `round` 0'dır.
  Düzeltme turları 1, 2 ve 3 olarak numaralanır.

### Hatalar

```json
{"error":{"code":"NOT_FOUND","message":"Project not found.","run_id":null}}
```

| HTTP | Durum | Kod |
| --- | --- | --- |
| 404 | Bilinmeyen proje, sürüm, run, dosya veya artifact | `NOT_FOUND` |
| 413 | Görsel 5 MB (5.242.880 bayt) sınırını aşıyor | `IMAGE_TOO_LARGE` |
| 415 | Görsel PNG, JPEG veya WebP olarak çözülemiyor ya da biçimi desteklenmiyor | `UNSUPPORTED_IMAGE` |
| 422 | Boş, eksik veya geçersiz alan | `VALIDATION_ERROR` |
| 409 | Aynı idempotency anahtarı farklı içerikle kullanılmış | `IDEMPOTENCY_CONFLICT` |
| 409 | Önizleme çıktısı hazır değil | `PREVIEW_NOT_READY` |
| 409 | Temel sürüm başka bir projeye ait | `BASE_VERSION_CONFLICT` |
| 500 | Beklenmeyen sunucu hatası; kısa genel mesaj | `INTERNAL` |

`error.run_id` hata bilinen bir run ile ilişkiliyse o run'ın kimliğidir, diğer
durumlarda `null` olur.

## Veri tipleri

| Tip | Alanlar |
| --- | --- |
| Project | `id`, `name`, `created_at`, `updated_at`, `latest_run_status` (Run status veya null), `latest_viewable_version_id` (UUID veya null) |
| Run | `id`, `project_id`, `status`, `round` (integer), `latest_version_id`, `last_successful_version_id` (ikisi de UUID veya null), `reference_url` (string veya null), `error` (`{code,message}` veya null), `model_id` (string veya null), `mode`, `created_at`, `started_at`, `finished_at` (son ikisi nullable) |
| Event | `run_id`, `seq` (integer, run başına 1'den başlar), `timestamp`, `status` (Run status), `round`, `message`, `version_id` (UUID veya null), `level` (`info`, `warn` veya `error`) |
| Version | `id`, `project_id`, `run_id`, `number` (integer, proje başına 1'den artar), `base_version_id` (UUID veya null), `status`, `summary`, `created_at`, `round` (integer), `preview_available` (boolean) |
| Report | `version_id`, `round`, `duration_ms` (integer), `build` (`{status,logs}`), `checks` (Check dizisi), `findings` (string dizisi), `artifacts` (Artifact dizisi), `design_spec` (DesignSpec), `test_plan` (TestPlan), `expectation_changes` (ExpectationChange dizisi), `model_id` (string veya null), `mode` (Run mode), `fix_rounds` (0–3 arası integer) |
| TestPlan | Pipeline'ın test planını içeren JSON nesnesi |
| ExpectationChange | `check_id` (Check UUID), `requirement_id` (DesignSpec gereksinim etiketi), `original_expected`, `new_expected`, `reason` (string) |
| Check | `id`, `requirement_id` (DesignSpec gereksinim etiketi), `expected`, `observed`, `status`, `severity`, `evidence_ids` (artifact UUID dizisi) |
| Artifact | `id`, `kind` (`screenshot` veya `log`), `path` (sürüme göreli dosya yolu) |
| DesignSpec | `pages` (`{route,purpose,actions}` nesnelerinin dizisi), `components` (string dizisi), `data` (JSON nesnesi), `visual` (`{observed,decisions}`), `behavior`, `assumptions`, `requirements` (`{id,description,mandatory}` nesnelerinin dizisi), `file_plan` (göreli dosya yolları) |

Ayrıca `logs` tek string, `actions`, `observed` (DesignSpec içinde),
`decisions`, `behavior` ve `assumptions` string dizileri, `mandatory`
boolean'dır.

`preview_available`, sürümün saklanmış build çıktısı olduğunda `true`
olur. `Report.fix_rounds`, rapor anına kadar yapılan düzeltme sayısıdır.

- **Run status** `queued`, `planning`, `coding`, `testing`, `correcting`,
  `completed`, `failed`, `cancelled`, `interrupted`.
  Normal akış `queued → planning → coding → testing → (correcting → testing) × en çok 3 → terminal`.
  Terminal durumlar `completed`, `failed`, `cancelled`, `interrupted` olur.
- **Run mode** `real`, `mock`, `recorded`.
- **Run error code** `PROVIDER_TIMEOUT`, `RUN_TIMEOUT`, `REVIEW_REQUIRED`,
  `PROVIDER_ERROR`, `SCHEMA_ERROR`, `BUILD_FAILED`, `TESTS_FAILED`,
  `ISOLATION_UNAVAILABLE`, `INTERRUPTED`, `INTERNAL`.
- **Version status** `created`, `testing`, `passed`, `failed`,
  `review_required`, `not_run`.
- **Check ve build status** `passed`, `failed`, `not_run`, `review_required`.
- **Check severity** `blocker`, `major`, `minor`.

## Endpoint'ler

### GET /health

İstek `GET /health`. Yanıt HTTP 200. `pipeline_mode` yapılandırılan
`fake` veya `real` modudur. `isolation_available`, sandbox kullanılabilirliğini
gösteren boolean'dır.

```json
{"status":"ok","pipeline_mode":"fake","isolation_available":false}
```

### POST /projects

İstek `POST /projects`, `Content-Type: application/json`.
`name` trim edildikten sonra 1–100 karakter olmalıdır.

```json
{"name":"Koyu temalı etkinlik keşfi"}
```

Yanıt HTTP 201.

```json
{"id":"4d361a7d-5583-41f4-84d1-49887512938e","name":"Koyu temalı etkinlik keşfi","created_at":"2026-12-13T09:00:00Z","updated_at":"2026-12-13T09:00:00Z","latest_run_status":null,"latest_viewable_version_id":null}
```

### GET /projects

İstek `GET /projects`. Yanıt HTTP 200. Projeler `updated_at` azalan sırada,
eşitlikte `id` artan sırada gelir. `latest_run_status` en son oluşturulan run'ın
güncel durumudur. `latest_viewable_version_id` projenin en yeni `passed`
sürümünün kimliğidir. Önizleme hazırlığı önizleme ucunda kontrol edilir.

```json
{"items":[{"id":"4d361a7d-5583-41f4-84d1-49887512938e","name":"Koyu temalı etkinlik keşfi","created_at":"2026-12-13T09:00:00Z","updated_at":"2026-12-13T09:02:20Z","latest_run_status":"completed","latest_viewable_version_id":"757987df-8c79-459d-bebd-d1d430446ba9"}]}
```

### POST /projects/{id}/runs

Örnek istek:

```sh
curl -X POST http://localhost:8000/projects/4d361a7d-5583-41f4-84d1-49887512938e/runs \
  -H 'Idempotency-Key: discovery-20261213-01' \
  -F 'prompt=Koyu temalı etkinlik keşfi oluştur.' \
  -F 'image=@reference.png;type=image/png'
```

`multipart/form-data` alanları `prompt` (zorunlu, trim sonrası 1–8000 karakter),
`image` (isteğe bağlı PNG/JPEG/WebP, en çok 5 MB) ve `base_version_id`
(isteğe bağlı UUID4). Görselin algılanan biçimi ve çözülebilirliği doğrulanır.
Temel sürüm varsa istek projesine ait olmalıdır. `Idempotency-Key` zorunlu,
boş olmayan bir header'dır. Doğrulama sırası proje, idempotency anahtarı,
prompt, temel sürüm ve görseldir.

Anahtar benzersizliği tüm projeler için ortaktır. `payload_hash`, proje kimliği,
trim edilmiş prompt, temel sürüm kimliği ve görsel baytlarının SHA-256 özetini
içeren kompakt UTF-8 JSON dizisinin SHA-256 özetidir. Eksik isteğe bağlı
değerler dizide `null` olarak yer alır. Aynı anahtar ve hash aynı HTTP 202 zarfını ve run
kimliğini verir. Anahtar aynı, hash farklıysa HTTP 409 döner.
Güncel durum `GET /runs/{id}` ile alınır.

Yanıt HTTP 202.

```json
{"run_id":"acde5c91-b692-492e-8d54-6e1ab87bb2c8","status":"queued"}
```

### GET /runs/{id}

İstek `GET /runs/acde5c91-b692-492e-8d54-6e1ab87bb2c8`. Yanıt HTTP 200.
`latest_version_id` run'ın son kaydettiği sürüm, `last_successful_version_id`
run içindeki en son `passed` sürümdür. Önceki run'lardan son passed sürüm
için `Project.latest_viewable_version_id` kullanılır. Mock run, sürüm durumu `not_run`
olarak tamamlanabilir.

`reference_url` görsel varsa `/runs/{id}/reference` yoludur, diğer
durumlarda `null` olur.

```json
{"id":"acde5c91-b692-492e-8d54-6e1ab87bb2c8","project_id":"4d361a7d-5583-41f4-84d1-49887512938e","status":"testing","round":0,"latest_version_id":"5ca2eb2d-64e2-4d86-b8a4-10e26d9163aa","last_successful_version_id":null,"reference_url":"/runs/acde5c91-b692-492e-8d54-6e1ab87bb2c8/reference","error":null,"model_id":"demo-model-v1","mode":"recorded","created_at":"2026-12-13T09:01:00Z","started_at":"2026-12-13T09:01:01Z","finished_at":null}
```

### GET /runs/{id}/reference

İstek `GET /runs/acde5c91-b692-492e-8d54-6e1ab87bb2c8/reference`.
Yanıt HTTP 200 ve `image/png` baytlarıdır.
Analiz kopyasının oranı korunur, uzun kenarı en çok 1568 pikseldir ve EXIF
verisi kaldırılır. Run ya da referans görseli bulunamazsa HTTP 404 döner.

### POST /runs/{id}/cancel

İstek `POST /runs/acde5c91-b692-492e-8d54-6e1ab87bb2c8/cancel`, gövde
gerekmez. Yanıt HTTP 202 ve mevcut Run durumudur. Kuyruktaki run hemen
`cancelled` olur. Aktif run için `cancel requested` olayı mevcut durumla
yayımlanır. Terminal run aynı Run nesnesiyle döner.

```json
{"id":"acde5c91-b692-492e-8d54-6e1ab87bb2c8","project_id":"4d361a7d-5583-41f4-84d1-49887512938e","status":"completed","round":1,"latest_version_id":"757987df-8c79-459d-bebd-d1d430446ba9","last_successful_version_id":"757987df-8c79-459d-bebd-d1d430446ba9","reference_url":"/runs/acde5c91-b692-492e-8d54-6e1ab87bb2c8/reference","error":null,"model_id":"demo-model-v1","mode":"recorded","created_at":"2026-12-13T09:01:00Z","started_at":"2026-12-13T09:01:01Z","finished_at":"2026-12-13T09:02:20Z"}
```

### GET /runs/{id}/events

İstek `GET /runs/acde5c91-b692-492e-8d54-6e1ab87bb2c8/events?after_seq=9`.
`Last-Event-ID: 9` header'ı eşdeğerdir ve ikisi birlikte varsa header
önceliklidir. Cursor varsayılan olarak 0'dır. Geçerli cursor negatif olmayan
bir tam sayıdır. `seq` cursor'dan büyük olaylar artan sırada iletilir.
Terminal run'da son olaydan sonra bağlantı kapanır.

Yanıt HTTP 200, `Content-Type: text/event-stream`. Bir SSE kaydı boş satırla
sonlanır.

```text
id: 10
event: progress
data: {"run_id":"acde5c91-b692-492e-8d54-6e1ab87bb2c8","seq":10,"timestamp":"2026-12-13T09:02:20Z","status":"completed","round":1,"message":"İkinci sürümün tüm kontrolleri geçti.","version_id":"757987df-8c79-459d-bebd-d1d430446ba9","level":"info"}

```

### GET /projects/{id}/versions

İstek `GET /projects/4d361a7d-5583-41f4-84d1-49887512938e/versions`.
Yanıt HTTP 200. Sürümler `number` azalan sırada gelir.

```json
{"items":[{"id":"757987df-8c79-459d-bebd-d1d430446ba9","project_id":"4d361a7d-5583-41f4-84d1-49887512938e","run_id":"acde5c91-b692-492e-8d54-6e1ab87bb2c8","number":2,"base_version_id":"5ca2eb2d-64e2-4d86-b8a4-10e26d9163aa","status":"passed","summary":"Mobilde etkinlik kartları tek sütuna alındı.","created_at":"2026-12-13T09:02:00Z","round":1,"preview_available":true},{"id":"5ca2eb2d-64e2-4d86-b8a4-10e26d9163aa","project_id":"4d361a7d-5583-41f4-84d1-49887512938e","run_id":"acde5c91-b692-492e-8d54-6e1ab87bb2c8","number":1,"base_version_id":null,"status":"failed","summary":"Etkinlik keşfi, detay ve favoriler sayfaları oluşturuldu.","created_at":"2026-12-13T09:01:20Z","round":0,"preview_available":true}]}
```

### GET /versions/{id}/files

İstek `GET /versions/757987df-8c79-459d-bebd-d1d430446ba9/files`.
Yanıt HTTP 200. `path` sürüm köküne göreli, `size` bayt cinsindendir.

```json
{"files":[{"path":"index.html","size":301},{"path":"package.json","size":260},{"path":"public/cover.png","size":8192},{"path":"src/App.tsx","size":2425}]}
```

İstek `GET /versions/757987df-8c79-459d-bebd-d1d430446ba9/files?path=src/App.tsx`.
HTTP 200 yanıtında `content` UTF-8 metindir. Aşağıdaki örnek kısaltılmıştır,
[tam içerik fixture'da](fixtures/version_file_content.json) yer alır.

```json
{"path":"src/App.tsx","content":"import React from 'react';\n"}
```

İstek `GET /versions/757987df-8c79-459d-bebd-d1d430446ba9/files?path=public/cover.png`.
Dosya binary ise yanıt HTTP 200, `content` alanı `null` ve `binary` alanı
`true` olur.

```json
{"path":"public/cover.png","content":null,"binary":true}
```

### GET /versions/{id}/report

İstek `GET /versions/757987df-8c79-459d-bebd-d1d430446ba9/report`.
Yanıt HTTP 200 ve `design_spec` alanını taşıyan Report nesnesidir. Aşağıdaki
örnek kısaltılmıştır. [Başarılı](fixtures/report_passed.json) ve
[başarısız](fixtures/report_failed.json) fixture'lar tüm R1–R5 kontrollerini içerir.

```json
{
  "version_id":"757987df-8c79-459d-bebd-d1d430446ba9",
  "round":1,
  "duration_ms":15640,
  "model_id":"demo-model-v1",
  "mode":"recorded",
  "fix_rounds":1,
  "test_plan":{"checks":[{"id":"27136110-d55b-4728-a094-52b7b7270296","requirement_id":"R5","expected":"390 px genişlikte kartlar tek sütun.","severity":"blocker"}]},
  "expectation_changes":[],
  "build":{"status":"passed","logs":"vite build completed"},
  "checks":[{"id":"27136110-d55b-4728-a094-52b7b7270296","requirement_id":"R5","expected":"390 px genişlikte kartlar tek sütun.","observed":"390 px genişlikte kartlar tek sütun.","status":"passed","severity":"blocker","evidence_ids":["03ee1278-6926-4edd-84db-68a29912d466"]}],
  "findings":[],
  "artifacts":[{"id":"03ee1278-6926-4edd-84db-68a29912d466","kind":"screenshot","path":"artifacts/mobile.png"}],
  "design_spec":{"pages":[{"route":"/discover","purpose":"Etkinliklere göz atma","actions":["Etkinliği aç"]}],"components":["EventCard"],"data":{},"visual":{"observed":[],"decisions":["Koyu arka plan"]},"behavior":["Mobilde kartlar tek sütunda dizilir."],"assumptions":[],"requirements":[{"id":"R5","description":"Mobilde kartları tek sütunda göster.","mandatory":true}],"file_plan":["src/App.tsx"]}
}
```

### GET /versions/{id}/preview

İstek `GET /versions/757987df-8c79-459d-bebd-d1d430446ba9/preview`.
Build hazırsa HTTP 307 ve `Location` header'ı döner. Çıktı hazır değilse
HTTP 409 `PREVIEW_NOT_READY` döner.

```http
HTTP/1.1 307 Temporary Redirect
Location: http://localhost:8001/v/757987df-8c79-459d-bebd-d1d430446ba9/
```

### GET /versions/{id}/export

İstek `GET /versions/757987df-8c79-459d-bebd-d1d430446ba9/export`.
Yanıt HTTP 200 ve ZIP baytlarıdır. Arşiv sürümün kaynak dosyalarını içerir.
Dosya adı `devloop-{project_slug}-v{number}-{status}.zip` biçimindedir.
Slug için proje adındaki harfler küçük ASCII biçimine dönüştürülür, sözcükler
tireyle ayrılır ve boş slug için `project` kullanılır.

```http
HTTP/1.1 200 OK
Content-Type: application/zip
Content-Disposition: attachment; filename="devloop-koyu-temali-etkinlik-kesfi-v2-passed.zip"
```

### GET /versions/{id}/diff

İstek `GET /versions/757987df-8c79-459d-bebd-d1d430446ba9/diff`.
Yanıt HTTP 200. Temel sürüm `null` ise tüm dosyalar `added` olarak
listelenir. `changes`, eklenenler ve silinenler dahil değişen her dosyanın
unified diff metnini taşır.

```json
{"base_version_id":"5ca2eb2d-64e2-4d86-b8a4-10e26d9163aa","added":[],"modified":["src/App.tsx"],"deleted":[],"changes":[{"path":"src/App.tsx","unified_diff":"--- a/src/App.tsx\n+++ b/src/App.tsx\n@@ -33,7 +33,7 @@\n         a { color: #a5b4fc; }\n         article { padding: 1rem; background: #1e293b; border-radius: 0.75rem; }\n         .grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 1rem; }\n-        @media (max-width: 640px) { .grid { grid-template-columns: repeat(2, 1fr); } }\n+        @media (max-width: 640px) { .grid { grid-template-columns: 1fr; } }\n       `}</style>\n       <nav aria-label=\"Ana menü\"><a href=\"/discover\">Keşfet</a><a href=\"/favorites\">Favoriler</a></nav>\n       <h1>{selected?.title ?? (route === '/favorites' ? 'Favoriler' : 'Etkinlikleri keşfet')}</h1>\n"}]}
```

### GET /versions/{id}/artifacts/{artifact_id}

İstek `GET /versions/757987df-8c79-459d-bebd-d1d430446ba9/artifacts/03ee1278-6926-4edd-84db-68a29912d466`.
Yanıt HTTP 200 ve artifact baytlarıdır. PNG dosyaları `image/png`, UTF-8
log dosyaları `text/plain; charset=utf-8` olarak sunulur.

```http
HTTP/1.1 200 OK
Content-Type: image/png
```

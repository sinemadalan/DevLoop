# DevLoop

DevLoop, web uygulaması sürümleri üretmek, sürümleri karşılaştırmak ve build
çıktılarını ayrı bir origin'de önizlemek için kullanılan bir çalışma alanıdır.

## Önkoşullar

- Python 3.11 veya üzeri, Git ve curl
- Frontend veya kaynak projeler için Node.js 20.19+ (20.x) ya da 22.12+
- Fixture ve real modları için çalışan Docker ve Buildx

[Docker Desktop kurulumu](https://docs.docker.com/get-docker/) ·
[Docker Engine kurulumu](https://docs.docker.com/engine/install/)

## Demo

### Fixture modu ve temiz kurulum

Yerel API ve preview için 8000 ve 8001 portlarının boş olduğundan emin ol.
Temiz bir dizinde repo'yu klonla ve fixture modunda başlat.

```sh
git clone --branch main --single-branch https://github.com/sinemadalan/DevLoop.git
cd DevLoop
cp .env.example .env
./infra/runner/build.sh
PIPELINE_MODE=fixture ./scripts/dev.sh
```

`scripts/dev.sh` ilk çalıştırmada backend sanal ortamını ve veri dizinini
hazırlar. API, worker ve preview loglarını ayrı öneklerle gösterir.
`Ctrl+C` üçünü kapatır.

API ve preview başladıktan sonra başka bir terminalde aşağıdaki komutları
çalıştır. `/health` yanıtında `isolation_available: true` beklenir.

```sh
curl -fsS http://localhost:8000/health

project_id=$(curl -fsS http://localhost:8000/projects \
  -H 'Content-Type: application/json' -d '{"name":"Etkinlik keşfi demo"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')

run_id=$(curl -fsS "http://localhost:8000/projects/$project_id/runs" \
  -H "Idempotency-Key: fixture-$project_id" \
  -F 'prompt=Etkinlik keşfi fixture’ını oluştur.' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["run_id"])')

curl -fsSN "http://localhost:8000/runs/$run_id/events"

version_id=$(curl -fsS "http://localhost:8000/runs/$run_id" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["latest_version_id"])')

curl -fsSL -o /dev/null -w '%{url_effective}\n' \
  "http://localhost:8000/versions/$version_id/preview"
```

Son komutun yazdığı adresi tarayıcıda aç. Tarih rozeti varyantı için aynı
projede `base_version_id` olarak ilk sürümü gönder, yeni bir idempotency
anahtarı kullan ve prompt'a `rozet` veya `badge` ekle. Yeni sürümün
değişikliğini `GET /versions/{id}/diff` üzerinden alabilirsin.

Platform arayüzünü API'ye bağlamak için repo kökünden ayrı bir terminal aç.

```sh
cd frontend
npm ci
npm run dev
```

Arayüz [http://localhost:5173](http://localhost:5173) adresinde açılır ve varsayılan olarak
`http://localhost:8000` API'sine bağlanır (`VITE_USE_MOCK=true` ile backend'siz örnek veri
modunda da açılabilir).

### Gerçek mod ve kayıtlı pilotlar

Repo kökünde `.env.example` üzerinden yerel `.env` oluştur. `.env` içine
`MODEL_PROVIDER=gemini`, kullanacağın `MODEL_ID` ve `MODEL_API_KEY` değerlerini
gir. Fixture oturumu açıksa kapat ve backend'i gerçek modda başlat.

```sh
./infra/runner/build.sh
PIPELINE_MODE=real ./scripts/dev.sh
```

Yeni bir gerçek koşu için yukarıdaki proje, run ve SSE komutlarını
istediğin prompt ile kullan. Bir gerçek run için **5–10 dakika** ayır.
Gemini HTTP 429 `RESOURCE_EXHAUSTED` dönerse canlı koşuyu durdur ve
sunumda kayıtlı pilot kanıtlarını veya fixture modunu kullan.

| Pilot | Proje | Run | Sürüm |
| --- | --- | --- | --- |
| A5 — Görev listesi | `ba197959-eda0-4307-9fca-2d7de7c869ee` | `550d7b21-8f1d-4768-8fbe-3e8f8e2bfead` | `de2ca789-6eec-40ae-81b5-af6b9d5df4a9` |
| B7 — Gece Atlası | `7e46fea6-0be7-48d3-9f5f-7c7be522707a` | `a5454b97-9ec7-4b46-8df8-37f6416151de` | `38ab376f-89f7-4282-8db9-ed5c9ff51d53` |
| C — Tarih rozeti | `465d3a3b-2404-4ff0-9b42-08047b7b4515` | `2ddb07d6-07a6-4b56-a00e-beee82541aad` | `51b0563b-8910-45d8-8014-ba9b59618b01` |

Kayıtlı run ve sürüm adresleri pilot veritabanını kullanan yerel API'de
açılır. Temiz klonda rapor ve ekran görüntülerine kabul kaydından ulaşılabilir.
[Pilot sonuçları ve kanıtlar](docs/backend-acceptance.md#özet)

## Çalışma modları

| Mod | Kullanım |
| --- | --- |
| `fake` | Varsayılan mod. API ve arayüz akışını Docker gerektirmeden denemek için sabit mock sürüm üretir. |
| `fixture` | Gözden geçirilmiş etkinlik projesini Docker'da derler. Run ve rapor `recorded`, dinamik testler ve sürüm `not_run` olarak kaydedilir. Model çağrısı yapılmaz. |
| `real` | `agents.pipeline.run_pipeline` giriş noktasına Docker runner'ını geçirir. Model ayarlarını `.env` dosyasında gir. |

Kod üretimi tek model çağrısında birkaç dakika sürebildiği için
`.env.example`'daki `PROVIDER_TIMEOUT_SEC=600` ve
`RUN_TIMEOUT_SEC=1800` değerlerini düşürme.

API `8000`, preview `8001`, frontend geliştirme sunucusu `5173`
portundadır. `CORS_ORIGINS` birden fazla adres alıyorsa virgülle ayrılır.
Göreli `DATA_DIR` ve SQLite yolu repo köküne göre çözülür. Üretimde
preview origin'i platform çerezlerinin kapsamı dışında bir hostname kullanır.

## Compose ve yerel veri

```sh
docker compose up --build
```

Compose API, worker ve preview için aynı backend imajını ve veri volume'ünü
kullanır. Compose yalnız fake modda çalışır. Worker'a Docker soketi
bağlanmadığından real/fixture modunda worker host'ta çalışmalı.

Host servislerini durdurduktan sonra yerel veriyi temizlemek için
`./scripts/reset-data.sh` çalıştır. Betik `DATA_DIR` ve SQLite yolunu
gösterir ve onay ister. `--yes` onayı otomasyon için atlar.

## Testler ve sorun giderme

```sh
(cd backend && . .venv/bin/activate && pytest -q)
(cd backend && . .venv/bin/activate && pytest -q -s tests/test_scenario_e.py)
./scripts/scenario_f.sh
```

`GET /health` yanıtında Docker daemon'ı kapalıysa veya runner imajı
yoksa `isolation_available: false` görülür. Docker'ı başlat, ardından
`./infra/runner/build.sh` çalıştır. İzolasyon kontrolü 30 saniye
önbelleğe alınır. Frozen v1 health şeması `fake` ve `real` kabul ettiği için
fixture oturumunda health `real`, run `recorded` döner.

Senaryo F, imaja alınmış npm önbelleğiyle `npm ci --offline` ve build'i
ağsız Docker sandbox'ında çalıştırır. Docker kapalıysa `SKIP` döner.

## Klasör sahipliği

| Sahip | Kapsam |
| --- | --- |
| Kişi 1 | `frontend/**`, `docs/demo/**` |
| Kişi 2 | `backend/app/**`, `backend/tests/**`, `backend/requirements.txt`, `backend/pytest.ini`, `backend/Dockerfile`, `backend/.dockerignore`, `infra/**`, `scripts/**`, `docs/backend-acceptance.md`, `contracts/**`, `README.md`, `.env.example`, `.gitignore`, `compose.yaml` |
| Kişi 3 | `backend/agents/**`, `runner/**`, `templates/react-app/**`, `docs/agents.md` |

- [API sözleşmesi](contracts/api.md)
- [Pipeline arayüzü](contracts/engine.md)
- [Backend kabul kontrolü](docs/backend-acceptance.md)

Demo: main üzerindeki `demo-day1` etiketi

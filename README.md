# DevLoop

DevLoop, web uygulaması sürümleri üretmek, sürümleri karşılaştırmak ve build
çıktılarını ayrı bir origin'de önizlemek için kullanılan bir çalışma alanıdır.

## Önkoşullar

- Python 3.11 veya üzeri, Git ve curl
- Frontend veya kaynak projeler için Node.js 20.19+ (20.x) ya da 22.12+
- Fixture ve real modları için çalışan Docker ve Buildx

[Docker Desktop kurulumu](https://docs.docker.com/get-docker/) ·
[Docker Engine kurulumu](https://docs.docker.com/engine/install/)

## Temiz kurulum ve fixture demo

Repo kökünde:

```sh
cp .env.example .env
./infra/runner/build.sh
PIPELINE_MODE=fixture ./scripts/dev.sh
```

`scripts/dev.sh` ilk çalıştırmada backend sanal ortamını ve veri dizinini
hazırlar. API, worker ve preview loglarını ayrı öneklerle gösterir.
`Ctrl+C` üçünü kapatır.

Başka bir terminalde:

```sh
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

## Çalışma modları

| Mod | Kullanım |
| --- | --- |
| `fake` | Varsayılan mod. API ve arayüz akışını Docker gerektirmeden denemek için sabit mock sürüm üretir. |
| `fixture` | Gözden geçirilmiş etkinlik projesini Docker'da derler. Run ve rapor `recorded`, dinamik testler ve sürüm `not_run` olarak kaydedilir. Model çağrısı yapılmaz. |
| `real` | `agents.pipeline.run_pipeline` giriş noktasına Docker runner'ını geçirir. Model ayarlarını `.env` dosyasında gir. |

Bir gerçek run 5–10 dk sürebilir. Kod üretimi tek model çağrısında birkaç
dakika sürebildiği için `.env.example`'daki `PROVIDER_TIMEOUT_SEC=300` ve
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
Kişi 3 şablonu bitirince runner imajı yeniden build edilecek.

## Klasör sahipliği

| Sahip | Kapsam |
| --- | --- |
| Kişi 1 | `frontend/**`, `docs/demo/**` |
| Kişi 2 | `backend/app/**`, `backend/tests/**`, `backend/requirements.txt`, `backend/pytest.ini`, `backend/Dockerfile`, `backend/.dockerignore`, `infra/**`, `scripts/**`, `docs/backend-acceptance.md`, `contracts/**`, `README.md`, `.env.example`, `.gitignore`, `compose.yaml` |
| Kişi 3 | `backend/agents/**`, `runner/**`, `templates/react-app/**`, `docs/agents.md` |

- [API sözleşmesi](contracts/api.md)
- [Pipeline arayüzü](contracts/engine.md)
- [Backend kabul kontrolü](docs/backend-acceptance.md)

Demo commit: 3794fdadbe772fd5a94614c8e904a6531bdb2293

# DevLoop

DevLoop, metin ve isteğe bağlı bir referans görselinden web uygulaması sürümleri
üretmek, test sonuçlarını incelemek ve önceki sürümler üzerinden ilerlemek için
tasarlanan bir çalışma alanıdır.

## Klasör sahipliği

| Sahip | Kapsam |
| --- | --- |
| Kişi 1 | `frontend/**`, `docs/demo/**` |
| Kişi 2 | `backend/app/**`, `backend/tests/**`, `backend/requirements.txt`, `backend/pytest.ini`, `infra/**`, `contracts/**`, `README.md`, `.env.example`, `.gitignore`, `compose.yaml` |
| Kişi 3 | `backend/agents/**`, `runner/**`, `templates/react-app/**`, `docs/agents.md` |

## Yerel çalıştırma

Python 3.11 veya üzeri gerekir. Ayarları özelleştirmek için repo kökünde
`.env.example` dosyasını `.env` olarak kopyalayabilirsin. Göreli SQLite dosya
yolu ve `DATA_DIR` repo köküne göre çözülür. Birden fazla CORS origin'i
`CORS_ORIGINS` içine virgülle ayrılarak yazılır.

```sh
cd backend
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
pytest -q
uvicorn app.main:app --port 8000
```

Sunucu çalışırken başka bir terminalden:

```sh
curl --fail http://localhost:8000/health
```

## Worker

API çalışırken ayrı bir terminalde:

```sh
cd backend
. .venv/bin/activate
python -m app.worker
```

API ve worker aynı `DATABASE_URL` ve `DATA_DIR` ayarlarını kullanır.
Worker, başlangıçta aktif kalan run'ları `interrupted` olarak kapatır. Yerel
çalıştırmada veritabanı başına bir worker başlatılır.

`PIPELINE_MODE=fake` varsayılan olarak mock pipeline'ı çalıştırır. Worker
`PIPELINE_MODE=real` isteklerini `agents.pipeline.run_pipeline` giriş
noktasına Docker runner'ıyla iletir. Pipeline izolasyon kullanılabilirliğine
göre dinamik testlere karar verir. Worker çalışma süresi
`RUN_TIMEOUT_SEC` ile yapılandırılır.

## Runner imajı

macOS ve Windows'ta Docker Desktop, Linux'ta Docker Engine ve Buildx kurup
Docker daemon'ını başlat. [Docker Desktop kurulumu](https://docs.docker.com/desktop/setup/install/) ·
[Docker Engine kurulumu](https://docs.docker.com/engine/install/)

Repo kökünden:

```sh
./infra/runner/build.sh
```

İmaj `devloop-runner:dev` etiketiyle yerel Docker'a kaydedilir. Pipeline,
container'da UID 10001'in yazabildiği bir çalışma dizini verir. Şablon boşken
imaj geçici React/Vite paketlerini kullanır. Kişi 3 şablonu bitirince imaj
yeniden build edilecek.

## Önizleme

API ve worker ile aynı `DATABASE_URL` ve `DATA_DIR` değerlerini kullanarak
üçüncü bir terminalde:

```sh
cd backend
. .venv/bin/activate
uvicorn app.preview_main:app --port 8001
```

`PREVIEW_ORIGIN` ayrı önizleme servisini, `CORS_ORIGINS` iframe'e izin
verilen frontend origin'lerini belirtir. Platform çerezlerinin kapsamından
ayırmak için üretimde önizlemeyi ayrı bir hostname'de çalıştır.

- [API sözleşmesi](contracts/api.md)
- [Pipeline arayüzü](contracts/engine.md)
- [Entegrasyon örnekleri](contracts/fixtures/)

# Pipeline arayüzü

Python tipleri [backend/app/engine/contract.py](../backend/app/engine/contract.py)
dosyasındadır. Kişi 3 DB'ye dokunmaz. Kalıcı veri ve run durumuyla ilgili
işlemleri yalnızca backend'in sağladığı `Ports` üzerinden yapar. Backend,
`runner` bağımlılığını pipeline'a verir.

## Çağrı ve veri tipleri

```python
def run_pipeline(ctx: RunContext, ports: Ports, runner: Any) -> RunOutcome: ...
```

Pipeline nesnesi bu imzada bir metot sunar.

| Dataclass | Alanlar |
| --- | --- |
| `RunContext` | `run_id: str`, `project_id: str`, `prompt: str`, `image_path: str \| None`, `base_version: VersionSnapshot \| None`, `model_id: str \| None` |
| `VersionSnapshot` | `id: str`, `number: int`, `files: dict[str, str]`, `plan: dict \| None` |
| `VersionRef` | `id: str`, `number: int` |
| `RunOutcome` | `status: str`, `latest_version_id: str \| None`, `last_successful_version_id: str \| None`, `error: dict \| None` |

`image_path` referans yoksa `None` olur. `files` eşlemesinin anahtarları
sürüme göreli dosya yolları, değerleri UTF-8 metindir. `plan` varsa
DesignSpec nesnesidir. Kimlikler, durumlar, hata kodları ve Report/DesignSpec
şekilleri [api.md](api.md) ile aynıdır.

## Ports protokolü

```python
class Ports(Protocol):
    def emit(
        self, status: str, round: int, message: str, version_id: str | None = None
    ) -> None: ...
    def save_version(
        self, files: dict[str, str], plan: dict, summary: str, base_version_id: str | None
    ) -> VersionRef: ...
    def save_report(
        self, version_id: str, report: dict, artifacts: list[tuple[str, bytes, str]]
    ) -> None: ...
    def set_version_status(self, version_id: str, status: str) -> None: ...
    def is_cancelled(self) -> bool: ...
    def get_version(self, version_id: str) -> VersionSnapshot: ...
```

- `emit` bir ilerleme olayı kaydeder. Backend `seq` ve `timestamp` alanlarını
  atar ve ilk `queued` olayını üretir. Kuyruk ve ilk üretim turu 0'dır.
  Düzeltme turları 1–3 aralığındadır.
- `save_version` dosyaları ve planı kaydeder, sürüm kimliği ile proje içi
  sayıyı döndürür. Düzeltme turunda temel sürüm, düzeltilen sürümdür.
- `save_report` Report ve artifact baytlarını kaydeder. Artifact üçlüsü
  `(filename, content_bytes, kind)` biçimindedir. Port, report'taki
  artifact kimliğini ilgili `path` dosya adı üzerinden eşler ve
  `evidence_ids` referanslarını korur.
- `set_version_status` kayıtlı sürümün durumunu günceller.
- `is_cancelled` adım sınırlarında kontrol edilir. İptalde pipeline
  `cancelled` sonucu ile o ana kadar kaydettiği sürüm kimliklerini döndürür.
- `get_version` backend'den kaynak dosyalar ve plan içeren sürüm görüntüsünü
  alır.

`RunOutcome.status` terminal durumdur. `error` varsa
`{"code":"BUILD_FAILED","message":"Build failed."}` biçimindedir.
`last_successful_version_id` yalnızca run içindeki bir `passed` sürümü
gösterir. `DbPorts` terminal olayı bekletir. Worker sonucu ve terminal
olayı tek transaction'da kaydeder. Pipeline iptal gibi erken çıkışta
terminal olay bırakmadıysa worker `RunOutcome` durumundan bir olay üretir.

`PIPELINE_MODE=fake` API'de `mode: "mock"` olarak temsil edilir.
`FakePipeline` sabit üç React dosyası kaydeder, ilerleme adımları arasında
0,5 saniye bekler ve iptal durumunu kontrol eder. Sürüm, build ve kontroller
`not_run` olarak işaretlenir. Raporun `findings` alanı `MOCK MODE` içerir.

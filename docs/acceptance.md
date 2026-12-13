# DevLoop kabul kaydı

13 Aralık 2026 · Frontend `982bb95` · Backend `c2eb56d`.

Chrome ile yerel FastAPI servisine bağlanıldı. Backend kayıtlarında koşu modu
`mock`. Proje `eadf58d1-56be-4664-9e29-0c9fedc3726d`, run
`6cc7cba3-9c19-48c4-8d68-612819796186`. Yeni proje formundan örnek görev
isteği gönderildi (HTTP 202), ilk SSE olayı görüldü. Sayfa yenilenince aktif
koşu yeniden açıldı. İptal sonrası hem arayüz hem API `cancelled` gösterdi.
Backend'in proje, run oluşturma ve SSE testlerinden 26'sı geçti.

| Senaryo | Durum | Kapsam |
| --- | --- | --- |
| A metin | not_run | İstek teslim edildi. Gerçek üretim ve iki rotalı görev listesi doğrulaması bekleniyor. |
| B referans | not_run | Gerçek model ve runner koşusu bekleniyor. |
| C revizyon | not_run | Sürüm listesi isteği HTTP 501 döndü. Gerçek temel sürüm seçilemedi. |
| D düzeltme | not_run | Gerçek test ve düzeltme kanıtı bekleniyor. |
| E kesinti | kısmi | Chrome'da yenileme ve iptal geçti. Tüm sınır ve kesinti durumları tamamlanmadı. |
| F ZIP | not_run | Backend dalında export ucu yer tutucu. |

Gerçek üretim, sürüm ve ZIP uçları sunulduğunda A–F koşuları ekipçe tekrarlanmalı.

## Güncel backend ile sürüm ve ZIP kontrolü

Frontend `d918737`, backend `d4db3d9`. Chrome gerçek HTTP API, worker, SSE ve ayrı önizleme servisine bağlandı. Pipeline ayarı `fake`, rapor modu `mock`.
Önceki 501 bulgusu bu backend sürümünde tekrar görülmedi.

- Proje: `761206c5-46c4-46fc-a016-6c670762b7c9`.
- İlk run: `d0945bca-d661-4686-9ddf-b9e1b6ac072a`. v1: `a3fe400d-40d5-4a8a-9e5e-f71a04da3389`.
- Revizyon run: `3b5d09ed-7818-459c-a5bc-7462e3ad2a01`. v2: `3bc455c7-f8f5-46c5-94d7-30f44473f3fb`.
- Tarayıcıda v1 kaynak kodu ve raporu açıldı. İki sürümün önizlemesi iframe içinde görüntülendi. v2 diff yanıtı v1'i temel sürüm olarak gösterdi. Sabit üretici aynı kaynakları döndürdüğü için değişiklik listesi boştu.
- Seçili v2 ZIP'i tarayıcıdan indirildi. Arşivdeki sürüm, proje, temel sürüm ve doğrulama durumu eşleşti. Arşivde lock dosyası yoktu. Temiz kurulum ve gerçek üretim kabulü açık.
- Model ve uygulama testleri çalıştırılmadı. Rapor ve ZIP doğrulama durumu `not_run`. Bu kontrol A, C veya F için tam geçiş anlamına gelmez.

[Chrome ekran görüntüsü](demo/api-mock-v2.png)

## Tünel üzerinden fixture revizyonu

Chrome üzerinde yerel frontend ile proje `ab821ded-f47b-4bd0-a46b-fe87c6aecbb5` test edildi.
v1 run `52111a70-d04a-41b1-b6ad-39dae16d3065`, v2 run `22cf3447-7b22-47eb-b016-1130e6a34a53`.
Her iki koşu completed, mod recorded. Panelde olay sırası queued → planning → testing → completed.
v1 önizlemesinde rozet yoktu. “Kartlara tarih rozeti ekle” isteğinden sonra v2 kartlarında 18, 20 ve 22 Aralık rozetleri göründü.
Diff yalnızca src/dateBadge.ts dosyasında false → true gösterdi. İndirilen ZIP'in sürüm kimliği
`12987eb7-e888-4f93-b21b-d229231d2347`, temel sürümü `55b9f067-46e3-4323-8d19-bdc8302c2e6f`.
Sürüm doğrulama durumu not_run. Bu kayıt fixture entegrasyonuna aittir.

[Chrome'da v2 rozetleri](demo/tunnel-fixture-v2.png)

## Gerçek koşular için sunum kabul şablonu

Her koşu için aşağıdaki bloğu kopyalayın. Hazırlık, prova ve canlı koşu ayrı kayıt olmalıdır. Durumu yalnızca ilgili kanıtı kontrol ettikten sonra güncelleyin.

| Alan | Doldurulacak değer |
| --- | --- |
| Senaryo / sorumlu / tarih | A, B, C, D, E veya F · kişi · saat ve saat dilimi |
| Gösterim | Sunum öncesi gerçek koşu / prova / canlı revizyon |
| Ortam | Frontend, backend ve AI commit'leri · model_id · run.mode |
| Girdi | Tam prompt · referans dosyası (B: docs/demo/reference-dark.png) |
| Kimlikler | project_id · run_id · base_version_id · version_id |
| İlerleme | Başlangıç / bitiş · geçen süre · düzeltme turu sayısı |
| Koşu / sürüm / build | Üç durum ayrı ayrı; hata varsa code + message |
| Gereksinim kanıtı | R kimliği · beklenen · gözlenen · passed / failed / not_run / review_required · ekran/log bağlantısı |
| Sayımlar | passed: … / failed: … / not_run: … / review_required: … |
| Revizyon ve ZIP | Önce/sonra davranışı · değişen dosyalar · indirilen ZIP adı ve sürüm kimliği · temiz build sonucu |
| Kabul kararı | Sonuç · açık bulgular · yeniden kontrol edecek kişi |

Sunumdan önce doldurulacaklar: A ve B'nin hazır gerçek sürümleri, C'nin kullanılacak temel sürümü ve yedek prova kaydı. Sunum sırasında canlı C için yeni bir blok açın.

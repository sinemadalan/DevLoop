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

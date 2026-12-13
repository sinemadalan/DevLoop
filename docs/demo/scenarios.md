# DevLoop demo akışı

| Örnek | İstek | Kontrol |
| --- | --- | --- |
| Görev listesi | İki sayfalı görev listesi yap. Görev ekleyeyim, tamamlayayım ve tamamlananları filtreleyeyim. | Yeni görev iki görünümde aynı durumda kalır. |
| Etkinlik keşfi | Referanstaki koyu temayla keşif, detay ve favoriler ekranlarını oluştur. Kategori filtresi ve mobilde tek sütun olsun. | Detay, filtre ve favori davranışını iki ekran genişliğinde dene. |
| Ürün kataloğu | Ürün listesi ve detay sayfası yap. Ada göre arama ekle. | Eşleşen ürünü aç, ardından sonuçsuz aramayı kontrol et. |

## Kabul kaydı

| Senaryo | Sorumlu | Gerçek koşuda doğrulanacak davranış | Durum |
| --- | --- | --- | --- |
| A | Kişi 1 | Görev ekle, tamamla, filtrele. İki rotayı, kaynakları ve gerçek test raporunu aç. | not_run |
| B | Kişi 3 | Referansla etkinlik keşfi oluştur. Mobil ve masaüstü kanıtlarını kaydet. | not_run |
| C | Kişi 1 | B sürümünden “Kartlara tarih rozeti ekle” revizyonu başlat. Eski sürümü tekrar aç. Yeni rozeti, temel sürüm kimliğini, farkı ve favori/filtre regresyonunu doğrula. | not_run |
| D | Kişi 3 | Mobil hatayı ve düzeltmeden sonraki test sonucunu karşılaştır. | not_run |
| E | Kişi 2 | Geçersiz girdi, iptal, tekrar gönderim ve yenilemeden kurtarmayı kontrol et. | not_run |
| F | Kişi 2 | Seçili sürümün ZIP dosyasını indirip temiz ortamda derle. | not_run |

Her gerçek koşuda commit, run ve sürüm kimliklerini, modu, sonucu ve ekran/log kanıtını kaydet.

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

## Sunum sırası

**Sunumdan önce (Kişi 1, 2 ve 3):** Gerçek model ve runner ile A ve B projelerini hazırlayın. B için [Gece Atlası referansını](reference-dark.png) yükleyin. İstek: “Koyu temalı etkinlik keşfi oluştur. Keşif, detay ve favoriler ekranları, kategori filtresi ve mobilde tek sütun olsun. Tasarımda referansı kullan.” B'nin rozet içermeyen, önizlemesi açılan temel sürümünü seçin. Model koşularına 5–10 dakika ve yeniden deneme payı bırakın. Proje, run, sürüm, test sonucu, screenshot ve ZIP bilgilerini [kabul kaydına](../acceptance.md) yazın. Sunumdan önce aynı sürümle yedek revizyonu da prova edip kimliğini kaydedin.

| Sıra | Gösterim |
| --- | --- |
| 1 | Hazır A projesini açın. Görev ekleme, tamamlama ve filtreyi gösterin. Kaynak dosyasını ve ilgili testin gerçek sonucunu açın. |
| 2 | Hazır B projesinde referans ile gerçek önizlemeyi karşılaştırın. Detayı açın, filtreyi ve favoriyi deneyin, mobil genişliğe geçin. Koşunun modunu ve kimliğini gösterin. |
| 3 | **Tek canlı istek:** B'nin kaydedilmiş temel sürümünü seçin. “Kartlara tarih rozeti ekle; mevcut filtre ve favori davranışını koru.” isteğini gönderin. |
| 4 | Canlı koşu sürerken planlama/kodlama/test olaylarını ve geçen süreyi gösterin. Bekleme sırasında hazır B'nin raporunu, beklenen/gözlenen sonuçlarını ve kanıtını anlatın. |
| 5 | Yeni sürümün önizlemesi hazır olunca tarih rozetini gösterin. Eski sürümde rozet olmadığını, diff'i ve regresyon sonuçlarını kontrol edin. Seçili sürümün ZIP'ini indirin. |
| 6 | Canlı koşu yetişmezse veya hata verirse durumu ve hata kodunu gösterin. Önceden hazırlanan revizyonu açıkça “prova koşusu” olarak tanıtıp gösterime oradan devam edin. Gerçek, fixture ve mock kanıtlarını ayrı kaydedin. |

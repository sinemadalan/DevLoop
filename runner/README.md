# DevLoop Runner

`backend.agents.runner.run_checks`, dondurulmuş `Sandbox` protokolüyle tek
container çağrısı yapar. TypeScript kontrolü, Vite derlemesi ve Playwright
kontrolleri aynı çağrıda çalışır. Model kaynağı çalışma alanına yazılır ve komut
olarak yalnızca `node driver/run.mjs` kullanılır. Sandbox yoksa sonuç `not_run` olur.

## Runner imajı

İmaj, `templates/react-app/package.json` ve lock dosyasını kullanarak uygulama
paketlerini `/opt/template/node_modules` altına kurar. Driver Playwright'ı
`/opt/runner/node_modules` veya `/opt/template/node_modules` altında arar. İlk yol
için bu dizindeki runner manifesti ve lock dosyasıyla `npm ci` çalıştırılabilir.
İkinci yol, backend imajının `@playwright/test` üzerinden kurduğu Playwright'ı
kullanır. Playwright 1.66.0 ile eşleşen Chromium ve sistem bağımlılıkları imaj
hazırlanırken kurulur. Chromium sandbox'ı ve non-root kullanıcı, Kişi 2'nin
imaj ve container yapılandırmasının parçasıdır. Container çalışma sırasında
internete çıkmaz.

Driver, `/work/project` kaynaklarını container içindeki geçici bir dizine alır.
`node_modules` bağlantısını bu geçici dizinde kurar. `dist` ve kanıtlar
`/work/output/` altında döner. Python sonucu `RunnerResult` olarak okur. Çağıran
taraf çalışma dizinini `save_build` ve `save_report` tamamlanana kadar tutar.

## Çalıştırılabilir test planı

Bir kontrolün `actions` dizisi, elle yazılmış JavaScript yerine şu işlemleri
tanımlar. `viewport` alanı `mobile` (390×844) veya `desktop` (1440×900) alır.
`open` için rotayı `/discover` veya `#/discover` biçiminde ver.

| İşlem | Alanlar |
| --- | --- |
| `open`, `reload` | `route` yalnızca `open` için |
| `click`, `visible`, `focus`, `no_overlap` | `selector` |
| `fill`, `select`, `text`, `count`, `columns` | `selector`, `value` |
| `role` | `role`, `name` |
| `press` | `key` |
| `no_overflow` | Ek alan gerektirmez |

Tarayıcı iddiası içermeyen plan `not_run`, `visual_review` yöntemi ise ekran
görüntüsüyle `review_required` döner. Runner, varsayılan mobil ve masaüstü
görüntülerine ek olarak kontrol başına ekran görüntüsü ve gözlem logu üretir.
[Etkinlik keşfi test planı](fixtures/event-discovery.json), ajan testleri altındaki
sabit etkinlik uygulamasıyla eşleşir.

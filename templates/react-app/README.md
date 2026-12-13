# DevLoop React Şablonu

React, TypeScript ve Vite ile üretilen DevLoop uygulamalarının başlangıç projesi.

## Çalıştırma

Node.js için `package.json` içindeki `engines.node` aralığını kullan.

```sh
npm ci
npm run dev
```

Tür denetimi ve üretim derlemesi:

```sh
npm run typecheck
npm run build
```

Derleme çıktısı `dist/` dizinine yazılır. Vite `base: './'` ayarı, çıktıdaki
dosyaların `/v/<sürüm-kimliği>/` gibi bir önizleme yolundan yüklenmesini sağlar.
Uygulama kodunda `public/assets/` içindeki bir dosyaya dinamik URL ile erişmek
için `import.meta.env.BASE_URL` önekini kullan.

## Dosya yapısı

- `src/main.tsx` React giriş noktası, `src/App.tsx` uygulama köküdür.
- `src/pages/` sayfalar, `src/components/` ortak bileşenler içindir.
- `src/styles/` stiller, `src/sample-data/` yerel örnek veriler içindir.
- `public/assets/` doğrudan sunulan statik varlıklar içindir.

Kod üretimi `package.json`, `package-lock.json`, `index.html`, `vite.config.ts`,
`tsconfig.json` ve `README.md` dosyalarını şablondan alır. Model `src/` altındaki
uygulama dosyalarını ve `public/assets/` altındaki metin varlıklarını üretebilir.
İlk kod çıktısı `src/main.tsx` giriş noktasını içerir. Model çıktısındaki sabit
dosya değişiklikleri reddedilir ve `.gitkeep` dosyaları sürüm kaynaklarına eklenmez.

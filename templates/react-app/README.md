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

`package.json`, `package-lock.json`, `vite.config.ts` ve `tsconfig.json` şablonun
sabit dosyalarıdır. Üretim ve revizyon sırasında bu dosyaları şablondan al.
Model çıktısı uygulama kaynaklarını ve varlıklarını tanımlar. Paketleri ve npm
komutlarını şablondaki tanımlar sağlar. Boş dizinleri izlemek için kullanılan
`.gitkeep` dosyalarını sürüm kaynaklarına dahil etme.

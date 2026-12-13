import { defineConfig } from 'vite';

const previewBase = process.env.DEVLOOP_PREVIEW_BASE;

export default defineConfig({
  base: './',
  plugins: previewBase ? [{
    name: 'devloop-preview-base',
    transformIndexHtml: {
      order: 'post',
      handler: () => [{
        tag: 'base',
        attrs: { href: previewBase },
        injectTo: 'head-prepend',
      }],
    },
  }] : [],
});

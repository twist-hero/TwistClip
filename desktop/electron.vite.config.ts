/**
 * electron-vite build configuration.
 *
 * Three bundles, three trust levels:
 *   main     — Node + Electron, full privilege
 *   preload  — isolated bridge, runs in a sandboxed renderer
 *   renderer — no Node, no Electron, plain web code
 *
 * `sourcemap: false` for the shipped build is deliberate: the 2.5.1 review showed
 * what shipping populated source maps costs, and this product's renderer holds
 * no secret the user would benefit from reading in a debugger.
 */
import { defineConfig, externalizeDepsPlugin } from 'electron-vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { resolve } from 'node:path';

export default defineConfig({
  main: {
    plugins: [externalizeDepsPlugin()],
    build: {
      sourcemap: false,
      rollupOptions: {
        input: { index: resolve('src/main/index.ts') },
        output: { format: 'es' },
      },
    },
    resolve: {
      alias: { '@shared': resolve('src/shared') },
    },
  },
  preload: {
    plugins: [externalizeDepsPlugin()],
    build: {
      sourcemap: false,
      rollupOptions: {
        input: { index: resolve('src/preload/index.ts') },
        // A sandboxed preload cannot use ESM; CommonJS is the only loadable format.
        output: { format: 'cjs', entryFileNames: '[name].cjs' },
      },
    },
    resolve: {
      alias: { '@shared': resolve('src/shared') },
    },
  },
  renderer: {
    root: resolve('src/renderer'),
    plugins: [react(), tailwindcss()],
    resolve: {
      alias: {
        '@': resolve('src/renderer/src'),
        '@shared': resolve('src/shared'),
      },
    },
    build: {
      sourcemap: false,
      rollupOptions: {
        input: { index: resolve('src/renderer/index.html') },
        output: {
          manualChunks: {
            react: ['react', 'react-dom'],
          },
        },
      },
    },
    server: { port: 5273, strictPort: true },
  },
});

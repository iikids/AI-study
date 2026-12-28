import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import fs from 'fs';
import path from 'path';

const MIME_BY_EXT: Record<string, string> = {
  '.json': 'application/json; charset=utf-8',
  '.mp3': 'audio/mpeg',
  '.mp4': 'video/mp4',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.svg': 'image/svg+xml',
  '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
};

function serveV5SamplesPlugin(): Plugin {
  const sharedSamplesDir = path.resolve(__dirname, '../../packages/shared-specs/v5/samples');
  const sharedSamplesV53Dir = path.resolve(__dirname, '../../packages/shared-specs/v5/samples_v5_3');
  const publicSamplesDir = path.resolve(__dirname, 'public/v5-samples');

  const serveFromDirs = (
    dirs: string[],
    req: { url?: string; headers: Record<string, string | string[] | undefined> },
    res: {
      statusCode: number;
      setHeader: (name: string, val: string) => void;
      end: (body?: string) => void;
    },
    next: () => void,
  ) => {
    const rawUrl = (req.url || '/').split('?')[0];
    let relPath = '';
    try {
      relPath = decodeURIComponent(rawUrl).replace(/^\/+/, '');
    } catch {
      res.statusCode = 400;
      res.end('Bad Request');
      return;
    }
    if (!relPath || relPath.includes('..') || path.isAbsolute(relPath)) {
      next();
      return;
    }

    let filePath: string | null = null;
    for (const baseDir of dirs) {
      const candidate = path.resolve(baseDir, relPath);
      if (
        candidate.startsWith(baseDir + path.sep) &&
        fs.existsSync(candidate) &&
        fs.statSync(candidate).isFile()
      ) {
        filePath = candidate;
        break;
      }
    }

    if (!filePath) {
      next();
      return;
    }

    const stat = fs.statSync(filePath);
    const ext = path.extname(filePath).toLowerCase();
    const contentType = MIME_BY_EXT[ext] || 'application/octet-stream';
    const rangeHeader = req.headers.range;
    const range = Array.isArray(rangeHeader) ? rangeHeader[0] : rangeHeader;

    res.setHeader('Content-Type', contentType);
    res.setHeader('Accept-Ranges', 'bytes');
    res.setHeader('Cache-Control', 'no-cache');

    if (range && range.startsWith('bytes=')) {
      const [startStr, endStr] = range.replace(/^bytes=/, '').split('-');
      const start = Number.parseInt(startStr, 10);
      const end = endStr ? Number.parseInt(endStr, 10) : stat.size - 1;
      if (
        Number.isNaN(start) ||
        Number.isNaN(end) ||
        start < 0 ||
        end >= stat.size ||
        start > end
      ) {
        res.statusCode = 416;
        res.setHeader('Content-Range', `bytes */${stat.size}`);
        res.end();
        return;
      }
      res.statusCode = 206;
      res.setHeader('Content-Range', `bytes ${start}-${end}/${stat.size}`);
      res.setHeader('Content-Length', String(end - start + 1));
      fs.createReadStream(filePath, { start, end }).pipe(res as unknown as NodeJS.WritableStream);
      return;
    }

    res.statusCode = 200;
    res.setHeader('Content-Length', String(stat.size));
    fs.createReadStream(filePath).pipe(res as unknown as NodeJS.WritableStream);
  };

  return {
    name: 'serve-v5-samples',
    configureServer(server) {
      server.middlewares.use('/v5-samples-3', (req, res, next) => {
        serveFromDirs([sharedSamplesV53Dir], req, res, next);
      });
      server.middlewares.use('/v5-samples-v5-3', (req, res, next) => {
        serveFromDirs([sharedSamplesV53Dir], req, res, next);
      });
      server.middlewares.use('/v5-samples/samples_v5_3', (req, res, next) => {
        serveFromDirs([sharedSamplesV53Dir], req, res, next);
      });
      server.middlewares.use('/v5-samples', (req, res, next) => {
        serveFromDirs([sharedSamplesDir, publicSamplesDir], req, res, next);
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), serveV5SamplesPlugin()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, 'src'),
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/ws': {
        target: process.env.VITE_PROXY_WS_TARGET || 'ws://127.0.0.1:8000',
        ws: true,
      },
    },
  },
  build: {
    emptyOutDir: true,
    target: 'es2020',
    sourcemap: false,
    cssCodeSplit: true,
    chunkSizeWarningLimit: 600,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('vite/preload-helper') || id.includes('commonjsHelpers')) {
            return 'vendor-react';
          }
          if (!id.includes('node_modules')) return undefined;
          if (/[\\/]node_modules[\\/](@monaco-editor|monaco-editor)[\\/]/.test(id)) {
            return 'vendor-monaco';
          }
          if (/[\\/]node_modules[\\/](echarts|zrender)[\\/]/.test(id)) {
            return 'vendor-echarts';
          }
          if (/[\\/]node_modules[\\/](@xyflow|d3-)/.test(id)) {
            return 'vendor-xyflow';
          }
          if (
            id.includes('katex') ||
            id.includes('react-markdown') ||
            id.includes('remark-') ||
            id.includes('rehype-') ||
            id.includes('micromark') ||
            id.includes('mdast') ||
            id.includes('hast') ||
            id.includes('unified')
          ) {
            return 'vendor-markdown';
          }
          if (
            id.includes('react-dom') ||
            id.includes('react-router') ||
            id.includes('scheduler') ||
            id.includes('zustand') ||
            /[\\/]node_modules[\\/]react[\\/]/.test(id)
          ) {
            return 'vendor-react';
          }
          return undefined;
        },
      },
    },
  },
});

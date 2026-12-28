import fs from 'node:fs';
import path from 'node:path';
import { app, net, protocol, session } from 'electron';
import { APP_HOST, APP_ORIGIN, APP_PROTOCOL } from '../shared/ipc';
import { tryGetOrigin } from '../shared/url';

const MIME_TYPES: Record<string, string> = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.cjs': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.wasm': 'application/wasm',
  '.mp3': 'audio/mpeg',
  '.mp4': 'video/mp4',
  '.txt': 'text/plain; charset=utf-8',
};

/**
 * Must be invoked synchronously before app.whenReady().
 */
export function registerAppSchemePrivileges(): void {
  protocol.registerSchemesAsPrivileged([
    {
      scheme: APP_PROTOCOL,
      privileges: {
        standard: true,
        secure: true,
        supportFetchAPI: true,
        corsEnabled: true,
        stream: true,
      },
    },
  ]);
}

/**
 * Resolves the bundled apps/web/dist directory across packaged and local runs.
 */
export function resolveBundledWebDistDir(): string | null {
  const candidates: string[] = [];

  if (!app.isPackaged && process.env.DESKTOP_WEB_DIST_DIR) {
    candidates.push(path.resolve(process.env.DESKTOP_WEB_DIST_DIR));
  }

  if (app.isPackaged) {
    candidates.push(path.join(process.resourcesPath, 'web-dist'));
  }

  // Unpackaged desktop build: dist/main/protocol.js -> apps/desktop/web-dist or apps/web/dist
  candidates.push(path.resolve(__dirname, '../../web-dist'));
  candidates.push(path.resolve(__dirname, '../../../web/dist'));

  for (const dir of candidates) {
    if (fs.existsSync(path.join(dir, 'index.html'))) {
      return dir;
    }
  }
  return null;
}

function getMimeType(filePath: string): string {
  const ext = path.extname(filePath).toLowerCase();
  return MIME_TYPES[ext] ?? 'application/octet-stream';
}

function isFileInsideDir(rootDir: string, candidatePath: string): boolean {
  const normalizedRoot = path.resolve(rootDir);
  const normalizedCandidate = path.resolve(candidatePath);
  const prefix = normalizedRoot.endsWith(path.sep)
    ? normalizedRoot
    : `${normalizedRoot}${path.sep}`;
  return normalizedCandidate.startsWith(prefix);
}

/**
 * Registers app://local/ handler to serve bundled frontend assets with fast local IO,
 * SPA history fallback, and transparent /api/* proxy fallback to the configured serverUrl.
 */
export function registerBundledProtocol(
  webDistDir: string,
  getServerUrl: () => string,
): void {
  const rootDir = path.resolve(webDistDir);

  protocol.handle(APP_PROTOCOL, async (request) => {
    let parsed: URL;
    try {
      parsed = new URL(request.url);
    } catch {
      return new Response('Bad Request', { status: 400 });
    }

    if (parsed.hostname !== APP_HOST) {
      return new Response('Not Found', { status: 404 });
    }

    // Transparent fallback proxy if bundled renderer sends relative /api/* or /uploads/* requests
    if (
      parsed.pathname.startsWith('/api/') ||
      parsed.pathname.startsWith('/uploads/') ||
      parsed.pathname === '/health'
    ) {
      const targetUrl = `${getServerUrl()}${parsed.pathname}${parsed.search}`;
      const forwardedHeaders = new Headers(request.headers);
      forwardedHeaders.delete('host');
      const init: RequestInit = {
        method: request.method,
        headers: forwardedHeaders,
        redirect: 'follow',
      };
      if (request.method !== 'GET' && request.method !== 'HEAD') {
        init.body = await request.arrayBuffer();
      }
      return net.fetch(targetUrl, init);
    }

    let decodedPath: string;
    try {
      decodedPath = decodeURIComponent(parsed.pathname);
    } catch {
      return new Response('Bad Request', { status: 400 });
    }

    const relativePath = decodedPath === '/' ? 'index.html' : decodedPath.replace(/^\/+/, '');
    const candidatePath = path.resolve(rootDir, relativePath);

    let fileToServe: string | null = null;
    if (isFileInsideDir(rootDir, candidatePath)) {
      try {
        const stat = fs.statSync(candidatePath);
        if (stat.isFile()) {
          fileToServe = candidatePath;
        }
      } catch {
        fileToServe = null;
      }
    }

    // SPA fallback for client-side routes without a static file extension
    if (!fileToServe) {
      const hasStaticExtension = path.extname(relativePath) !== '';
      if (hasStaticExtension) {
        return new Response('Not Found', { status: 404 });
      }
      fileToServe = path.join(rootDir, 'index.html');
    }

    try {
      const body = await fs.promises.readFile(fileToServe);
      const isHtml = path.extname(fileToServe).toLowerCase() === '.html';
      const isHashedAsset = relativePath.startsWith('assets/');

      return new Response(body, {
        status: 200,
        headers: {
          'Content-Type': getMimeType(fileToServe),
          'Cache-Control': isHtml
            ? 'no-cache'
            : isHashedAsset
              ? 'public, max-age=31536000, immutable'
              : 'public, max-age=3600',
        },
      });
    } catch {
      return new Response('Internal Server Error', { status: 500 });
    }
  });
}

/**
 * Permits CORS only when the bundled app://local renderer calls the configured backend serverUrl.
 */
export function setupBundledCorsSupport(getServerUrl: () => string): void {
  const bundledCorsRequestIds = new Set<number>();

  session.defaultSession.webRequest.onBeforeSendHeaders((details, callback) => {
    const serverOrigin = tryGetOrigin(getServerUrl());
    const requestOrigin = tryGetOrigin(details.url);
    if (serverOrigin && requestOrigin === serverOrigin) {
      const originHeader = Object.entries(details.requestHeaders).find(
        ([k]) => k.toLowerCase() === 'origin',
      )?.[1];
      if (originHeader === APP_ORIGIN) {
        bundledCorsRequestIds.add(details.id);
      }
    }
    callback({ requestHeaders: details.requestHeaders });
  });

  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    const isTrackedBundledRequest = bundledCorsRequestIds.delete(details.id);
    const serverOrigin = tryGetOrigin(getServerUrl());
    const requestOrigin = tryGetOrigin(details.url);
    const referrerOrigin = details.referrer ? tryGetOrigin(details.referrer) : null;

    if (
      serverOrigin &&
      requestOrigin === serverOrigin &&
      (isTrackedBundledRequest || referrerOrigin === APP_ORIGIN)
    ) {
      const cleaned: Record<string, string | string[]> = {};
      for (const [key, value] of Object.entries(details.responseHeaders ?? {})) {
        if (!key.toLowerCase().startsWith('access-control-allow-')) {
          cleaned[key] = value;
        }
      }
      cleaned['Access-Control-Allow-Origin'] = [APP_ORIGIN];
      cleaned['Access-Control-Allow-Credentials'] = ['true'];
      cleaned['Access-Control-Allow-Headers'] = [
        'Authorization, Content-Type, X-Requested-With, Accept, Range',
      ];
      cleaned['Access-Control-Allow-Methods'] = [
        'GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS',
      ];
      cleaned['Access-Control-Expose-Headers'] = [
        'Content-Disposition, Content-Length, Content-Range, Accept-Ranges',
      ];
      callback({ responseHeaders: cleaned });
      return;
    }

    callback({ responseHeaders: details.responseHeaders });
  });

  session.defaultSession.webRequest.onErrorOccurred((details) => {
    bundledCorsRequestIds.delete(details.id);
  });
}

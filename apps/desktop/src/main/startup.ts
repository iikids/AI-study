import { APP_ORIGIN, type LoadMode } from '../shared/ipc';

export interface StartupProbeResult {
  reachable: boolean;
  statusCode?: number;
  reason?: string;
}

export type FetchLike = (
  input: string,
  init?: { method?: string; cache?: RequestCache; redirect?: RequestRedirect; signal?: AbortSignal },
) => Promise<{
  ok: boolean;
  status: number;
  headers: { get(name: string): string | null };
  text(): Promise<string>;
}>;

export interface ResolveTargetParams {
  devServerUrl?: string;
  loadMode: LoadMode;
  serverUrl: string;
  hasBundledWeb: boolean;
  offlineHtmlUrl: string;
  probe: (serverUrl: string) => Promise<StartupProbeResult>;
}

export interface ResolvedStartupTarget {
  kind: 'dev' | 'remote' | 'bundled' | 'offline';
  url: string;
}

async function fetchWithHardTimeout(
  fetchFn: FetchLike,
  url: string,
  timeoutMs: number,
): Promise<Awaited<ReturnType<FetchLike>>> {
  const controller = new AbortController();
  let timer: NodeJS.Timeout | null = null;

  const timeoutPromise = new Promise<never>((_resolve, reject) => {
    timer = setTimeout(() => {
      controller.abort();
      reject(new Error('timeout'));
    }, timeoutMs);
  });

  try {
    return await Promise.race([
      fetchFn(url, {
        method: 'GET',
        cache: 'no-store',
        redirect: 'follow',
        signal: controller.signal,
      }),
      timeoutPromise,
    ]);
  } finally {
    if (timer) {
      clearTimeout(timer);
    }
  }
}

/**
 * Performs a fast, hard-bounded reachability check against serverUrl.
 * Rejects HTTP 5xx/502 proxy errors, timeouts, empty responses, and non-app responses
 * so the desktop window never hangs or paints a blank 502 white screen.
 */
export async function probeRemoteServer(
  serverUrl: string,
  fetchFn: FetchLike,
  timeoutMs = 1000,
): Promise<StartupProbeResult> {
  const base = serverUrl.replace(/\/+$/, '');
  const deadline = Date.now() + timeoutMs;

  try {
    const healthRes = await fetchWithHardTimeout(
      fetchFn,
      `${base}/api/v1/health`,
      timeoutMs,
    );

    if (healthRes.ok) {
      const ct = (healthRes.headers.get('content-type') || '').toLowerCase();
      if (ct.includes('application/json')) {
        const body = await healthRes.text();
        try {
          const parsed = JSON.parse(body) as Record<string, unknown>;
          if (parsed && typeof parsed === 'object') {
            return { reachable: true, statusCode: healthRes.status };
          }
        } catch {
          return { reachable: false, statusCode: healthRes.status, reason: 'invalid-health-json' };
        }
      }
    }

    // Proxy/gateway/server errors (e.g. Windows proxy 502 Bad Gateway) fail immediately
    if (healthRes.status >= 500 || healthRes.status === 407) {
      return {
        reachable: false,
        statusCode: healthRes.status,
        reason: `http-${healthRes.status}`,
      };
    }

    // If /api/v1/health is absent (e.g. static test server returning 404), check root HTML within remaining budget
    const remainingMs = Math.max(150, deadline - Date.now());
    const rootRes = await fetchWithHardTimeout(fetchFn, `${base}/`, remainingMs);
    if (!rootRes.ok) {
      return {
        reachable: false,
        statusCode: rootRes.status,
        reason: `root-http-${rootRes.status}`,
      };
    }

    const rootCt = (rootRes.headers.get('content-type') || '').toLowerCase();
    const rootBody = await rootRes.text();
    if (rootCt.includes('text/html') && rootBody.trim().length >= 32) {
      return { reachable: true, statusCode: rootRes.status };
    }

    return { reachable: false, statusCode: rootRes.status, reason: 'empty-or-non-html' };
  } catch (err) {
    return {
      reachable: false,
      reason: err instanceof Error ? err.message : 'network-error',
    };
  }
}

/**
 * Decides the startup navigation target without ever leaving the window on a blank white page.
 */
export async function resolveStartupTarget(
  params: ResolveTargetParams,
): Promise<ResolvedStartupTarget> {
  const { devServerUrl, loadMode, serverUrl, hasBundledWeb, offlineHtmlUrl, probe } = params;

  if (devServerUrl) {
    return { kind: 'dev', url: devServerUrl };
  }

  if (loadMode === 'bundled' && hasBundledWeb) {
    return { kind: 'bundled', url: `${APP_ORIGIN}/` };
  }

  const probeResult = await probe(serverUrl);
  if (probeResult.reachable) {
    return { kind: 'remote', url: serverUrl };
  }

  if (loadMode === 'auto' && hasBundledWeb) {
    return { kind: 'bundled', url: `${APP_ORIGIN}/` };
  }

  return { kind: 'offline', url: offlineHtmlUrl };
}

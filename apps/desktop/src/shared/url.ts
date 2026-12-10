export type NormalizedUrlResult =
  | { ok: true; url: string; origin: string }
  | { ok: false; error: string };

const HOST_ONLY_PATTERN =
  /^[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?(?::\d{1,5})?(?:\/[^\s]*)?$/;

const DISALLOWED_SCHEME_PREFIX =
  /^(?:javascript|data|vbscript|file|about|blob|ftp|ws|wss|mailto):/i;

/**
 * Validates and normalizes an institution/cloud server URL.
 * Accepts http:// or https:// URLs (or bare host[:port] normalized to http://).
 * Rejects dangerous protocols, embedded credentials, whitespace, and control chars.
 */
export function normalizeServerUrl(rawInput: string): NormalizedUrlResult {
  if (typeof rawInput !== 'string') {
    return { ok: false, error: 'Server URL must be a string' };
  }

  const trimmed = rawInput.trim();
  if (!trimmed) {
    return { ok: false, error: 'Server URL cannot be empty' };
  }

  if (/[\s\u0000-\u001F\u007F]/.test(trimmed)) {
    return { ok: false, error: 'Server URL contains invalid whitespace or control characters' };
  }

  if (DISALLOWED_SCHEME_PREFIX.test(trimmed)) {
    return { ok: false, error: 'Only http:// and https:// server URLs are allowed' };
  }

  let candidate = trimmed;
  if (/^https?:\/\//i.test(trimmed)) {
    candidate = trimmed;
  } else if (trimmed.includes('://')) {
    return { ok: false, error: 'Only http:// and https:// server URLs are allowed' };
  } else if (HOST_ONLY_PATTERN.test(trimmed)) {
    candidate = `http://${trimmed}`;
  } else {
    return { ok: false, error: 'Only http:// and https:// server URLs are allowed' };
  }

  let parsed: URL;
  try {
    parsed = new URL(candidate);
  } catch {
    return { ok: false, error: 'Malformed server URL' };
  }

  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    return { ok: false, error: 'Only http:// and https:// protocols are supported' };
  }

  if (!parsed.hostname) {
    return { ok: false, error: 'Server URL must include a valid host' };
  }

  if (parsed.username || parsed.password) {
    return { ok: false, error: 'Credentials in server URL are not allowed' };
  }

  // Strip search/hash and trailing slashes for a clean API/app base URL
  const pathname = parsed.pathname.replace(/\/+$/, '');
  const normalized = pathname ? `${parsed.origin}${pathname}` : parsed.origin;

  return {
    ok: true,
    url: normalized,
    origin: parsed.origin,
  };
}

/**
 * Checks whether a target URL belongs to one of the explicitly allowed origins.
 */
export function isAllowedNavigationUrl(
  targetUrl: string,
  allowedOrigins: ReadonlySet<string>,
): boolean {
  const origin = tryGetOrigin(targetUrl);
  if (!origin) {
    return false;
  }
  return allowedOrigins.has(origin);
}

/**
 * Safely returns the normalized URL origin for http:, https:, or standard custom app: URLs.
 */
export function tryGetOrigin(url: string): string | null {
  if (!url || typeof url !== 'string') {
    return null;
  }
  try {
    const parsed = new URL(url);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.origin && parsed.origin !== 'null' ? parsed.origin : null;
    }
    if (parsed.protocol === 'app:' && parsed.host) {
      return `${parsed.protocol}//${parsed.host}`;
    }
    return null;
  } catch {
    return null;
  }
}

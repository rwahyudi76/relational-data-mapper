/**
 * reqtrace — Frontend per-page API call tracing + N+1 detection (React/Next.js).
 *
 * Wraps fetch and XMLHttpRequest to count API calls per page,
 * detect N+1 patterns (same endpoint hit 3+ times), and store traces
 * to localStorage under key "reqtrace:logs".
 *
 * Wire:   import { installReqTrace } from '@/lib/reqtrace';
 *         installReqTrace();  // call once at app startup (layout.tsx or _app.tsx)
 * Remove: delete the installReqTrace() call.
 */

const N1_THRESHOLD = 3;
const STORAGE_KEY = 'reqtrace:logs';
const MAX_LOGS = 500;

interface CallRecord {
  url: string;
  count: number;
}

interface TraceRecord {
  ts: string;
  page: string;
  total_api_calls: number;
  unique_patterns: number;
  duration_ms: number;
  n1_detected: boolean;
  n1_patterns: Array<{ pattern: string; count: number }>;
}

const _pageTraces = new Map<string, CallRecord[]>();
let _installed = false;

function normaliseUrl(url: string): string {
  try {
    const u = new URL(url, typeof window !== 'undefined' ? window.location.origin : 'http://localhost');
    const segments = u.pathname.split('/').map((seg) =>
      /^\d+$/.test(seg) || /^[0-9a-f-]{8,}$/i.test(seg) ? ':id' : seg
    );
    return `${u.origin}${segments.join('/')}`;
  } catch {
    return url;
  }
}

function currentPage(): string {
  if (typeof window === 'undefined') return '/';
  return window.location.pathname + window.location.search;
}

function getPageCalls(): CallRecord[] {
  const page = currentPage();
  if (!_pageTraces.has(page)) {
    _pageTraces.set(page, []);
  }
  return _pageTraces.get(page)!;
}

function recordCall(method: string, url: string): void {
  const pattern = `${method.toUpperCase()} ${normaliseUrl(url)}`;
  const calls = getPageCalls();
  const existing = calls.find((c) => c.url === pattern);
  if (existing) {
    existing.count++;
  } else {
    calls.push({ url: pattern, count: 1 });
  }
}

function flushTrace(page: string, durationMs: number): void {
  const calls = _pageTraces.get(page) || [];
  const totalCalls = calls.reduce((sum, c) => sum + c.count, 0);
  const n1 = calls.filter((c) => c.count >= N1_THRESHOLD);

  const record: TraceRecord = {
    ts: new Date().toISOString(),
    page,
    total_api_calls: totalCalls,
    unique_patterns: calls.length,
    duration_ms: durationMs,
    n1_detected: n1.length > 0,
    n1_patterns: n1.map((c) => ({ pattern: c.url, count: c.count })),
  };

  try {
    const logs: TraceRecord[] = JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]');
    logs.push(record);
    if (logs.length > MAX_LOGS) {
      logs.splice(0, logs.length - MAX_LOGS);
    }
    localStorage.setItem(STORAGE_KEY, JSON.stringify(logs));
  } catch {
    // storage full or unavailable
  }

  if (n1.length > 0) {
    console.warn(
      `[reqtrace] N+1 detected on ${page}:`,
      n1.map((c) => `${c.url} (${c.count}x)`)
    );
  }

  _pageTraces.delete(page);
}

/**
 * Install reqtrace by monkey-patching window.fetch and XMLHttpRequest.
 * Call once at app startup.
 */
export function installReqTrace(): void {
  if (typeof window === 'undefined' || _installed) return;
  _installed = true;

  const originalFetch = window.fetch;

  window.fetch = function reqtraceFetch(
    input: RequestInfo | URL,
    init?: RequestInit
  ): Promise<Response> {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : (input as Request)?.url || '';
    const method = init?.method || 'GET';
    recordCall(method, url);
    return originalFetch.apply(this, [input, init] as [RequestInfo | URL, RequestInit | undefined]);
  };

  // Patch XMLHttpRequest for axios
  const origOpen = XMLHttpRequest.prototype.open;
  const origSend = XMLHttpRequest.prototype.send;

  (XMLHttpRequest.prototype as any).open = function (method: string, url: string | URL, ...args: any[]) {
    (this as any)._reqtrace = { method, url: String(url) };
    return origOpen.apply(this, [method, url, ...args] as any);
  };

  (XMLHttpRequest.prototype as any).send = function (...args: any[]) {
    if ((this as any)._reqtrace) {
      recordCall((this as any)._reqtrace.method, (this as any)._reqtrace.url);
    }
    return origSend.apply(this, args as any);
  };

  // Flush on page navigation (SPA route changes)
  let _currentPage = currentPage();
  let _pageStart = performance.now();

  const observer = new MutationObserver(() => {
    const newPage = currentPage();
    if (newPage !== _currentPage) {
      flushTrace(_currentPage, Math.round(performance.now() - _pageStart));
      _currentPage = newPage;
      _pageStart = performance.now();
    }
  });

  if (document.body) {
    observer.observe(document.body, { childList: true, subtree: true });
  }

  window.addEventListener('beforeunload', () => {
    flushTrace(_currentPage, Math.round(performance.now() - _pageStart));
  });
}

/** Get all stored trace logs. */
export function getReqTraceLogs(): TraceRecord[] {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]');
  } catch {
    return [];
  }
}

/** Clear all stored trace logs. */
export function clearReqTraceLogs(): void {
  localStorage.removeItem(STORAGE_KEY);
}

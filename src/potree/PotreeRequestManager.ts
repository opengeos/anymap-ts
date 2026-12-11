/**
 * Custom RequestManager for potree-core that fixes Potree 1.x and 2.0 loading issues:
 *
 * 1. Strips invalid `content-type: multipart/byteranges` headers sent by potree-core on GET
 *    Range requests (CDNs such as jsDelivr/Cloudflare reject that header with HTTP 400).
 * 2. Transparently supports HTTP servers that ignore Range requests and return HTTP 200
 *    (e.g. `python -m http.server`) by caching and slicing the full buffer once.
 * 3. Preserves URL query parameters across relative octree node fetches.
 * 4. Circuit-breaks repeated permanent HTTP failures so potree-core's Potree 2.0 loader
 *    cannot enter an infinite per-frame retry loop.
 */

export interface PotreeRequestManagerLike {
  fetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response>;
  getUrl(url: string): Promise<string>;
}

export interface ParsedPointCloudUrl {
  baseUrl: string;
  filename: string;
  search: string;
}

const MAX_RETRIES_PER_KEY = 2;

/**
 * Split a point cloud URL into baseUrl, filename, and query string.
 * Supports absolute http(s) URLs and relative paths.
 */
export function parsePointCloudUrl(rawUrl: string): ParsedPointCloudUrl {
  const trimmed = rawUrl.trim();
  if (!trimmed) {
    throw new Error('Point cloud URL cannot be empty.');
  }

  let pathname: string;
  let originPrefix = '';
  let search = '';

  const isAbsolute = /^[a-zA-Z][a-zA-Z\d+\-.]*:\/\//.test(trimmed);
  if (isAbsolute) {
    const parsed = new URL(trimmed);
    originPrefix = parsed.origin;
    pathname = parsed.pathname;
    search = parsed.search;
  } else {
    const qIdx = trimmed.indexOf('?');
    const hashIdx = trimmed.indexOf('#');
    let endPath = trimmed.length;
    if (hashIdx !== -1) endPath = Math.min(endPath, hashIdx);
    if (qIdx !== -1 && qIdx < endPath) {
      search = trimmed.slice(qIdx, endPath);
      endPath = qIdx;
    }
    pathname = trimmed.slice(0, endPath);
  }

  const lastSlash = pathname.lastIndexOf('/');
  const dirPath = lastSlash >= 0 ? pathname.slice(0, lastSlash + 1) : '';
  const filename = lastSlash >= 0 ? pathname.slice(lastSlash + 1) : pathname;

  return {
    baseUrl: `${originPrefix}${dirPath}`,
    filename,
    search,
  };
}

/**
 * Parse a single HTTP byte-range header (`bytes=start-end`).
 */
export function parseByteRangeHeader(rangeValue: string | null): [number, number] | null {
  if (!rangeValue) return null;
  const match = /^bytes=(\d+)-(\d+)$/i.exec(rangeValue.trim());
  if (!match) return null;
  const start = Number(match[1]);
  const end = Number(match[2]);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) {
    return null;
  }
  return [start, end];
}

export class PotreeRequestManager implements PotreeRequestManagerLike {
  private readonly baseUrl: string;
  private readonly search: string;
  private readonly abortController = new AbortController();
  private readonly fullFileCache = new Map<string, Promise<ArrayBuffer>>();
  private readonly failureCounts = new Map<string, number>();
  private readonly permanentFailures = new Set<string>();
  private readonly onErrorCallback?: (message: string) => void;
  private reportedError = false;

  constructor(
    baseUrl: string,
    search = '',
    onError?: (message: string) => void
  ) {
    this.baseUrl = baseUrl;
    this.search = search;
    this.onErrorCallback = onError;
  }

  async getUrl(relativeUrl: string): Promise<string> {
    if (/^[a-zA-Z][a-zA-Z\d+\-.]*:\/\//.test(relativeUrl)) {
      return relativeUrl;
    }
    const cleanRel = relativeUrl.replace(/^\/+/, '');
    return `${this.baseUrl}${cleanRel}${this.search}`;
  }

  async fetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
    if (this.abortController.signal.aborted) {
      throw new DOMException('Request aborted', 'AbortError');
    }

    const urlStr = typeof input === 'string'
      ? input
      : input instanceof URL
        ? input.toString()
        : input.url;

    const headers = new Headers(init?.headers);
    const method = (init?.method ?? 'GET').toUpperCase();

    // Strip invalid `content-type: multipart/byteranges` on GET requests
    // (potree-core's OctreeLoader sets it, causing HTTP 400 on jsDelivr/Cloudflare).
    if (method === 'GET' || method === 'HEAD') {
      headers.delete('content-type');
    }

    const rangeHeader = headers.get('range');
    const byteRange = parseByteRangeHeader(rangeHeader);
    const cacheKey = rangeHeader ? `${urlStr}#${rangeHeader}` : urlStr;

    if (this.permanentFailures.has(cacheKey) || this.permanentFailures.has(urlStr)) {
      throw new Error(`Aborted repeated fetch for failed resource: ${urlStr}`);
    }

    // If a previous Range request revealed this server ignores Range headers,
    // serve directly from the cached full ArrayBuffer.
    if (byteRange && this.fullFileCache.has(urlStr)) {
      const fullBuf = await this.fullFileCache.get(urlStr)!;
      const [start, end] = byteRange;
      return new Response(fullBuf.slice(start, end + 1), {
        status: 206,
        headers: { 'Content-Type': 'application/octet-stream' },
      });
    }

    const cleanInit: RequestInit = {
      ...init,
      headers,
      signal: this.abortController.signal,
    };

    try {
      const response = await globalThis.fetch(urlStr, cleanInit);

      if (!response.ok) {
        const isPermanent = response.status === 400 || response.status === 401 || response.status === 403 || response.status === 404 || response.status === 410;
        this.recordFailure(cacheKey, urlStr, isPermanent, `HTTP ${response.status} ${response.statusText} (${urlStr})`);
        throw new Error(`HTTP ${response.status} ${response.statusText} fetching ${urlStr}`);
      }

      // Server returned HTTP 200 to a Range request: cache the full file and slice.
      if (byteRange && response.status === 200) {
        const fullPromise = response.arrayBuffer();
        this.fullFileCache.set(urlStr, fullPromise);
        const fullBuf = await fullPromise;
        const [start, end] = byteRange;
        return new Response(fullBuf.slice(start, end + 1), {
          status: 206,
          headers: { 'Content-Type': 'application/octet-stream' },
        });
      }

      return response;
    } catch (error) {
      if ((error as Error)?.name === 'AbortError') {
        throw error;
      }
      const msg = error instanceof Error ? error.message : String(error);
      this.recordFailure(cacheKey, urlStr, false, msg);
      throw error;
    }
  }

  private recordFailure(
    cacheKey: string,
    urlStr: string,
    isPermanent: boolean,
    message: string
  ): void {
    const count = (this.failureCounts.get(cacheKey) ?? 0) + 1;
    this.failureCounts.set(cacheKey, count);
    if (isPermanent || count >= MAX_RETRIES_PER_KEY) {
      this.permanentFailures.add(cacheKey);
      if (isPermanent) {
        this.permanentFailures.add(urlStr);
      }
      if (!this.reportedError && this.onErrorCallback) {
        this.reportedError = true;
        this.onErrorCallback(message);
      }
    }
  }

  dispose(): void {
    this.abortController.abort();
    this.fullFileCache.clear();
    this.failureCounts.clear();
    this.permanentFailures.clear();
  }
}

/**
 * Custom RequestManager for potree-core that fixes Potree 1.x and 2.0 loading issues:
 *
 * 1. Strips invalid `content-type: multipart/byteranges` headers sent by potree-core on GET
 *    Range requests (CDNs such as jsDelivr/Cloudflare reject that header with HTTP 400).
 * 2. Coordinates initial Range requests and transparently supports HTTP servers that ignore
 *    Range requests and return HTTP 200 by caching and slicing the full buffer once
 *    (capped at 256 MB).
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
const MAX_FULL_CACHE_BYTES = 256 * 1024 * 1024;
const PERMANENT_URL_STATUSES = new Set([401, 403, 404, 410]);
const PERMANENT_RANGE_STATUSES = new Set([400, 416]);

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
  private totalCachedBytes = 0;
  private readonly rangeSupportKnown = new Set<string>();
  private readonly rangeProbes = new Map<string, Promise<void>>();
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
    // Bind methods so detached callbacks passed into potree-core keep `this`.
    this.getUrl = this.getUrl.bind(this);
    this.fetch = this.fetch.bind(this);
  }

  /**
   * Silent existence check for entry-file detection (does not report UI errors
   * or poison permanentFailures, while still honoring manager abort).
   */
  async probeExists(relativeUrl: string): Promise<boolean> {
    const target = await this.getUrl(relativeUrl);
    for (const method of ['HEAD', 'GET'] as const) {
      try {
        const res = await globalThis.fetch(target, {
          method,
          signal: this.abortController.signal,
        });
        if (method === 'GET') {
          void res.body?.cancel?.().catch(() => {});
        }
        if (res.ok) return true;
        if (method === 'HEAD' && res.status !== 405 && res.status !== 501) {
          return false;
        }
      } catch (err) {
        if ((err as Error)?.name === 'AbortError') throw err;
        if (method === 'GET') return false;
      }
    }
    return false;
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

    const isReq = typeof Request !== 'undefined' && input instanceof Request;
    const callerSignal = init?.signal ?? (isReq ? input.signal : undefined);
    if (callerSignal?.aborted) {
      throw new DOMException('Request aborted', 'AbortError');
    }

    const urlStr = typeof input === 'string'
      ? input
      : input instanceof URL
        ? input.toString()
        : input.url;

    // Preserve Request headers and method when `input` is a Request instance.
    const headers = new Headers(isReq ? input.headers : undefined);
    if (init?.headers) {
      new Headers(init.headers).forEach((value, key) => {
        headers.set(key, value);
      });
    }
    const method = (init?.method ?? (isReq ? input.method : 'GET')).toUpperCase();

    // Strip invalid `content-type: multipart/byteranges` on GET/HEAD requests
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

    // Coordinate the very first Range request for each URL so concurrent node
    // requests do not trigger duplicate full-file downloads on non-Range servers.
    const probeRef: { resolve: (() => void) | null } = { resolve: null };
    if (byteRange) {
      while (this.rangeProbes.has(urlStr)) {
        await this.rangeProbes.get(urlStr);
        if (this.abortController.signal.aborted || callerSignal?.aborted) {
          throw new DOMException('Request aborted', 'AbortError');
        }
      }
      if (this.permanentFailures.has(cacheKey) || this.permanentFailures.has(urlStr)) {
        throw new Error(`Aborted repeated fetch for failed resource: ${urlStr}`);
      }
      if (this.fullFileCache.has(urlStr)) {
        return this.serveFromFullCache(urlStr, byteRange, cacheKey);
      }
      if (!this.rangeSupportKnown.has(urlStr)) {
        const probePromise = new Promise<void>((resolve) => {
          probeRef.resolve = resolve;
        });
        this.rangeProbes.set(urlStr, probePromise);
      }
    }

    const combinedSignal: AbortSignal =
      callerSignal && typeof AbortSignal !== 'undefined' && typeof AbortSignal.any === 'function'
        ? AbortSignal.any([this.abortController.signal, callerSignal])
        : this.abortController.signal;

    const cleanInit: RequestInit = {
      ...(isReq
        ? {
            mode: input.mode,
            credentials: input.credentials,
            cache: input.cache,
            redirect: input.redirect,
            referrer: input.referrer,
            integrity: input.integrity,
          }
        : {}),
      ...init,
      method,
      headers,
      signal: combinedSignal,
    };

    try {
      let response: Response;
      try {
        response = await globalThis.fetch(urlStr, cleanInit);
      } catch (error) {
        if ((error as Error)?.name === 'AbortError') {
          throw error;
        }
        const msg = error instanceof Error ? error.message : String(error);
        this.recordFailure(cacheKey, urlStr, false, false, msg);
        throw error;
      }

      if (!response.ok) {
        const isUrlPermanent = PERMANENT_URL_STATUSES.has(response.status);
        const isRangePermanent =
          PERMANENT_RANGE_STATUSES.has(response.status) ||
          (response.status === 400 && !rangeHeader);
        const msg = `HTTP ${response.status} ${response.statusText} fetching ${urlStr}`;
        this.recordFailure(
          cacheKey,
          urlStr,
          isUrlPermanent || isRangePermanent,
          isUrlPermanent || (!rangeHeader && response.status === 400),
          msg
        );
        throw new Error(msg);
      }

      // Server honored Range (HTTP 206): reset transient failure count and allow parallel fetches.
      if (byteRange && response.status === 206) {
        this.failureCounts.delete(cacheKey);
        this.rangeSupportKnown.add(urlStr);
        return response;
      }

      // Server returned HTTP 200 to a Range request: cache the full file (up to cumulative size cap)
      // and slice the requested byte range.
      if (byteRange && response.status === 200) {
        const declaredLen = Number(response.headers.get('content-length') ?? '0');
        if (
          Number.isFinite(declaredLen) &&
          this.totalCachedBytes + declaredLen > MAX_FULL_CACHE_BYTES
        ) {
          const msg = `Server ignored HTTP Range for ${urlStr} (${declaredLen} bytes exceeds ${MAX_FULL_CACHE_BYTES}-byte fallback limit)`;
          this.recordFailure(cacheKey, urlStr, true, true, msg);
          throw new Error(msg);
        }

        if (!this.fullFileCache.has(urlStr)) {
          const fullPromise = this.readBodyWithLimit(response, urlStr).then((buf) => {
            this.totalCachedBytes += buf.byteLength;
            return buf;
          });
          fullPromise.catch(() => {
            if (this.fullFileCache.get(urlStr) === fullPromise) {
              this.fullFileCache.delete(urlStr);
            }
          });
          this.fullFileCache.set(urlStr, fullPromise);
        } else {
          void response.body?.cancel?.().catch(() => {});
        }

        // Release waiters now that fullFileCache is populated
        if (probeRef.resolve) {
          this.rangeProbes.delete(urlStr);
          probeRef.resolve();
          probeRef.resolve = null;
        }

        const sliced = await this.serveFromFullCache(urlStr, byteRange, cacheKey);
        this.failureCounts.delete(cacheKey);
        return sliced;
      }

      this.failureCounts.delete(cacheKey);
      return response;
    } finally {
      if (probeRef.resolve) {
        this.rangeProbes.delete(urlStr);
        probeRef.resolve();
        probeRef.resolve = null;
      }
    }
  }

  private async readBodyWithLimit(response: Response, urlStr: string): Promise<ArrayBuffer> {
    const remainingBudget = MAX_FULL_CACHE_BYTES - this.totalCachedBytes;
    if (remainingBudget <= 0) {
      void response.body?.cancel?.().catch(() => {});
      throw new Error(
        `Server ignored HTTP Range for ${urlStr} (fallback cache limit ${MAX_FULL_CACHE_BYTES} bytes reached)`
      );
    }
    const reader = response.body?.getReader?.();
    if (!reader) {
      const buf = await response.arrayBuffer();
      if (buf.byteLength > remainingBudget) {
        throw new Error(
          `Server ignored HTTP Range for ${urlStr} (${buf.byteLength} bytes exceeds ${MAX_FULL_CACHE_BYTES}-byte fallback limit)`
        );
      }
      return buf;
    }
    const chunks: Uint8Array[] = [];
    let total = 0;
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        if (!value) continue;
        total += value.byteLength;
        if (total > remainingBudget) {
          await reader.cancel();
          throw new Error(
            `Server ignored HTTP Range for ${urlStr} (${total} bytes exceeds ${MAX_FULL_CACHE_BYTES}-byte fallback limit)`
          );
        }
        chunks.push(value);
      }
    } finally {
      reader.releaseLock();
    }
    const merged = new Uint8Array(total);
    let offset = 0;
    for (const chunk of chunks) {
      merged.set(chunk, offset);
      offset += chunk.byteLength;
    }
    return merged.buffer;
  }

  private async serveFromFullCache(
    urlStr: string,
    byteRange: [number, number],
    cacheKey: string
  ): Promise<Response> {
    const cachedPromise = this.fullFileCache.get(urlStr);
    if (!cachedPromise) {
      throw new Error(`Cache entry disappeared for ${urlStr}`);
    }
    let fullBuf: ArrayBuffer;
    try {
      fullBuf = await cachedPromise;
    } catch (error) {
      if (this.fullFileCache.get(urlStr) === cachedPromise) {
        this.fullFileCache.delete(urlStr);
      }
      if ((error as Error)?.name === 'AbortError') {
        throw error;
      }
      const msg = error instanceof Error ? error.message : String(error);
      this.recordFailure(cacheKey, urlStr, false, false, msg);
      throw error;
    }

    const [start, end] = byteRange;
    if (start >= fullBuf.byteLength) {
      const msg = `HTTP 416 Range Not Satisfiable for ${urlStr} (bytes=${start}-${end}, size=${fullBuf.byteLength})`;
      this.recordFailure(cacheKey, urlStr, true, false, msg);
      throw new Error(msg);
    }
    const clampedEnd = Math.min(end, fullBuf.byteLength - 1);
    return new Response(fullBuf.slice(start, clampedEnd + 1), {
      status: 206,
      headers: {
        'Content-Type': 'application/octet-stream',
        'Content-Range': `bytes ${start}-${clampedEnd}/${fullBuf.byteLength}`,
      },
    });
  }

  private recordFailure(
    cacheKey: string,
    urlStr: string,
    isPermanent: boolean,
    poisonWholeUrl: boolean,
    message: string
  ): void {
    const count = (this.failureCounts.get(cacheKey) ?? 0) + 1;
    this.failureCounts.set(cacheKey, count);
    if (isPermanent || count >= MAX_RETRIES_PER_KEY) {
      this.permanentFailures.add(cacheKey);
      if (poisonWholeUrl) {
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
    this.totalCachedBytes = 0;
    this.rangeSupportKnown.clear();
    this.rangeProbes.clear();
    this.failureCounts.clear();
    this.permanentFailures.clear();
  }
}

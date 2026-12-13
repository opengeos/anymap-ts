/**
 * HTML string helpers and XSS sanitization utilities.
 */

const HTML_ESCAPES: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
};

const FORBIDDEN_TAGS = new Set([
  'script',
  'iframe',
  'object',
  'embed',
  'style',
  'link',
  'meta',
  'base',
  'form',
  'svg',
  'math',
  'template',
  'noscript',
  'xmp',
  'title',
  'textarea',
  'noembed',
  'noframes',
  'plaintext',
]);

const URL_ATTRIBUTES = new Set([
  'href',
  'src',
  'srcset',
  'background',
  'lowsrc',
  'dynsrc',
  'xlink:href',
  'action',
  'formaction',
  'poster',
]);

/**
 * Escape a value for safe insertion into HTML text or a quoted attribute.
 *
 * Use this for anything derived from data (feature property keys and values,
 * dataset ids, layer names) before interpolating it into a string that is
 * parsed as HTML (`setHTML`, `innerHTML`, `bindPopup`, `bindTooltip`).
 * `null` and `undefined` become an empty string; other values go through
 * `String()`.
 */
export function escapeHtml(value: unknown): string {
  if (value === null || value === undefined) return '';
  return String(value).replace(/[&<>"']/g, (ch) => HTML_ESCAPES[ch]);
}

const SAFE_DATA_IMAGE_RE = /^data:image\/(?:png|jpeg|gif|webp);base64,[a-z0-9+/=]+$/i;
const URL_SCHEME_RE = /^([a-z][a-z0-9+.-]*):/;
const LOOPBACK_HOSTNAMES = new Set(['localhost', '127.0.0.1', '::1', '[::1]']);

function isSafeUrl(value: string): boolean {
  // Strip ASCII control characters and whitespace before scheme inspection
  const trimmed = value.trim();
  if (!trimmed) return false;
  const normalized = trimmed.replace(/[\u0000-\u0020]+/g, '').toLowerCase();
  if (!normalized) return false;

  // Reject protocol-relative URLs (e.g. //evil.example/x or /\evil.example/x)
  if (normalized.startsWith('//') || normalized.startsWith('/\\')) {
    return false;
  }

  // Allow fragment-only and relative URLs
  if (
    normalized.startsWith('#') ||
    normalized.startsWith('./') ||
    normalized.startsWith('../') ||
    normalized.startsWith('/')
  ) {
    return true;
  }

  const schemeMatch = URL_SCHEME_RE.exec(normalized);
  if (!schemeMatch) {
    // No explicit scheme -> relative URL path
    return true;
  }

  const scheme = schemeMatch[1];
  if (scheme === 'http' || scheme === 'https' || scheme === 'mailto' || scheme === 'tel') {
    return true;
  }
  if (scheme === 'data') {
    return SAFE_DATA_IMAGE_RE.test(normalized);
  }
  return false;
}

function sanitizeSrcset(value: string): string | null {
  const safeCandidates: string[] = [];
  let i = 0;
  const len = value.length;

  while (i < len) {
    while (i < len && (value[i] <= ' ' || value[i] === ',')) {
      i++;
    }
    if (i >= len) break;

    const urlStart = i;
    const isDataPrefix = value.slice(i, i + 5).toLowerCase() === 'data:';
    let seenDataComma = false;
    while (i < len && value[i] > ' ') {
      if (value[i] === ',') {
        if (isDataPrefix && !seenDataComma) {
          seenDataComma = true;
          i++;
          continue;
        }
        break;
      }
      i++;
    }
    const url = value.slice(urlStart, i);

    while (i < len && value[i] <= ' ') {
      i++;
    }

    const descStart = i;
    while (i < len && value[i] !== ',') {
      i++;
    }
    const descriptor = value.slice(descStart, i).trim();

    if (url && isSafeUrl(url)) {
      safeCandidates.push(descriptor ? `${url} ${descriptor}` : url);
    }

    if (i < len && value[i] === ',') {
      i++;
    }
  }

  return safeCandidates.length > 0 ? safeCandidates.join(', ') : null;
}

/**
 * Return true only for `https:` URLs, same-origin `http:` URLs, or loopback
 * `http:` URLs (`localhost`, `127.0.0.1`, `[::1]`). Relative URLs (`./`,
 * `../`, or a single leading `/` excluding `//` and `/\`) are resolved against
 * `document.baseURI` when available before checking the resulting protocol and
 * host. Rejects `javascript:`, `data:`, `blob:`, `file:`, and cross-origin
 * non-loopback `http:` URLs.
 */
export function isAllowedHttpsOrLocalhostUrl(url: unknown): boolean {
  if (typeof url !== 'string') return false;
  const trimmed = url.trim();
  if (!trimmed) return false;
  const isRelativePath =
    trimmed.startsWith('./') ||
    trimmed.startsWith('../') ||
    (trimmed.startsWith('/') && !trimmed.startsWith('//') && !trimmed.startsWith('/\\'));
  let parsed: URL;
  try {
    if (isRelativePath) {
      if (typeof document === 'undefined' || !document.baseURI) {
        return false;
      }
      parsed = new URL(trimmed, document.baseURI);
    } else {
      parsed = new URL(trimmed);
    }
  } catch {
    return false;
  }
  if (parsed.protocol === 'https:') {
    return Boolean(parsed.hostname);
  }
  if (parsed.protocol === 'http:') {
    const sameOrigin = typeof location !== 'undefined' && parsed.origin === location.origin;
    return sameOrigin || LOOPBACK_HOSTNAMES.has(parsed.hostname.toLowerCase());
  }
  return false;
}

export interface SanitizeHtmlOptions {
  /**
   * Preserve inline `style` attributes after scrubbing dangerous CSS
   * constructs (`url(`, `expression(`, `javascript:`, `vbscript:`, `@import`,
   * `behavior:`, `-moz-binding`, and CSS escape sequences). Defaults to `false`.
   */
  allowSafeStyle?: boolean;
}

const DANGEROUS_CSS_RE =
  /(?:url\s*\(|expression\s*\(|javascript\s*:|vbscript\s*:|@import|behavior\s*:|-moz-binding)/i;

function sanitizeInlineStyle(styleValue: string): string | null {
  // Strip CSS comments before splitting so /*...*/ cannot disguise keywords
  const withoutComments = styleValue.replace(/\/\*[\s\S]*?\*\//g, '');
  const safeDeclarations: string[] = [];
  for (const rawDecl of withoutComments.split(';')) {
    const decl = rawDecl.trim();
    if (!decl) continue;
    // Reject CSS backslash escapes (e.g. \75rl(...)) and ASCII control chars
    if (decl.includes('\\') || /[\u0000-\u001f]/.test(decl)) continue;
    const compact = decl.replace(/\s+/g, '');
    if (DANGEROUS_CSS_RE.test(decl) || DANGEROUS_CSS_RE.test(compact)) {
      continue;
    }
    safeDeclarations.push(decl);
  }
  return safeDeclarations.length > 0 ? safeDeclarations.join('; ') : null;
}

/**
 * DOM-based HTML sanitizer for opt-in rich HTML content (`allowHtml = true`).
 *
 * Parses markup with `DOMParser` (so HTML entities and slash-separated
 * attributes such as `<img/src=x/onerror=alert(1)>` or
 * `<a href="&#106;avascript:alert(1)">` are decoded by the real HTML parser),
 * removes forbidden elements, strips all `on*` event handler attributes and
 * unsafe URL schemes, and falls back to full escaping if DOMParser is absent.
 */
export function sanitizeHtml(html: string, options: SanitizeHtmlOptions = {}): string {
  const input = String(html);
  if (typeof DOMParser === 'undefined') {
    return escapeHtml(input);
  }
  const parser = new DOMParser();
  const doc = parser.parseFromString(input, 'text/html');
  const root = doc.body;
  const allowSafeStyle = Boolean(options.allowSafeStyle);

  const walk = (node: Element): void => {
    for (const child of Array.from(node.children)) {
      const tag = child.tagName.toLowerCase();
      if (FORBIDDEN_TAGS.has(tag)) {
        child.remove();
        continue;
      }
      for (const attr of Array.from(child.attributes)) {
        const name = attr.name.toLowerCase();
        if (name.startsWith('on') || name === 'srcdoc') {
          child.removeAttribute(attr.name);
        } else if (name === 'style') {
          if (allowSafeStyle) {
            const cleanedStyle = sanitizeInlineStyle(attr.value);
            if (cleanedStyle) {
              child.setAttribute(attr.name, cleanedStyle);
            } else {
              child.removeAttribute(attr.name);
            }
          } else {
            child.removeAttribute(attr.name);
          }
        } else if (name === 'srcset') {
          const cleaned = sanitizeSrcset(attr.value);
          if (cleaned) {
            child.setAttribute(attr.name, cleaned);
          } else {
            child.removeAttribute(attr.name);
          }
        } else if (URL_ATTRIBUTES.has(name) && !isSafeUrl(attr.value)) {
          child.removeAttribute(attr.name);
        }
      }
      walk(child);
    }
  };

  walk(root);
  return root.innerHTML;
}

/**
 * Render user-supplied popup/tooltip text safely.
 *
 * Escapes HTML by default (`allowHtml = false`) so plain text cannot inject
 * arbitrary markup. When callers explicitly opt in (`allowHtml = true`),
 * dangerous elements, event handlers, and unsafe URLs are stripped using a
 * DOM-based sanitizer.
 */
export function renderSafeHtml(value: unknown, allowHtml: boolean = false): string {
  if (value === null || value === undefined) return '';
  const str = String(value);
  return allowHtml ? sanitizeHtml(str) : escapeHtml(str);
}

/**
 * Validate a CSS color value before interpolating it into an inline style.
 * Uses a strict allowlist (hex, rgb/rgba, hsl/hsla, or CSS color keywords)
 * and falls back to `#888888` on any invalid or injection payload.
 */
export function sanitizeCssColor(color: unknown, fallback: string = '#888888'): string {
  if (typeof color !== 'string') return fallback;
  const trimmed = color.trim();
  if (
    !trimmed ||
    !/^(#[0-9a-f]{3,8}|rgba?\([\d\s.,%/+-]+\)|hsla?\([\d\s.,%degturnrad/+-]+\)|[a-z]+)$/i.test(
      trimmed,
    )
  ) {
    return fallback;
  }
  return trimmed;
}

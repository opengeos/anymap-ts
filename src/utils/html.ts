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

  // Reject protocol-relative URLs (e.g. //evil.example/x)
  if (normalized.startsWith('//')) {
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
 * Return true only for `https:` URLs or loopback `http:` URLs
 * (`localhost`, `127.0.0.1`, `[::1]`). Rejects `javascript:`, `data:`,
 * `blob:`, `file:`, and non-loopback `http:` URLs.
 */
export function isAllowedHttpsOrLocalhostUrl(url: unknown): boolean {
  if (typeof url !== 'string') return false;
  const trimmed = url.trim();
  if (!trimmed) return false;
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return false;
  }
  if (parsed.protocol === 'https:') {
    return Boolean(parsed.hostname);
  }
  if (parsed.protocol === 'http:') {
    return LOOPBACK_HOSTNAMES.has(parsed.hostname.toLowerCase());
  }
  return false;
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
export function sanitizeHtml(html: string): string {
  const input = String(html);
  if (typeof DOMParser === 'undefined') {
    return escapeHtml(input);
  }
  const parser = new DOMParser();
  const doc = parser.parseFromString(input, 'text/html');
  const root = doc.body;

  const walk = (node: Element): void => {
    for (const child of Array.from(node.children)) {
      const tag = child.tagName.toLowerCase();
      if (FORBIDDEN_TAGS.has(tag)) {
        child.remove();
        continue;
      }
      for (const attr of Array.from(child.attributes)) {
        const name = attr.name.toLowerCase();
        if (name.startsWith('on') || name === 'srcdoc' || name === 'style') {
          child.removeAttribute(attr.name);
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

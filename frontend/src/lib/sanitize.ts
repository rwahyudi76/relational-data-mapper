const DANGEROUS_TAGS = /<\/?(?:script|iframe|object|embed|form|link|style|meta|base|applet)[^>]*>/gi;
const EVENT_HANDLERS = /\s*on\w+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi;
const JAVASCRIPT_URLS = /(?:javascript|data|vbscript)\s*:/gi;

/**
 * Strips dangerous HTML tags and attributes from a string.
 * Suitable for display-only sanitization; not a replacement for
 * server-side sanitization before storage.
 */
export function sanitizeHTML(input: string): string {
  return input
    .replace(DANGEROUS_TAGS, '')
    .replace(EVENT_HANDLERS, '')
    .replace(JAVASCRIPT_URLS, '');
}

/**
 * Escapes HTML entities to prevent XSS when inserting user content
 * into the DOM via textContent alternatives.
 */
export function escapeHTML(input: string): string {
  const map: Record<string, string> = {
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#039;',
  };
  return input.replace(/[&<>"']/g, (char) => map[char] ?? char);
}

/**
 * Strips all HTML tags, returning plain text.
 */
export function stripTags(input: string): string {
  return input.replace(/<[^>]*>/g, '');
}

/**
 * Validates and sanitizes a URL, only allowing http(s) protocols.
 */
export function sanitizeURL(input: string): string | null {
  try {
    const url = new URL(input);
    if (['http:', 'https:'].includes(url.protocol)) {
      return url.toString();
    }
    return null;
  } catch {
    return null;
  }
}

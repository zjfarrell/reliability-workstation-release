import {createReadStream, existsSync, statSync} from 'node:fs';
import type {IncomingMessage, ServerResponse} from 'node:http';
import {extname, isAbsolute, join, relative, resolve} from 'node:path';

/** Headers on every page and file the server sends. Reports preview in a sandboxed frame from a blob. */
export const SECURITY_HEADERS: Record<string, string> = {
  'Content-Security-Policy': [
    "default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'", "img-src 'self' data: blob:",
    "font-src 'self' data:", "connect-src 'self'", "worker-src 'self' blob:", "frame-src 'self' blob: data:",
    "object-src 'none'", "base-uri 'self'", "form-action 'self'", "frame-ancestors 'none'",
  ].join('; '),
  'X-Content-Type-Options': 'nosniff',
  'X-Frame-Options': 'DENY',
  'Referrer-Policy': 'no-referrer',
  'Cross-Origin-Opener-Policy': 'same-origin',
  'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
};

const TYPES: Record<string, string> = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png', '.ico': 'image/x-icon',
  '.woff2': 'font/woff2', '.woff': 'font/woff', '.map': 'application/json', '.txt': 'text/plain; charset=utf-8',
};

/**
 * The build file a URL names, or index.html when it names none: never a path outside the build directory.
 */
export function confine(root: string, url: string): string {
  let pathname: string;
  try { pathname = decodeURIComponent(new URL(url, 'http://workstation').pathname); }
  catch { pathname = '/'; }
  const file = resolve(join(root, pathname)), within = relative(root, file);
  const inside = !pathname.includes('\0') && !within.startsWith('..') && !isAbsolute(within);
  return inside && existsSync(file) && statSync(file).isFile() ? file : join(root, 'index.html');
}

/**
 * Serves the production build. Hashed files under /assets/ are cached for a year; any other path that is not a
 * file gets index.html so the app's own navigation works after a reload.
 */
export function serveBuild(directory: string, request: IncomingMessage, response: ServerResponse) {
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    response.writeHead(405, {...SECURITY_HEADERS, Allow: 'GET, HEAD', 'Content-Type': 'text/plain; charset=utf-8'});
    response.end('Method not allowed.');
    return;
  }
  const root = resolve(directory);
  const file = confine(root, request.url || '/');
  if (!existsSync(file)) {
    response.writeHead(503, {...SECURITY_HEADERS, 'Content-Type': 'text/plain; charset=utf-8'});
    response.end('The workstation has not been built. Run npm run build.');
    return;
  }
  const hashed = relative(root, file).startsWith('assets/');
  response.writeHead(200, {
    ...SECURITY_HEADERS,
    'Content-Type': TYPES[extname(file)] || 'application/octet-stream',
    'Content-Length': statSync(file).size,
    'Cache-Control': hashed ? 'public, max-age=31536000, immutable' : 'no-cache',
  });
  if (request.method === 'HEAD') { response.end(); return; }
  createReadStream(file).pipe(response);
}

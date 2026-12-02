import {availableParallelism} from 'node:os';
import {isIP} from 'node:net';
import {resolve} from 'node:path';

/**
 * How the workstation server runs. Local mode serves one person on this computer. Server mode serves a team
 * behind a reverse proxy that signs people in (for example nginx with oauth2-proxy) and passes the verified
 * user in request headers; those headers are believed only from the proxy.
 */
export type ServerConfig = {
  mode: 'local' | 'server';
  /** Address to listen on. Keep it on loopback when the proxy runs on the same host. */
  host: string;
  port: number;
  /** Addresses people open the workstation at in server mode, such as https://reliability.example.com. */
  publicOrigins: string[];
  /** Peers allowed to pass identity headers, besides loopback. */
  trustedProxies: string[];
  /** A value the proxy adds to every request; when set, requests without it are refused. */
  proxySecret?: string;
  headers: {user: string; email: string; name: string; secret: string};
  dataDirectory: string;
  /** Python processes allowed at once, and calculations allowed to wait for one. */
  maxPython: number;
  maxQueued: number;
  /** 'vite' serves the source through Vite for development; 'dist' serves the production build. */
  ui: 'vite' | 'dist' | 'none';
  distDirectory: string;
};

export class ConfigError extends Error {}

const list = (value: string | undefined) => (value || '').split(',').map(entry => entry.trim()).filter(Boolean);
const header = (value: string | undefined, fallback: string) => (value || fallback).trim().toLowerCase();
function count(value: string | undefined, fallback: number, name: string, minimum = 1) {
  if (value === undefined || value === '') return fallback;
  const number = Number(value);
  if (!Number.isInteger(number) || number < minimum || number > 256) throw new ConfigError(`${name} must be a whole number from ${minimum} to 256.`);
  return number;
}

function port(value: string | undefined) {
  if (value === undefined || value === '') return 4173;
  const number = Number(value);
  if (!Number.isInteger(number) || number < 0 || number > 65535) throw new ConfigError('PORT must be a whole number from 0 to 65535.');
  return number;
}

export const LOOPBACK = new Set(['127.0.0.1', '::1']);
/** The peer address without the IPv4-mapped IPv6 prefix. */
export const peerAddress = (address: string | undefined) => (address || '').replace(/^::ffff:(?=\d+\.\d+\.\d+\.\d+$)/, '');

export function loadConfig(repositoryRoot: string, env: NodeJS.ProcessEnv = process.env, overrides: Partial<ServerConfig> = {}): ServerConfig {
  const mode = env.RELIABILITY_MODE || 'local';
  if (mode !== 'local' && mode !== 'server') throw new ConfigError('RELIABILITY_MODE must be local or server.');
  const publicOrigins = list(env.RELIABILITY_PUBLIC_ORIGIN).map(value => {
    let url: URL;
    try { url = new URL(value); } catch { throw new ConfigError(`RELIABILITY_PUBLIC_ORIGIN has an invalid address: ${value}`); }
    if (url.origin !== value.replace(/\/$/, '')) throw new ConfigError(`RELIABILITY_PUBLIC_ORIGIN takes origins only, such as https://reliability.example.com, not ${value}`);
    if (url.protocol !== 'https:' && !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)) throw new ConfigError(`Use https for ${value}; sign-in cookies need a secure origin.`);
    return url.origin;
  });
  const trustedProxies = list(env.RELIABILITY_TRUSTED_PROXIES).map(peerAddress);
  for (const proxy of trustedProxies) if (!isIP(proxy)) throw new ConfigError(`RELIABILITY_TRUSTED_PROXIES takes IP addresses: ${proxy}`);
  const proxySecret = env.RELIABILITY_PROXY_SECRET || undefined;
  if (proxySecret !== undefined && proxySecret.length < 32) throw new ConfigError('RELIABILITY_PROXY_SECRET must be at least 32 characters.');
  const ui = env.RELIABILITY_UI || (mode === 'server' ? 'dist' : 'vite');
  if (!['vite', 'dist', 'none'].includes(ui)) throw new ConfigError('RELIABILITY_UI must be vite, dist or none.');
  const config: ServerConfig = {
    mode,
    host: env.RELIABILITY_HOST || '127.0.0.1',
    port: port(env.PORT || env.RELIABILITY_PORT),
    publicOrigins,
    trustedProxies,
    proxySecret,
    headers: {
      user: header(env.RELIABILITY_USER_HEADER, 'x-auth-request-user'),
      email: header(env.RELIABILITY_EMAIL_HEADER, 'x-auth-request-email'),
      name: header(env.RELIABILITY_NAME_HEADER, 'x-auth-request-preferred-username'),
      secret: header(env.RELIABILITY_SECRET_HEADER, 'x-workstation-proxy-secret'),
    },
    dataDirectory: env.RELIABILITY_WEB_DATA || resolve(repositoryRoot, '.integration-data'),
    maxPython: count(env.RELIABILITY_MAX_PYTHON, Math.max(1, availableParallelism() - 1), 'RELIABILITY_MAX_PYTHON'),
    maxQueued: count(env.RELIABILITY_MAX_QUEUED, 32, 'RELIABILITY_MAX_QUEUED', 0),
    ui: ui as ServerConfig['ui'],
    distDirectory: resolve(repositoryRoot, env.RELIABILITY_DIST || 'dist/web'),
    ...overrides,
  };
  if (config.mode === 'server') {
    if (!config.publicOrigins.length) throw new ConfigError('Server mode needs RELIABILITY_PUBLIC_ORIGIN, the address people open the workstation at.');
    if (!LOOPBACK.has(peerAddress(config.host)) && config.host !== 'localhost' && !config.trustedProxies.length && !config.proxySecret) {
      throw new ConfigError('Listening beyond loopback needs RELIABILITY_TRUSTED_PROXIES or RELIABILITY_PROXY_SECRET, so only the sign-in proxy can pass identities.');
    }
    if (config.ui === 'vite') throw new ConfigError('Server mode serves the production build. Run npm run build and leave RELIABILITY_UI unset.');
  }
  return config;
}

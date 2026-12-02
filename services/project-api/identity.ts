import type {IncomingMessage} from 'node:http';
import {timingSafeEqual} from 'node:crypto';
import {CommandError} from '../../packages/fmea-domain/commands';
import {LOOPBACK, peerAddress, type ServerConfig} from './config';

/** Who made a change: a stable identity for records and a name to show. */
export type Principal = {id: string; name: string; email?: string};
export const LOCAL_USER: Principal = {id: 'local', name: 'Local user'};

const single = (value: string | string[] | undefined) => Array.isArray(value) ? undefined : value?.trim();
const control = (value: string) => [...value].some(character => character.charCodeAt(0) < 32 || character.charCodeAt(0) === 127);
const clean = (value: string | undefined, limit: number) => value && value.length <= limit && !control(value) ? value : undefined;
const same = (a: string, b: string) => { const x = Buffer.from(a), y = Buffer.from(b); return x.length === y.length && timingSafeEqual(x, y); };

/**
 * The signed-in person for a request. In server mode the sign-in proxy's headers are believed only from the
 * proxy: a loopback or listed peer that also carries the proxy secret when one is set. Anything else is refused.
 */
export function identify(request: IncomingMessage, config: ServerConfig): Principal {
  if (config.mode === 'local') return LOCAL_USER;
  const peer = peerAddress(request.socket.remoteAddress);
  if (!LOOPBACK.has(peer) && !config.trustedProxies.includes(peer)) throw new CommandError('Open the workstation through its team address to sign in.', 401);
  if (config.proxySecret && !same(single(request.headers[config.headers.secret]) || '', config.proxySecret)) throw new CommandError('Open the workstation through its team address to sign in.', 401);
  const id = clean(single(request.headers[config.headers.user]), 256);
  if (!id) throw new CommandError('Sign in to use the workstation.', 401);
  const email = clean(single(request.headers[config.headers.email]), 256);
  const name = clean(single(request.headers[config.headers.name]), 200) || email || id;
  return {id, name, ...(email ? {email} : {})};
}

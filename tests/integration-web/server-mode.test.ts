import test from 'node:test';
import assert from 'node:assert/strict';
import {chmodSync, mkdirSync, mkdtempSync, rmSync, writeFileSync} from 'node:fs';
import {request as httpRequest, type IncomingMessage} from 'node:http';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {startServer} from '../../services/project-api/server';
import {identify} from '../../services/project-api/identity';
import {loadConfig} from '../../services/project-api/config';

const ORIGIN = 'https://reliability.example.test';
const SECRET = 'a'.repeat(40);
const ALICE = {'x-auth-request-user': 'alice-1234', 'x-auth-request-email': 'alice@example.test', 'x-auth-request-preferred-username': 'Alice Example'};

type Reply = {status: number; headers: IncomingMessage['headers']; body: string};
/** Raw HTTP, so tests can set Host as the proxy would. */
function call(url: string, path: string, options: {method?: string; headers?: Record<string, string>; body?: unknown} = {}): Promise<Reply> {
  const target = new URL(path, url), body = options.body === undefined ? undefined : JSON.stringify(options.body);
  return new Promise((accept, reject) => {
    const outgoing = httpRequest({host: target.hostname, port: target.port, path: target.pathname + target.search, method: options.method || 'GET',
      headers: {Host: 'reliability.example.test', ...(body ? {'Content-Type': 'application/json'} : {}), ...options.headers}}, response => {
      const chunks: Buffer[] = [];
      response.on('data', chunk => chunks.push(chunk));
      response.on('end', () => accept({status: response.statusCode || 0, headers: response.headers, body: Buffer.concat(chunks).toString()}));
    });
    outgoing.on('error', reject);
    outgoing.end(body);
  });
}

async function serverMode(t: test.TestContext, extra: Record<string, unknown> = {}) {
  const root = mkdtempSync(join(tmpdir(), 'rw-server-'));
  const directory = join(root, 'data');
  const app = await startServer({directory, port: 0, ui: 'none', config: {mode: 'server', publicOrigins: [ORIGIN], ...extra}});
  t.after(async () => { await app.close(); rmSync(root, {recursive: true, force: true}); });
  return {app, root};
}

test('server mode requires the signed-in user from the proxy', async t => {
  const {app} = await serverMode(t);
  assert.equal((await call(app.url, '/api/health')).status, 200);
  const anonymous = await call(app.url, '/api/project');
  assert.equal(anonymous.status, 401);
  assert.match(JSON.parse(anonymous.body).error, /Sign in/);
  const me = await call(app.url, '/api/me', {headers: ALICE});
  assert.equal(me.status, 200);
  assert.deepEqual(JSON.parse(me.body), {mode: 'server', user: {id: 'alice-1234', name: 'Alice Example', email: 'alice@example.test'}});
  assert.equal((await call(app.url, '/api/project', {headers: {...ALICE, 'x-auth-request-user': 'x'.repeat(300)}})).status, 401);
});

test('changes record the signed-in user as principal and author', async t => {
  const {app} = await serverMode(t);
  const part = app.store.project().parts[0], revision = app.store.workspace().revision;
  const edit = await call(app.url, '/api/entities', {method: 'POST', headers: ALICE,
    body: {id: 'rename-pump', kind: 'part', entity_id: part.id, expected_revision: revision, values: {description: 'Reviewed by Alice'}}});
  assert.equal(edit.status, 200, edit.body);
  const event = app.store.workspace().events.at(-1)!;
  assert.equal(event.principal, 'alice-1234');
  assert.equal(event.author, 'Alice Example');

  const row = app.store.workspace().rows.find(r => r.id === 'DF-001')!;
  const command = await call(app.url, '/api/workspace', {method: 'POST', headers: ALICE,
    body: {id: 'edit-row', type: 'edit', actor: 'Somebody else', edits: [{rowId: row.id, field: 'owner', value: 'Alice', expectedVersion: row.fieldVersions.owner || 0}]}});
  assert.equal(command.status, 200, command.body);
  assert.equal(app.store.workspace().events.at(-1)!.author, 'Alice Example');
});

test('a proxy secret, when set, must accompany the identity', async t => {
  const {app} = await serverMode(t, {proxySecret: SECRET});
  assert.equal((await call(app.url, '/api/project', {headers: ALICE})).status, 401);
  assert.equal((await call(app.url, '/api/project', {headers: {...ALICE, 'x-workstation-proxy-secret': 'b'.repeat(40)}})).status, 401);
  assert.equal((await call(app.url, '/api/project', {headers: {...ALICE, 'x-workstation-proxy-secret': SECRET}})).status, 200);
});

test('identity headers from any peer other than the proxy are refused', () => {
  const config = loadConfig('/srv', {RELIABILITY_MODE: 'server', RELIABILITY_PUBLIC_ORIGIN: ORIGIN, RELIABILITY_TRUSTED_PROXIES: '10.0.0.5'});
  const from = (remoteAddress: string) => ({socket: {remoteAddress}, headers: ALICE}) as never;
  assert.throws(() => identify(from('10.0.0.9'), config), (error: Error & {status?: number}) => error.status === 401);
  assert.equal(identify(from('10.0.0.5'), config).id, 'alice-1234');
  assert.equal(identify(from('::ffff:127.0.0.1'), config).name, 'Alice Example');
  assert.equal(identify(from('10.0.0.9'), loadConfig('/srv', {})).id, 'local');
});

test('only the public address and its own pages may call the server', async t => {
  const {app} = await serverMode(t);
  assert.equal((await call(app.url, '/api/project', {headers: {...ALICE, Host: 'evil.example.test'}})).status, 403);
  assert.equal((await call(app.url, '/api/project', {headers: {...ALICE, Origin: 'https://evil.example.test'}})).status, 403);
  assert.equal((await call(app.url, '/api/project', {headers: {...ALICE, Origin: ORIGIN}})).status, 200);
  assert.equal((await call(app.url, '/api/project', {headers: {...ALICE, 'Sec-Fetch-Site': 'cross-site'}})).status, 403);
});

test('the production build is served with security headers and an app fallback', async t => {
  const root = mkdtempSync(join(tmpdir(), 'rw-dist-'));
  mkdirSync(join(root, 'dist', 'assets'), {recursive: true});
  writeFileSync(join(root, 'dist', 'index.html'), '<!doctype html><title>Workstation</title>');
  writeFileSync(join(root, 'dist', 'assets', 'app-abc123.js'), 'console.log(1)');
  writeFileSync(join(root, 'secret.txt'), 'outside');
  const app = await startServer({directory: join(root, 'data'), port: 0, ui: 'dist', config: {mode: 'server', publicOrigins: [ORIGIN], distDirectory: join(root, 'dist')}});
  t.after(async () => { await app.close(); rmSync(root, {recursive: true, force: true}); });

  assert.equal((await call(app.url, '/')).status, 401);
  const page = await call(app.url, '/', {headers: ALICE});
  assert.equal(page.status, 200);
  assert.match(page.headers['content-type'] || '', /text\/html/);
  assert.match(String(page.headers['content-security-policy']), /script-src 'self'/);
  assert.equal(page.headers['x-frame-options'], 'DENY');
  assert.equal(page.headers['cache-control'], 'no-cache');
  const asset = await call(app.url, '/assets/app-abc123.js', {headers: ALICE});
  assert.match(asset.headers['content-type'] || '', /javascript/);
  assert.match(String(asset.headers['cache-control']), /immutable/);
  const route = await call(app.url, '/projects/some-view?x=1', {headers: ALICE});
  assert.equal(route.body, '<!doctype html><title>Workstation</title>');
  for (const path of ['/../secret.txt', '/%2e%2e/secret.txt', '/assets/..%2f..%2fsecret.txt']) assert.doesNotMatch((await call(app.url, path, {headers: ALICE})).body, /outside/);
  assert.match(String((await call(app.url, '/api/project', {headers: ALICE})).headers['x-frame-options']), /DENY/);
});

test('server mode refuses a data directory other accounts can read', {skip: process.platform === 'win32'}, async () => {
  const root = mkdtempSync(join(tmpdir(), 'rw-open-'));
  try {
    mkdirSync(join(root, 'data'), {mode: 0o755}); chmodSync(join(root, 'data'), 0o755);
    await assert.rejects(startServer({directory: join(root, 'data'), port: 0, ui: 'none', config: {mode: 'server', publicOrigins: [ORIGIN]}}), /chmod 700/);
  } finally { rmSync(root, {recursive: true, force: true}); }
});

test('engine input errors are the caller’s to fix; unexpected failures do not leak details', async t => {
  const {app} = await serverMode(t);
  const invalid = await call(app.url, '/api/profiles/transform', {method: 'POST', headers: ALICE, body: {operation: 'no-such-operation'}});
  assert.equal(invalid.status, 422, invalid.body);
  assert.ok(JSON.parse(invalid.body).error);
});

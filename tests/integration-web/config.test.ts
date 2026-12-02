import test from 'node:test';
import assert from 'node:assert/strict';
import {ConfigError, loadConfig, peerAddress} from '../../services/project-api/config';

const root = '/srv/workstation';
const server = {RELIABILITY_MODE: 'server', RELIABILITY_PUBLIC_ORIGIN: 'https://reliability.example.com'};

test('local mode keeps the single-user defaults', () => {
  const config = loadConfig(root, {});
  assert.equal(config.mode, 'local');
  assert.equal(config.host, '127.0.0.1');
  assert.equal(config.port, 4173);
  assert.equal(config.ui, 'vite');
  assert.equal(config.dataDirectory, '/srv/workstation/.integration-data');
  assert.ok(config.maxPython >= 1);
});

test('server mode needs the public address and serves the production build', () => {
  assert.throws(() => loadConfig(root, {RELIABILITY_MODE: 'server'}), /RELIABILITY_PUBLIC_ORIGIN/);
  const config = loadConfig(root, server);
  assert.deepEqual(config.publicOrigins, ['https://reliability.example.com']);
  assert.equal(config.ui, 'dist');
  assert.equal(config.headers.user, 'x-auth-request-user');
  assert.throws(() => loadConfig(root, {...server, RELIABILITY_UI: 'vite'}), /production build/);
});

test('public origins must be bare https origins', () => {
  assert.throws(() => loadConfig(root, {...server, RELIABILITY_PUBLIC_ORIGIN: 'http://reliability.example.com'}), /https/);
  assert.throws(() => loadConfig(root, {...server, RELIABILITY_PUBLIC_ORIGIN: 'https://reliability.example.com/app'}), /origins only/);
  assert.throws(() => loadConfig(root, {...server, RELIABILITY_PUBLIC_ORIGIN: 'not a url'}), /invalid address/);
  assert.deepEqual(loadConfig(root, {...server, RELIABILITY_PUBLIC_ORIGIN: 'https://a.example.com/, http://localhost:8080'}).publicOrigins, ['https://a.example.com', 'http://localhost:8080']);
});

test('listening beyond loopback needs a way to recognise the proxy', () => {
  assert.throws(() => loadConfig(root, {...server, RELIABILITY_HOST: '0.0.0.0'}), /RELIABILITY_TRUSTED_PROXIES/);
  assert.equal(loadConfig(root, {...server, RELIABILITY_HOST: '0.0.0.0', RELIABILITY_TRUSTED_PROXIES: '10.0.0.5'}).trustedProxies[0], '10.0.0.5');
  assert.throws(() => loadConfig(root, {...server, RELIABILITY_TRUSTED_PROXIES: 'proxy.example.com'}), /IP addresses/);
  assert.throws(() => loadConfig(root, {...server, RELIABILITY_PROXY_SECRET: 'short'}), /32 characters/);
});

test('limits and ports are checked', () => {
  assert.equal(loadConfig(root, {RELIABILITY_MAX_PYTHON: '3', RELIABILITY_MAX_QUEUED: '0', PORT: '0'}).maxPython, 3);
  assert.equal(loadConfig(root, {RELIABILITY_MAX_QUEUED: '0'}).maxQueued, 0);
  assert.equal(loadConfig(root, {PORT: '0'}).port, 0);
  assert.throws(() => loadConfig(root, {RELIABILITY_MAX_PYTHON: '0'}), ConfigError);
  assert.throws(() => loadConfig(root, {RELIABILITY_MAX_PYTHON: 'many'}), ConfigError);
  assert.throws(() => loadConfig(root, {PORT: '70000'}), ConfigError);
  assert.throws(() => loadConfig(root, {RELIABILITY_MODE: 'team'}), /local or server/);
});

test('IPv4 peers reported through IPv6 sockets are compared as IPv4', () => {
  assert.equal(peerAddress('::ffff:127.0.0.1'), '127.0.0.1');
  assert.equal(peerAddress('::1'), '::1');
  assert.equal(peerAddress(undefined), '');
});

import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync, rmSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {startServer} from '../../services/project-api/server';

/** Malformed requests are refused as the caller's error (4xx) and never reach a route as a crash (500). */
test('malformed request bodies are refused before they change the project', async t => {
  const root = mkdtempSync(join(tmpdir(), 'rw-input-'));
  const app = await startServer({directory: join(root, 'data'), port: 0, ui: 'none'});
  t.after(async () => { await app.close(); rmSync(root, {recursive: true, force: true}); });
  const post = (route: string, body: unknown) => fetch(app.url + route, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: typeof body === 'string' ? body : JSON.stringify(body)});
  const part = app.store.project().parts[0], row = app.store.workspace().rows[0], before = app.store.workspace().revision;

  for (const raw of ['null', '[]', '"text"', '7'])
    for (const route of ['/api/projects', '/api/entities', '/api/workspace', '/api/history/restore', '/api/reports/build'])
      assert.equal((await post(route, raw)).status, 400, `${route} ${raw}`);

  for (const values of [null, 1, true, [], {}]) {
    const reply = await post('/api/entities', {id: 'edit-' + JSON.stringify(values).length, kind: 'part', entity_id: part.id, expected_revision: before, values});
    assert.equal(reply.status, 400, JSON.stringify(values));
  }
  assert.equal((await post('/api/entities', {id: 'states', kind: 'part', entity_id: part.id, expected_revision: before, values: {state_models: {warm: {estimate: 9}}}})).status, 400);
  assert.equal((await post('/api/workspace', {id: 'null-edit', type: 'edit', edits: [null]})).status, 400);
  assert.equal((await post('/api/workspace', {id: 'row-edit', type: 'edit', edits: [{rowId: row.id, field: 'owner', value: {}, expectedVersion: 0}]})).status, 400);

  // Identities are strings; a number or null is not coerced into one.
  for (const id of [null, 12, true])
    assert.equal((await post('/api/assets/datasets', {id: 'save-' + String(id), expected_version: 0, asset: {id, name: 'Data', workspace: 'life', rows: []}})).status, 400, String(id));
  assert.equal((await post('/api/fmea/analyses', {id: null, tool: 'life', rowId: row.id, rowRevision: row.revision})).status, 400);
  assert.equal((await post('/api/history/restore', {id: 42, revision: 0, expected_revision: before})).status, 400);

  assert.equal(app.store.workspace().revision, before);
});

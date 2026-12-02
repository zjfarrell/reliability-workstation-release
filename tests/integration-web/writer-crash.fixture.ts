import { ProjectStore } from '../../services/project-api/store';
import { WriteHashMap, Bytes, type WriteArrayList, type CoreBufferedFile } from 'xitdb';
const store = new ProjectStore(process.argv[2]);
const row = store.workspace().rows.find(r => r.id === 'DF-001')!;
store.commit({ id: 'before-crash', type: 'edit', edits: [{ rowId: row.id, field: 'owner', value: 'Committed owner', expectedVersion: row.fieldVersions.owner || 0 }] }, 'u', 'U');
// Stop inside a real transaction, after buffered bytes reach the file but before publication.
const writer = store as unknown as { history: WriteArrayList; core: CoreBufferedFile };
writer.history.appendContext(writer.history.getSlot(-1), cursor => {
  new WriteHashMap(cursor).put('incomplete', new Bytes('interrupted'.repeat(10_000)));
  writer.core.flush();
  process.stdout.write('ready\n');
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 30_000);
});
store.close();

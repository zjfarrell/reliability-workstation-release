import assert from 'node:assert/strict';
import test from 'node:test';
import { groupRevisionChanges } from '../../packages/fmea-domain/revision-diff';

test('a revision compares the first and last values of each identified record field', () => {
  const changes = [
    { field: 'PF-003 · Function', before: 'Inspect', after: 'Verify' },
    { field: 'DF-003 · Requirement', before: 'A', after: 'B' },
    { field: 'PF-003 · Function', before: 'Verify', after: 'Verify\naccuracy' },
    { field: 'DF-003 · Requirement', before: 'B', after: 'A' },
    { field: 'PF-003 · Owner', before: 'Maya', after: '' },
    { field: 'SW-001 · Cause', before: '', after: 'Priority inversion' },
  ];
  const original = structuredClone(changes);
  assert.deepEqual(groupRevisionChanges(changes), [
    { recordId: 'PF-003', fields: [
      { field: 'Function', before: 'Inspect', after: 'Verify\naccuracy' },
      { field: 'Owner', before: 'Maya', after: '' },
    ] },
    { recordId: 'SW-001', fields: [{ field: 'Cause', before: '', after: 'Priority inversion' }] },
  ]);
  assert.deepEqual(changes, original);
});

test('legacy changes without row IDs stay distinct, including repeated field names', () => {
  const changes = [
    { field: 'Function', before: 'A', after: 'B' },
    { field: 'Function', before: 'C', after: 'D' },
    { field: 'Transfer rationale', before: '', after: 'Reviewed' },
  ];
  assert.deepEqual(groupRevisionChanges(changes), [{ recordId: null, fields: changes }]);
  assert.deepEqual(groupRevisionChanges([]), []);
});

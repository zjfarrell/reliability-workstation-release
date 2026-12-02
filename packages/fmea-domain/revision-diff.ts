import type { Event } from './schema';

type Change = Event['changes'][number];
export type RecordDiff = { recordId: string | null; fields: Change[] };

export function groupRevisionChanges(changes: Event['changes']): RecordDiff[] {
  const groups = new Map<string | null, Change[]>();
  const scopedFields = new Map<string, Change>();

  for (const change of changes) {
    const match = /^([A-Z]+-\d+) · ([\s\S]+)$/.exec(change.field);
    const recordId = match?.[1] ?? null;
    // Linked edits can write the same field several times in one transaction.
    // Show the value at the start and end of that revision.
    const previous = recordId && scopedFields.get(change.field);
    if (previous) {
      previous.after = change.after;
      continue;
    }
    const field = { ...change, field: match?.[2] ?? change.field };
    if (recordId) scopedFields.set(change.field, field);

    // Older events may have only field labels. Keep these separate because
    // two identically named fields could belong to different records.
    const group = groups.get(recordId);
    if (group) group.push(field);
    else groups.set(recordId, [field]);
  }

  return Array.from(groups, ([recordId, values]) => ({
    recordId,
    fields: values.filter(field => field.before !== field.after),
  })).filter(group => group.fields.length > 0);
}

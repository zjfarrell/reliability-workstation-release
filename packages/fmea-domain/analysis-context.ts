import type {Row, Kind} from './schema';

export type FmeaOrigin = {
  studyId: string;
  rowId: string;
  kind: Kind;
  rowRevision: number;
  partId: string;
  scope: Record<string, string>;
};

export function evidenceScope(row: Row): Record<string, string> {
  return Object.fromEntries([
    'item', 'itemId', 'function', 'requirement', 'failureMode', 'cause',
    'operatingMode', 'processStep', 'productCharacteristic', 'processCharacteristic',
  ].map(key => [key, row.values[key] || '']));
}

export function scopeChanged(scope: Record<string, string>, row: Row): boolean {
  return Object.entries(scope).some(([key, value]) => value !== (row.values[key] || ''));
}

import { type Kind, type Mapping, type Row } from './schema';

export type TransferEntry = {
  sourceId: string;
  sourceRevision: number;
  targetId?: string;
  targetRevision?: number;
  requirementIndex?: number;
  values: Record<string, string>;
};
export const mappingId = (m: Mapping) => `${m.from}:${m.to}:${m.mode}`;
export const requirementLines = (row: Row) => (row.values.requirement || '').split(/\r?\n/).map(v => v.trim()).filter(Boolean);

export function splitRequirement(source: Row, target: Kind, maps: Mapping[]) {
  return source.kind === 'PFD' && (target === 'PFMEA' || target === 'CP') && maps.some(m => m.from === 'requirement' && m.mode === 'copy');
}

export function transferValues(source: Row, maps: Mapping[], requirementIndex?: number): Record<string, string> {
  const columns = new Map<string, string[]>();
  for (const map of maps) {
    if (map.mode === 'context') continue;
    const value = map.from === 'requirement' && requirementIndex !== undefined
      ? requirementLines(source)[requirementIndex] || '' : source.values[map.from] || '';
    const values = columns.get(map.to) || [];
    if (!values.includes(value)) values.push(value);
    columns.set(map.to, values);
  }
  return Object.fromEntries([...columns].map(([key, values]) => [key, values.filter(Boolean).join('\n')]));
}

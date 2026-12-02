import { createHash } from 'node:crypto';

/** Only server-computed fits enter this cache. View controls never change its key. */
export class FitCache<T> {
  private entries = new Map<string, T>();
  constructor(private limit = 8) {}
  key(project: string, owner: string, tool: string, keys: string[], defaults: Record<string, unknown>, settings: Record<string, unknown>) {
    return createHash('sha256').update(JSON.stringify([project, owner, tool, keys.map(key => [key, settings[key] ?? defaults[key]])])).digest('hex');
  }
  get(key: string) { return this.entries.get(key); }
  set(key: string, value: T) {
    this.entries.delete(key); this.entries.set(key, structuredClone(value));
    while (this.entries.size > this.limit) this.entries.delete(this.entries.keys().next().value!);
  }
}

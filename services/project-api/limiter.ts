import {CommandError} from '../../packages/fmea-domain/commands';

/**
 * Runs at most `limit` tasks at once, in arrival order. Up to `queued` more wait for a slot; beyond that a
 * request is refused as busy. A task whose signal aborts while waiting leaves the queue without running.
 */
export class Limiter {
  private running = 0;
  private waiting: {start: () => void; abandon: () => void}[] = [];
  constructor(private limit: number, private queued: number) {}
  get active() { return this.running; }
  get pending() { return this.waiting.length; }
  /** Changes the limits; waiting tasks start if the new limit allows. */
  configure(limit: number, queued: number) { this.limit = limit; this.queued = queued; this.next(); }
  run<T>(task: () => Promise<T>, signal?: AbortSignal): Promise<T> {
    if (signal?.aborted) return Promise.reject(new CommandError('Calculation cancelled.', 499));
    if (this.running < this.limit) return this.execute(task);
    if (this.waiting.length >= this.queued) return Promise.reject(new CommandError('The server is busy with other calculations. Try again in a minute.', 503));
    return new Promise<T>((accept, reject) => {
      const entry = {
        start: () => { signal?.removeEventListener('abort', entry.abandon); this.execute(task).then(accept, reject); },
        abandon: () => {
          const index = this.waiting.indexOf(entry);
          if (index >= 0) this.waiting.splice(index, 1);
          reject(new CommandError('Calculation cancelled.', 499));
        },
      };
      signal?.addEventListener('abort', entry.abandon, {once: true});
      this.waiting.push(entry);
    });
  }
  private async execute<T>(task: () => Promise<T>): Promise<T> {
    this.running++;
    try { return await task(); }
    finally { this.running--; this.next(); }
  }
  private next() {
    while (this.running < this.limit && this.waiting.length) this.waiting.shift()!.start();
  }
}

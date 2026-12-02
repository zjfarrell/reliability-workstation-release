import test from 'node:test';
import assert from 'node:assert/strict';
import {Limiter} from '../../services/project-api/limiter';

function deferred() {
  let resolve!: (value: string) => void, reject!: (error: Error) => void;
  const promise = new Promise<string>((accept, refuse) => { resolve = accept; reject = refuse; });
  return {promise, resolve, reject};
}

test('runs at most the limit at once and starts waiting tasks in order', async () => {
  const limiter = new Limiter(2, 5), tasks = [deferred(), deferred(), deferred(), deferred()], started: number[] = [];
  const results = tasks.map((task, index) => limiter.run(() => { started.push(index); return task.promise; }));
  assert.deepEqual(started, [0, 1]);
  assert.equal(limiter.active, 2);
  assert.equal(limiter.pending, 2);
  tasks[1].resolve('b');
  assert.equal(await results[1], 'b');
  assert.deepEqual(started, [0, 1, 2]);
  tasks[0].reject(new Error('failed'));
  await assert.rejects(results[0], /failed/);
  assert.deepEqual(started, [0, 1, 2, 3]);
  tasks[2].resolve('c'); tasks[3].resolve('d');
  assert.deepEqual(await Promise.all(results.slice(2)), ['c', 'd']);
  assert.equal(limiter.active, 0);
});

test('refuses work beyond the queue as busy', async () => {
  const limiter = new Limiter(1, 1), first = deferred();
  const running = limiter.run(() => first.promise);
  const waiting = limiter.run(async () => 'second');
  await assert.rejects(limiter.run(async () => 'third'), (error: Error & {status?: number}) => error.status === 503);
  first.resolve('first');
  assert.equal(await running, 'first');
  assert.equal(await waiting, 'second');
});

test('a cancelled request leaves the queue without running', async () => {
  const limiter = new Limiter(1, 4), first = deferred(), controller = new AbortController();
  let ran = false;
  const running = limiter.run(() => first.promise);
  const cancelled = limiter.run(async () => { ran = true; return 'never'; }, controller.signal);
  controller.abort();
  await assert.rejects(cancelled, /cancelled/);
  assert.equal(limiter.pending, 0);
  first.resolve('done');
  await running;
  assert.equal(ran, false);
  await assert.rejects(limiter.run(async () => 'late', controller.signal), /cancelled/);
});

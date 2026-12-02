import { spawn } from 'node:child_process';
import { availableParallelism, tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { CommandError } from '../../packages/fmea-domain/commands';
import { Limiter } from './limiter';
export const repositoryRoot = fileURLToPath(new URL('../../', import.meta.url));

/** Bounds the Python processes running at once across every request. The server sets its configured limits at start. */
export const pythonLimiter = new Limiter(Math.max(1, availableParallelism() - 1), 32);

/**
 * Runs one engine request in its own Python process. An error the engine reports about the request (exit code 2
 * with a message) is the caller's to fix and becomes a 422; anything else is a server fault.
 */
export function runPython<T>(input: unknown, args: string[] = [], signal?: AbortSignal, maxOutputBytes=32_000_000): Promise<T> {
  return pythonLimiter.run(() => spawnPython<T>(input, args, signal, maxOutputBytes), signal);
}

function spawnPython<T>(input: unknown, args: string[], signal: AbortSignal | undefined, maxOutputBytes: number): Promise<T> {
  return new Promise((accept, reject) => {
    const python = process.env.RELIABILITY_PYTHON || resolve(repositoryRoot, '.venv/bin/python');
    const child = spawn(python, ['-m', 'integration_bridge', ...args], {
      cwd: repositoryRoot, stdio: ['pipe', 'pipe', 'pipe'], signal,
      env: { ...process.env, MPLCONFIGDIR: process.env.MPLCONFIGDIR || join(tmpdir(), 'reliability-matplotlib'), OPENBLAS_NUM_THREADS: '1', OMP_NUM_THREADS: '1' },
    });
    const chunks: Buffer[] = []; let size = 0, stderr = '', settled = false;
    const fail = (error: Error) => { if (!settled) { settled = true; reject(error); } };
    const timeout = setTimeout(() => { child.kill('SIGKILL'); fail(new CommandError('Calculation exceeded the three-minute limit.', 504)); }, 180_000);
    child.stdout.on('data', (chunk: Buffer) => {
      size += chunk.length;
      if (size > maxOutputBytes) { child.kill('SIGKILL'); fail(new CommandError('Calculation response is too large.', 413)); return; }
      chunks.push(chunk);
    });
    child.stderr.on('data', (chunk: Buffer) => { stderr = (stderr + chunk.toString()).slice(-4000); });
    child.stdin.on('error', () => {});
    child.on('error', error => {
      clearTimeout(timeout);
      fail(error.name === 'AbortError' ? new CommandError('Calculation cancelled.', 499) : new Error('The calculation service could not start: ' + error.message));
    });
    child.on('close', code => {
      clearTimeout(timeout);
      if (settled) return;
      let response: {error?: unknown} | undefined;
      try { response = JSON.parse(Buffer.concat(chunks).toString()); } catch { response = undefined; }
      if (code === 0 && response && !response.error) { settled = true; accept(response as T); return; }
      if (code === 2 && response && typeof response.error === 'string') return fail(new CommandError(response.error, 422));
      if (stderr.trim()) console.error('Python calculation failed (exit ' + code + '):\n' + stderr.trim());
      fail(new Error('The calculation failed unexpectedly. The server log has the details.'));
    });
    child.stdin.end(args.length ? '' : JSON.stringify(input));
  });
}

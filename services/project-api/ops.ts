/**
 * Backup and restore for a workstation data directory.
 *
 *   node --import tsx services/project-api/ops.ts backup  <data directory> <new backup directory>
 *   node --import tsx services/project-api/ops.ts verify  <backup directory>
 *   node --import tsx services/project-api/ops.ts restore <backup directory> <new data directory>
 *
 * Backups may run while the server is up. Each project file is copied, then the copy is opened in a scratch
 * directory to prove it reads; a copy taken mid-write is retried. Restores go only into a new directory, so
 * a restore never overwrites live data: point the service at the restored directory once it is checked.
 */
import {copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {tmpdir} from 'node:os';
import {dirname, join, relative, resolve, sep} from 'node:path';
import {fileURLToPath} from 'node:url';
import {ProjectStore} from './store';
import {Projects} from './projects';

export type BackupEntry = {path: string; sha256: string; bytes: number; project_id: string; name: string; revisions: number};
export type Manifest = {format: 1; created_at: string; source: string; projects: BackupEntry[]};

const FILE = 'project.xitdb';
const sha256 = (bytes: Buffer) => createHash('sha256').update(bytes).digest('hex');

/** Project files in a data directory: the primary project, then each library project. */
export function projectFiles(dataDirectory: string): string[] {
  const files = existsSync(join(dataDirectory, FILE)) ? [FILE] : [];
  const library = join(dataDirectory, 'projects');
  if (existsSync(library)) {
    for (const entry of readdirSync(library, {withFileTypes: true})) {
      if (entry.isDirectory() && !entry.isSymbolicLink() && /^[a-zA-Z0-9-]{1,128}$/.test(entry.name) && existsSync(join(library, entry.name, FILE))) files.push(join('projects', entry.name, FILE));
    }
  }
  return files;
}

/** Opens a copy of a project file in a scratch directory and reports what it holds. */
function inspect(bytes: Buffer): {project_id: string; name: string; revisions: number} {
  const scratch = mkdtempSync(join(tmpdir(), 'rw-verify-'));
  let store: ProjectStore | undefined;
  try {
    writeFileSync(join(scratch, FILE), bytes, {mode: 0o600});
    store = new ProjectStore(scratch);
    const project = store.project();
    return {project_id: project.id, name: project.name, revisions: store.workspace().revision + 1};
  } finally { store?.close(); rmSync(scratch, {recursive: true, force: true}); }
}

function freshDirectory(path: string, purpose: string) {
  if (existsSync(path) && readdirSync(path).length) throw new Error(`${purpose} ${path} is not empty. Choose a new directory.`);
  mkdirSync(path, {recursive: true, mode: 0o700});
}

export function backup(dataDirectory: string, target: string): Manifest {
  const files = projectFiles(dataDirectory);
  if (!files.length) throw new Error(`No workstation projects in ${dataDirectory}.`);
  freshDirectory(target, 'Backup directory');
  const projects: BackupEntry[] = [];
  for (const path of files) {
    let attempt = 0, bytes: Buffer, details: ReturnType<typeof inspect> | undefined;
    for (;;) {
      bytes = readFileSync(join(dataDirectory, path));
      try { details = inspect(bytes); break; }
      catch (error) { if (++attempt >= 3) throw new Error(`${path} could not be read back after three copies: ${(error as Error).message}`); }
    }
    mkdirSync(dirname(join(target, path)), {recursive: true, mode: 0o700});
    writeFileSync(join(target, path), bytes, {mode: 0o600});
    projects.push({path: path.split(sep).join('/'), sha256: sha256(bytes), bytes: bytes.length, ...details});
  }
  const manifest: Manifest = {format: 1, created_at: new Date().toISOString(), source: resolve(dataDirectory), projects};
  writeFileSync(join(target, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n', {mode: 0o600});
  return manifest;
}

/** Checks every file against the manifest and opens it. */
export function verify(source: string): Manifest {
  const manifest = JSON.parse(readFileSync(join(source, 'manifest.json'), 'utf8')) as Manifest;
  if (manifest.format !== 1 || !Array.isArray(manifest.projects) || !manifest.projects.length) throw new Error('This is not a workstation backup.');
  for (const entry of manifest.projects) {
    const path = resolve(source, entry.path);
    if (relative(resolve(source), path).startsWith('..') || !/^(projects\/[a-zA-Z0-9-]{1,128}\/)?project\.xitdb$/.test(entry.path)) throw new Error(`Unexpected file in backup: ${entry.path}`);
    const bytes = readFileSync(path);
    if (bytes.length !== entry.bytes || sha256(bytes) !== entry.sha256) throw new Error(`${entry.path} does not match its checksum.`);
    const details = inspect(bytes);
    if (details.project_id !== entry.project_id) throw new Error(`${entry.path} holds a different project than recorded.`);
  }
  return manifest;
}

export function restore(source: string, target: string): Manifest {
  const manifest = verify(source);
  freshDirectory(target, 'Restore directory');
  for (const entry of manifest.projects) {
    mkdirSync(dirname(join(target, entry.path)), {recursive: true, mode: 0o700});
    copyFileSync(join(source, entry.path), join(target, entry.path));
  }
  // Open the restored library as the server would, then release it.
  new Projects(target).close();
  return manifest;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [command, first, second] = process.argv.slice(2);
  try {
    const manifest = command === 'backup' && first && second ? backup(first, second)
      : command === 'restore' && first && second ? restore(first, second)
      : command === 'verify' && first ? verify(first)
      : undefined;
    if (!manifest) {
      console.error('Usage: ops.ts backup <data directory> <new backup directory> | verify <backup directory> | restore <backup directory> <new data directory>');
      process.exit(2);
    }
    for (const entry of manifest.projects) console.log(`${entry.path}  ${entry.name}  ${entry.revisions} revisions  sha256 ${entry.sha256.slice(0, 12)}`);
    console.log(`${command === 'backup' ? 'Backed up' : command === 'restore' ? 'Restored' : 'Verified'} ${manifest.projects.length} project${manifest.projects.length === 1 ? '' : 's'}.`);
  } catch (error) {
    console.error((error as Error).message);
    process.exit(1);
  }
}

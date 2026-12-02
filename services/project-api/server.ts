import {existsSync,mkdtempSync,statSync,writeFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';
import { type Project, type Asset, type SavedReport, type SavedRun, type MissionProfile, type StateModel, STANDBY_STATES } from './store';
import { CommandError, isId, type Command } from '../../packages/fmea-domain/commands';
import { runPython, repositoryRoot, pythonLimiter } from './python';
import { loadConfig, type ServerConfig } from './config';
import { identify, type Principal } from './identity';
import { SECURITY_HEADERS, serveBuild } from './static';
import { Projects } from './projects';
import { FitCache } from './fit-cache';
import { reportContext } from './report-context';

type Job = { projectId:string; id: string; status: 'running' | 'complete' | 'failed' | 'cancelled'; hash: string; run?: SavedRun; error?: string; preview?: boolean; controller: AbortController; principal: string; finishedAt?: number };
/** Finished calculations stay pollable for an hour; the most recent 500 are kept. */
const JOB_RETENTION_MS = 60 * 60 * 1000, MAX_JOBS = 500;
/** Calculations one person may run at once; others queue behind the server's Python limit. */
const RUNNING_PER_PERSON = 2;
const json = (response: ServerResponse, status: number, value: unknown) => {
  response.writeHead(status, { ...SECURITY_HEADERS, 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
  response.end(JSON.stringify(value));
};
const download = (response: ServerResponse, mime: string, filename: string, content: Buffer) => {
  response.writeHead(200, { ...SECURITY_HEADERS, 'Content-Type': mime, 'Content-Disposition': `attachment; filename="${filename.replace(/["\\\r\n]/g, '_')}"`, 'Cache-Control': 'no-store' });
  response.end(content);
};
const finish = (job: Job, status: Job['status']) => { job.status = status; job.finishedAt = Date.now(); };
function prune(jobs: Map<string, Job>, now = Date.now()) {
  for (const [id, job] of jobs) if (job.finishedAt && now - job.finishedAt > JOB_RETENTION_MS) jobs.delete(id);
  const finished = [...jobs.values()].filter(job => job.finishedAt).sort((a, b) => a.finishedAt! - b.finishedAt!);
  while (jobs.size > MAX_JOBS && finished.length) jobs.delete(finished.shift()!.id);
}
/** Refuses a data directory that other host accounts can read or enter. */
function checkPrivate(directory: string) {
  if (process.platform === 'win32' || !existsSync(directory)) return;
  if (statSync(directory).mode & 0o077) throw new Error(`Other accounts on this host can read ${directory}. Run chmod 700 on it, owned by the service account.`);
}
async function body(request: IncomingMessage) {
  if (!request.headers['content-type']?.startsWith('application/json')) throw new CommandError('Use a JSON request.', 415);
  const chunks: Buffer[] = []; let size = 0;
  for await (const chunk of request) {
    size += chunk.length;
    if (size > 2_000_000) throw new CommandError('Request too large.', 413);
    chunks.push(chunk);
  }
  let value: unknown;
  try { value = JSON.parse(Buffer.concat(chunks).toString()); }
  catch { throw new CommandError('Invalid JSON request.'); }
  // Every route reads named fields, so anything but an object is refused here rather than failing inside a route.
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new CommandError('Send a JSON object.');
  return value as ReturnType<typeof JSON.parse>; // each route validates the fields it reads
}

export type ServerOptions = { directory?: string; port?: number; ui?: boolean | ServerConfig['ui']; config?: Partial<ServerConfig> };

export async function startServer(options: ServerOptions = {}) {
  const config = loadConfig(repositoryRoot, process.env, {
    ...options.config,
    ...(options.directory ? { dataDirectory: options.directory } : {}),
    ...(options.port !== undefined ? { port: options.port } : {}),
    ...(options.ui === false ? { ui: 'none' as const } : typeof options.ui === 'string' ? { ui: options.ui } : {}),
  });
  if (config.mode === 'server') checkPrivate(config.dataDirectory);
  pythonLimiter.configure(config.maxPython, config.maxQueued);
  const projects = new Projects(config.dataDirectory);
  const store=projects.primary;
  const jobs = new Map<string, Job>();
  const fits = new FitCache<SavedRun['result']>();
  type Tool = { id: string; name: string; owner: 'part' | 'system'; preview?: boolean; fit_keys?: string[]; values?: Record<string, unknown> };
  let toolCatalog: Promise<{ tools: Tool[] }> | undefined;
  const getTools = () => toolCatalog ??= runPython<{ tools: Tool[] }>(null, ['--tools']).catch(error => { toolCatalog = undefined; throw error; });
  let lifeConfig: Promise<{fit_keys:string[];values:Record<string,unknown>}> | undefined;
  const getLife = () => lifeConfig ??= runPython<{fit_keys:string[];values:Record<string,unknown>}>(null, ['--life']).catch(error => {lifeConfig=undefined;throw error;});
  const server = createServer();
  let vite: Awaited<ReturnType<typeof import('vite')['createServer']>> | undefined;
  try {
    if (config.ui === 'vite') {
      const { createServer: createViteServer } = await import('vite');
      vite = await createViteServer({ configFile: resolve(repositoryRoot, 'vite.config.ts'), server: { middlewareMode: true, hmr: { server } }, appType: 'spa' });
    }
    const handle = async (request: IncomingMessage, response: ServerResponse) => {
      try {
        const address = server.address();
        const port = typeof address === 'object' && address ? address.port : config.port;
        const local = [`127.0.0.1:${port}`, `localhost:${port}`];
        const hosts = [...local, ...config.publicOrigins.map(origin => new URL(origin).host)];
        const origins = [...local.map(host => 'http://' + host), ...config.publicOrigins];
        if (!hosts.includes(request.headers.host || '')) throw new CommandError('Invalid application host.', 403);
        const origin = request.headers.origin;
        if ((origin && !origins.includes(origin)) || request.headers['sec-fetch-site'] === 'cross-site') throw new CommandError('Invalid request origin.', 403);
        const url = new URL(request.url || '/', 'http://' + request.headers.host);
        const route = url.pathname;
        if (route === '/api/health') return json(response, 200, { status: 'ok', mode: config.mode });
        const actor: Principal = identify(request, config);
        if (route === '/api/me' && request.method === 'GET') return json(response, 200, { mode: config.mode, user: actor });
        const requestedProject=request.headers['x-workstation-project']||url.searchParams.get('project')||undefined;
        if(Array.isArray(requestedProject))throw new CommandError('Choose one project.');
        const store=projects.get(requestedProject);
        if(route==='/api/projects'&&request.method==='GET')return json(response,200,{projects:projects.list()});
        if(route==='/api/projects'&&request.method==='POST'){const input=await body(request);return json(response,200,{project:projects.create(input.name)});}
        if(['/api/projects/backup','/api/projects/legacy-backup'].includes(route)&&request.method==='POST'){
          if(request.headers['content-type']!=='application/octet-stream')throw new CommandError('Choose a workstation backup.',415);
          const chunks:Buffer[]=[];let size=0;for await(const chunk of request){size+=chunk.length;if(size>100_000_000)throw new CommandError('Use a backup up to 100 MB.',413);chunks.push(chunk);}
          const bytes=Buffer.concat(chunks);
          if(route.endsWith('legacy-backup')){const directory=mkdtempSync(join(tmpdir(),'rw-zip-'));try{const path=join(directory,'project.zip');writeFileSync(path,bytes,{mode:0o600});const imported=await runPython<{project:Project;runs:SavedRun[];reports:SavedReport[]}>({action:'import_archive',path},[],undefined,128_000_000);return json(response,200,{project:projects.import(imported)});}finally{rmSync(directory,{recursive:true,force:true});}}
          return json(response,200,{project:projects.importBytes(bytes)});
        }
        if(route==='/api/history'&&request.method==='GET')return json(response,200,{revisions:[{revision:0,description:'Initial project'},...store.workspace().events.map(({revision,description,at})=>({revision,description,at}))]});
        if(route==='/api/history/restore'&&request.method==='POST'){const input=await body(request);if(!isId(input.id)||!Number.isInteger(input.revision)||input.revision<0)throw new CommandError('Choose a saved project revision.');return json(response,200,{project:store.restoreInputs(input.revision,input.expected_revision,input.id,actor)});}
        if(route==='/api/projects/import'&&request.method==='POST'){const input=await body(request);const imported=await runPython<{project:Project;runs:SavedRun[];reports:SavedReport[]}>({action:'import_project',project_id:input.project_id},[],undefined,128_000_000);return json(response,200,{project:projects.import(imported)});}
        if(route==='/api/entities'&&request.method==='POST'){const input=await body(request);if(input.values?.model!==undefined)throw new CommandError('Choose a saved model through the model library.');if(input.values?.state_models!==undefined)throw new CommandError('Set warm, cold and off models on the Part\'s Overview tab.');return json(response,200,{project:store.editEntity(input,actor)});}
        if(route==='/api/models/pin'&&request.method==='POST'){const input=await body(request);const run=store.runs().find(r=>r.id===input.run_id);if(!run||run.owner.id!==input.part_id||!['life','alt'].includes(run.workspace||'life')||!run.result.fits[input.model])throw new CommandError('Choose a saved model belonging to this Part.');const models=await runPython<{sources:{run_id:string;model:string}[]}>({action:'mission_models',runs:[run]});if(!models.sources.some(s=>s.model===input.model))throw new CommandError('Choose a supported positive-lifetime model.');return json(response,200,{project:store.editEntity({id:input.id,kind:'part',entity_id:input.part_id,expected_revision:input.expected_revision,values:{model:{run_id:run.id,model:input.model}}},actor)});}
        if(route.startsWith('/api/assets/')&&request.method==='POST'){const collection=route.slice('/api/assets/'.length);if(!['datasets','analyses'].includes(collection))throw new CommandError('Unknown asset collection.');const input=await body(request);if(!isId(input.id)||!Number.isInteger(input.expected_version)||input.expected_version<0)throw new CommandError('A save ID and expected version are required.');if(!input.asset||typeof input.asset.workspace!=='string'||!['life','alt','alt_dual','repairable',...(await getTools()).tools.map(t=>t.id)].includes(input.asset.workspace))throw new CommandError('Choose a supported analysis type.');if(collection==='datasets'&&(!Array.isArray(input.asset.rows)||input.asset.rows.length>10000||input.asset.rows.some((r:unknown)=>!r||typeof r!=='object'||Array.isArray(r))))throw new CommandError('Provide at most 10,000 observation rows.');return json(response,200,{asset:store.saveAsset(collection as 'datasets'|'analyses',input.asset,input.expected_version,input.id,actor)});}
        if(route==='/api/datasets/config'&&request.method==='GET')return json(response,200,await runPython({action:'dataset_config'}));
        if(route==='/api/datasets/transform'&&request.method==='POST')return json(response,200,await runPython({...await body(request),action:'dataset_operation'}));
        if(route==='/api/handoffs'&&request.method==='POST'){
          const input=await body(request);if(!isId(input.id))throw new CommandError('A handoff identity is required.');
          const run=store.runs().find(r=>r.id===input.run_id);if(!run)throw new CommandError('Save the source result before creating linked work.');
          const project=store.project();const result=await runPython<{assets:{collection:'datasets'|'analyses';asset:Asset}[];analysis_id:string}>({action:'handoff',run,project:{parts:project.parts,systems:project.systems},operation:input.operation,kind:input.kind,group_ids:input.group_ids,model:input.model});
          return json(response,200,{analyses:store.saveLinkedAssets(result.assets,'handoff-'+input.id,createHash('sha256').update(JSON.stringify(input)).digest('hex'),actor)});
        }
        if (route === '/api/life-config' && request.method === 'GET') return json(response, 200, await getLife());
        if (['/api/system/context','/api/system/diagram'].includes(route) && request.method === 'POST') {
          const input = await body(request);
          const project=store.project();
          const references=JSON.stringify(input.dependencies||{});
          const sources=store.runs().filter(run=>references.includes(run.id)).map(({plot:_,tool_inputs:__,...run})=>({...run,condition:runCondition(project,run as SavedRun)}));
          return json(response,200,await runPython({action:route.endsWith('/diagram')?'system_diagram':'system_context',dependencies:input.dependencies,parts:project.parts,systems:project.systems,profiles:project.profiles||[],sources,mode:input.mode,selected:input.selected,run:store.runs().find(r=>r.id===input.run_id)||[...jobs.values()].find(j=>j.projectId===project.id&&j.run?.id===input.run_id)?.run}));
        }
        if (route === '/api/mechanism/context' && request.method === 'POST') {
          const input = await body(request);
          return json(response, 200, await runPython({action:'mechanism_context',settings:input.settings}));
        }
        if (['/api/mission-models','/api/models'].includes(route) && request.method === 'GET') {
          const catalog=await runPython<{sources:{run_id:string}[]}>({action:route==='/api/models'?'model_catalog':'mission_models',runs:store.runs().filter(run=>['life','alt','repairable','physics_mechanism'].includes(run.result.workspace as string||run.workspace||'life')).map(({plot:_,tool_inputs:__,...run})=>run)});
          const runs=new Map(store.runs().map(run=>[run.id,run]));
          return json(response,200,{...catalog,sources:catalog.sources.map(source=>({...source,condition:runCondition(store.project(),runs.get(source.run_id))}))});
        }
        if(route==='/api/models/state'&&request.method==='POST'){
          const input=await body(request);const project=store.project();
          const owner=[...project.parts,...project.systems].find(o=>o.id===input.part_id);
          if(!owner)throw new CommandError('Choose a Part or System in this project.');
          if(!STANDBY_STATES.includes(input.state))throw new CommandError('Choose the warm, cold or off state.');
          const value=input.value;let model:StateModel|null=null;
          if(value===null||value===undefined)model=null;
          else if(typeof value==='object'&&'estimate' in value){
            if(typeof value.estimate!=='number'||!Number.isFinite(value.estimate)||value.estimate<0||value.estimate>1)throw new CommandError('Enter a multiplier between 0 and 1.');
            if(typeof value.basis!=='string'||!value.basis.trim()||value.basis.length>500)throw new CommandError('Describe the basis for the estimate in at most 500 characters.');
            model={estimate:value.estimate,basis:value.basis.trim()};
          } else if(typeof value==='object'&&value.reference){
            const run=store.runs().find(r=>r.id===value.reference.run_id);
            if(!run||run.owner.id!==owner.id||!['life','alt'].includes(run.workspace||'life')||!run.result.fits[value.reference.model])throw new CommandError('Choose a saved Life Data or ALT model belonging to this item.');
            if(runCondition(project,run)!==input.state)throw new CommandError(`Choose an analysis marked as ${input.state==='off'?'off':input.state+' standby'} data.`);
            model={reference:{run_id:run.id,model:String(value.reference.model)}};
          } else throw new CommandError('Choose an estimate or a fitted model.');
          const current={...((owner as {state_models?:Record<string,StateModel>}).state_models||{})};
          if(model)current[input.state]=model;else delete current[input.state];
          return json(response,200,{project:store.editEntity({id:input.id,kind:project.parts.some(p=>p.id===owner.id)?'part':'system',entity_id:owner.id,expected_revision:input.expected_revision,values:{state_models:current}},actor)});
        }
        if (route === '/api/profiles' && request.method === 'GET') return json(response,200,{profiles:store.project().profiles||[]});
        if (route === '/api/profiles/transform' && request.method === 'POST') {
          const input=await body(request);
          return json(response,200,await runPython({...input,action:'profile_operation'}));
        }
        if (route === '/api/profiles' && request.method === 'POST') {
          const input=await body(request);
          if(!isId(input.id)||!Number.isInteger(input.expected_version)||input.expected_version<0)throw new CommandError('A profile save ID and expected version are required.');
          const result=await runPython<{profile:MissionProfile}>({action:'profile_operation',operation:'validate',profile:input.profile});
          return json(response,200,{profile:store.saveProfile(result.profile,input.owner_id,input.expected_version,'profile-'+input.id,actor)});
        }
        if (route === '/api/reports' && request.method === 'GET') return json(response,200,{reports:store.reports().map(({content:_,...report})=>report)});
        if (route.startsWith('/api/reports/') && request.method === 'GET') {
          const report=store.reports().find(r=>r.id===route.slice('/api/reports/'.length));
          if(!report)throw new CommandError('Saved report not found.',404);
          return download(response,report.mime,report.filename,Buffer.from(report.content,'base64'));
        }
        if ((route==='/api/reports/build'||route==='/api/reports/sections')&&request.method==='POST') {
          const input=await body(request),runs=store.runs();
          if(!Array.isArray(input.run_ids)||!input.run_ids.length||input.run_ids.length>100||new Set(input.run_ids).size!==input.run_ids.length)throw new CommandError('Choose 1–100 distinct saved results.');
          const selected:SavedRun[]=input.run_ids.map((id:unknown)=>{const run=runs.find(r=>r.id===id);if(!run)throw new CommandError('A selected result is unavailable in this project.');return run;});
          if(route.endsWith('/sections'))return json(response,200,await runPython({action:'artifact',runs:selected,format:'sections'}));
          for(const [key,limit] of [['title',150],['notes',20000]] as const)if(typeof input[key]!=='string'||input[key].length>limit)throw new CommandError('Enter a valid report '+key+'.');
          if(!input.title.trim()||!['pdf','html','zip'].includes(input.format)||typeof input.include_data!=='boolean'||typeof input.save!=='boolean')throw new CommandError('Choose a report title, format and data setting.');
          const executive:Record<string,string>={};
          for(const key of ['Purpose','Key results','Conclusions','Recommendations']){const value=input.executive?.[key]||'';if(typeof value!=='string'||value.length>20000)throw new CommandError('Keep report paragraphs within 20,000 characters.');executive[key]=value;}
          const section_options:Record<string,{chart:boolean;data:boolean;tables?:string[]}>={};
          for(const run of selected){const options=input.section_options?.[run.id];if(!options)continue;if(typeof options.chart!=='boolean'||typeof options.data!=='boolean'||(options.tables!==undefined&&(!Array.isArray(options.tables)||options.tables.some((s:unknown)=>typeof s!=='string'||s.length>200))))throw new CommandError('Choose valid report section options.');section_options[run.id]={chart:options.chart,data:options.data,tables:options.tables};}
          const options={title:input.title,notes:input.notes,format:input.format,include_data:input.include_data,executive,section_options};
          const hash=createHash('sha256').update(JSON.stringify({run_ids:input.run_ids,...options})).digest('hex');
          if(input.save&&!isId(input.id))throw new CommandError('A report ID is required.');
          const existing=input.save?store.reports().find(r=>r.id===input.id):undefined;
          if(existing&&existing.request_hash!==hash)throw new CommandError('That report ID belongs to different inputs.',409);
          const revision=store.workspace().revision;
          const artifact=existing||await runPython<{mime:string;filename:string;content:string}>({action:'artifact',runs:selected,project_name:store.project().name,context:reportContext(selected,runs),...options});
          if(input.save&&!existing)store.saveReport({id:input.id,created_at:new Date().toISOString(),title:input.title,run_ids:input.run_ids,input_revision:revision,format:input.format,request_hash:hash,options,...artifact},actor);
          return download(response,artifact.mime,artifact.filename,Buffer.from(artifact.content,'base64'));
        }
        if (route === '/api/tools' && request.method === 'GET') return json(response, 200, await getTools());
        if (route === '/api/project' && request.method === 'GET') return json(response, 200, { project: store.project(), revision: store.workspace().revision, runs: store.runs() });
        if (route === '/api/catalog' && request.method === 'GET') {
          const catalog = await runPython<{ projects: unknown[] }>(null, ['--catalog', resolve(repositoryRoot, 'projects')]);
          return json(response, 200, catalog);
        }
        if (route === '/api/workspace') {
          if (request.method === 'GET') {
            const revision = url.searchParams.has('revision') ? Number(url.searchParams.get('revision')) : -1;
            const workspace = store.workspace(revision);
            return json(response, 200, url.searchParams.has('head') ? { revision: workspace.revision } : workspace);
          }
          if (request.method === 'POST') return json(response, 200, store.commit(await body(request) as Command, actor.id, actor.name));
        }
        if (route === '/api/fmea/analyses' && request.method === 'POST') {
          const input = await body(request);
          const method = input.tool === 'life' ? {id: 'life', name: 'Life Data'} : (await getTools()).tools.find(tool => tool.id === input.tool);
          if (!method) throw new CommandError('Choose a supported analysis method.');
          const row = store.workspace().rows.find(row => row.id === input.rowId);
          const name = (method.name + ' · ' + (row?.values.item || row?.values.function || input.rowId)).slice(0, 100);
          const asset = store.startFmeaAnalysis({...input, name, system: ['system', 'system_allocation', 'system_comparison'].includes(input.tool)}, actor);
          return json(response, 200, {asset});
        }
        if (route === '/api/evidence' && request.method === 'POST') return json(response, 200, store.linkRun(await body(request), actor));
        if (route === '/api/export' && request.method === 'GET') {
          return download(response, 'application/octet-stream', 'reliability-project.xitdb', store.exportBytes());
        }
        const plotMatch=route.match(/^\/api\/runs\/([a-zA-Z0-9-]+)\/plot$/);
        if(plotMatch&&request.method==='GET'){const run=store.runs().find(r=>r.id===plotMatch[1]);if(!run)throw new CommandError('Saved result not found.',404);return json(response,200,run.plot&&(run.workspace!=='explorer'||(run.plot as {views?:unknown}).views)?{plot:run.plot}:await runPython({action:'saved_plot',run}));}
        const artifactMatch=route.match(/^\/api\/(runs|jobs)\/([a-zA-Z0-9-]+)\/artifact$/);
        if(artifactMatch && request.method==='GET') {
          const [,kind,id]=artifactMatch;
          const run=kind==='runs'?store.runs().find(r=>r.id===id):jobs.get(id)?.status==='complete'?jobs.get(id)?.run:undefined;
          if(!run||run.project_id!==store.project().id)throw new CommandError('Result unavailable. Wait for a completed calculation.',404);
          const format=url.searchParams.get('format')||'zip';
          if(!['zip','html','pdf'].includes(format))throw new CommandError('Choose ZIP, HTML or PDF.');
          const artifact=await runPython<{mime:string;filename:string;content:string}>({action:'artifact',runs:[run],format,project_name:store.project().name,title:run.analysis_name||'Reliability report'});
          return download(response,artifact.mime,artifact.filename,Buffer.from(artifact.content,'base64'));
        }
        if (route.startsWith('/api/calculations/') && request.method === 'POST') {
          const toolId = route.slice('/api/calculations/'.length);
          const spec: Tool | undefined = toolId === 'life' ? { id: 'life', name: 'Life Data', owner: 'part', preview: true, ...await getLife() } : (await getTools()).tools.find(t => t.id === toolId);
          if (!spec) throw new CommandError('Unknown calculation tool.', 404);
          const input = await body(request);
          if (!input || typeof input !== 'object' || !isId(input.id || '')) throw new CommandError('A calculation request ID is required.');
          if (input.preview !== undefined && (typeof input.preview !== 'boolean' || !('preview' in spec && spec.preview))) throw new CommandError('Preview is unavailable for this tool.');
          const hash = createHash('sha256').update(JSON.stringify(toolId === 'life' ? input : { toolId, input })).digest('hex');
          const prior = jobs.get(input.id);
          if (prior) {
            if (prior.projectId!==store.project().id || prior.hash !== hash) throw new CommandError('That request ID belongs to different inputs.', 409);
            return json(response, 200, { id: prior.id, status: prior.status, run: prior.run, error: prior.error });
          }
          const saved = store.runs().find(run => run.request_id === input.id);
          if (saved) {
            if (saved.request_hash !== hash) throw new CommandError('That request ID belongs to different inputs.', 409);
            return json(response, 200, { id: input.id, status: 'complete', run: saved });
          }
          if ([...jobs.values()].filter(job => job.status === 'running' && job.principal === actor.id).length >= RUNNING_PER_PERSON) throw new CommandError('You have two calculations running. Wait for one to finish.', 429);
          const project = store.project();
          const systemOnly=['system','system_allocation','system_comparison'].includes(toolId);
          const owner = (systemOnly ? project.systems : [...project.parts,...project.systems]).find(owner => owner.id === (input.owner_id || input.part_id));
          if (!owner) throw new CommandError('Choose an owner in the current project.');
          const ownerKind=project.parts.some(p=>p.id===owner.id)?'part':'system';
          if (input.name !== undefined && (typeof input.name !== 'string' || input.name.length > 100)) throw new CommandError('Keep the result name within 100 characters.');
          const dependencies = input.dependencies || {};
          const referenced = new Set<string>();
          const collect = (value: unknown, depth = 0) => {
            if (depth > 24) throw new CommandError('Calculation dependencies are too deeply nested.');
            if (!value || typeof value !== 'object') return;
            for (const [key, child] of Object.entries(value)) {
              if (key === 'run_id' && typeof child === 'string') referenced.add(child);
              else if (key === 'designs' && Array.isArray(child)) child.forEach(id => referenced.add(id));
              else collect(child, depth + 1);
            }
          };
          collect(dependencies);
          const sources = [...referenced].map(id => {
            const run = store.runs().find(r => r.id === id);
            if (!run || run.project_id !== project.id) throw new CommandError('A referenced saved result is unavailable in this project.');
            return {...run, condition: runCondition(project, run)};
          });
          const fitKey = spec.fit_keys && (toolId !== 'life' || input.settings?.rows) ? fits.key(project.id, owner.id, toolId, spec.fit_keys, spec.values || {}, input.settings || {}) : undefined;
          const dataset=input.dataset_ref?project.datasets?.find(d=>d.id===input.dataset_ref.id&&d.revision===input.dataset_ref.revision):undefined;
          if(input.dataset_ref&&!dataset)throw new CommandError('Dataset version not found in this project.');
          const analysis=input.analysis_id?project.analyses?.filter(a=>a.id===input.analysis_id).at(-1):undefined;
          if(input.analysis_id&&(!analysis||analysis.owner_id!==owner.id||!(analysis.workspace===toolId||toolId==='alt'&&analysis.workspace==='alt_dual')))throw new CommandError('Choose an analysis belonging to this owner and workspace.');
          const requestInput = {
            schema: 1, request_id: input.id, project_id: project.id,
            analysis_id: analysis?.id || toolId + '-' + owner.id, dataset_id: 'dataset-' + input.id,
            input_revision: store.workspace().revision, owner: { kind: ownerKind, id: owner.id, name: owner.name, number: owner.number, revision: owner.revision },
            dataset, rows: input.rows, settings: input.settings, engineering_evidence: input.engineering_evidence, name: input.name, dependencies, sources,
            ...(fitKey && fits.get(fitKey) ? {cached_result: fits.get(fitKey)} : {}),
            ...(toolId !== 'life' ? { tool: toolId, name: input.name, dependencies, sources, parts: project.parts, systems: project.systems, profiles: project.profiles || [], missions: project.missions || [], subsystem_latest: subsystemLatest(dependencies, store.runs(), owner.id) } : {}),
          };
          const job: Job = { projectId:project.id, id: input.id, status: 'running', hash, preview: input.preview === true, controller: new AbortController(), principal: actor.id };
          prune(jobs);
          jobs.set(job.id, job);
          void runPython<{ run: SavedRun }>(requestInput, [], job.controller.signal).then(({ run }) => {
            if (job.status !== 'running') return;
            run.request_id = input.id; run.request_hash = hash;
            if (analysis?.fmea_origin) run.fmea_origin = structuredClone(analysis.fmea_origin);
            if (!job.preview) store.saveRun(run, 'calculation-' + job.id, actor.id, actor.name);
            if (fitKey) fits.set(fitKey, run.result);
            job.run = run; finish(job, 'complete');
          }).catch(error => { if (job.status === 'running') { job.error = (error as Error).message; finish(job, 'failed'); } });
          return json(response, 202, { id: job.id, status: job.status });
        }
        if (route.startsWith('/api/jobs/')) {
          const saving = route.endsWith('/save');
          const id = route.slice('/api/jobs/'.length, saving ? -5 : undefined), job = jobs.get(id);
          if(job&&job.projectId!==store.project().id)throw new CommandError('Calculation belongs to another project.',404);
          if (!job) {
            const run = store.runs().find(run => run.request_id === id);
            if (run && (request.method === 'GET' || (saving && request.method === 'POST'))) return json(response, 200, { id, status: 'complete', run });
            throw new CommandError('Calculation not found. It may have been interrupted by a restart.', 404);
          }
          if (saving && request.method === 'POST') {
            if (job.status !== 'complete' || !job.run) throw new CommandError('Wait for a valid preview before saving.', 409);
            store.saveRun(job.run, 'calculation-' + job.id, actor.id, actor.name);
            job.preview = false;
            return json(response, 200, { id, status: job.status, run: job.run });
          }
          if (request.method === 'DELETE' && job.status === 'running') { finish(job, 'cancelled'); job.controller.abort(); }
          if (request.method === 'DELETE' && job.preview) jobs.delete(id);
          if (!['GET', 'DELETE'].includes(request.method || '')) throw new CommandError('Method not allowed.', 405);
          return json(response, 200, { id, status: job.status, run: job.run, error: job.error });
        }
        if (route.startsWith('/api/')) throw new CommandError('Endpoint not found.', 404);
        if (config.ui === 'dist') return serveBuild(config.distDirectory, request, response);
        if (vite) vite.middlewares(request, response, () => json(response, 404, { error: 'Page not found.' }));
        else json(response, 404, { error: 'Page not found.' });
      } catch (error) {
        if (response.headersSent) { response.destroy(); return; }
        if (error instanceof CommandError) return json(response, error.status, { error: error.message, detail: error.detail });
        // Unexpected faults are logged here, not sent: messages can carry paths and internals.
        const reference = createHash('sha256').update(String(Date.now()) + Math.random()).digest('hex').slice(0, 10);
        console.error(`[${reference}] ${request.method} ${request.url}:`, error);
        json(response, 500, { error: config.mode === 'server' ? `Unexpected server error (reference ${reference}).` : (error as Error).message });
      }
    };
    server.on('request', (request, response) => { void handle(request, response); });
    server.requestTimeout = 300_000;
    server.headersTimeout = 60_000;
    await new Promise<void>((accept, reject) => { server.once('error', reject); server.listen(config.port, config.host, accept); });
    const address = server.address();
    const port = typeof address === 'object' && address ? address.port : config.port;
    const host = config.host.includes(':') ? `[${config.host}]` : config.host === '0.0.0.0' ? '127.0.0.1' : config.host;
    return { url: `http://${host}:${port}`, store, config, close: async () => {
      for (const job of jobs.values()) { if (job.status === 'running') { finish(job, 'cancelled'); job.controller.abort(); } }
      await vite?.close();
      server.closeAllConnections();
      await new Promise<void>((accept, reject) => server.close(error => error ? reject(error) : accept()));
      projects.close();
    } };
  } catch (error) { await vite?.close(); projects.close(); throw error; }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const application = await startServer();
  const {mode, publicOrigins} = application.config;
  console.log(mode === 'server' ? `Reliability Workstation · Server mode on ${application.url} for ${publicOrigins.join(', ')}` : `Reliability Workstation · Local: ${application.url}`);
  for (const signal of ['SIGINT', 'SIGTERM'] as const) process.once(signal, () => { void application.close().then(() => process.exit(0)); });
}

type DesignNode={id?:string;kind?:string;system_id?:string;source?:string;reference?:{run_id?:string;model?:string};children?:DesignNode[];subsystem?:{system_id?:string}};
const designNodes=(node:DesignNode|undefined):DesignNode[]=>node&&typeof node==='object'?[node,...(Array.isArray(node.children)?node.children.flatMap(designNodes):[])]:[];
/**
 * The newest saved source for each subsystem block, recorded with the result so reports can say whether
 * a pin was current when calculated. Designs that contain the owner are skipped, as in the editor.
 */
function subsystemLatest(dependencies:Record<string,unknown>,runs:SavedRun[],ownerId:string){
  const latest:Record<string,{run_id:string;created_at:string;analysis_name?:string}>={};
  const newest=(list:SavedRun[])=>[...list].sort((a,b)=>b.created_at.localeCompare(a.created_at))[0];
  for(const node of designNodes(dependencies.tree as DesignNode)){
    if(node.kind!=='subsystem'||!node.id||!node.system_id||!node.reference?.run_id)continue;
    const pinned=runs.find(run=>run.id===node.reference!.run_id);
    const candidate=node.source==='model'
      ?pinned&&newest(runs.filter(run=>run.owner.id===node.system_id&&run.analysis_id===pinned.analysis_id&&run.result.fits?.[node.reference!.model||'']))
      :newest(runs.filter(run=>run.owner.id===node.system_id&&run.workspace==='system'&&!designNodes((run.settings as {tree?:DesignNode}).tree).some(entry=>entry.subsystem?.system_id===ownerId)));
    if(candidate)latest[node.id]={run_id:candidate.id,created_at:candidate.created_at,analysis_name:candidate.analysis_name};
  }
  return latest;
}

/** The state a saved fit's data was taken in, from its analysis; unmarked analyses are operating data. */
export function runCondition(project: Project, run: SavedRun | undefined): string {
  const analysis = run ? (project.analyses || []).filter(a => a.id === run.analysis_id).at(-1) : undefined;
  return typeof analysis?.condition === 'string' ? analysis.condition : 'operating';
}

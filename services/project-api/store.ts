import {evidenceScope, type FmeaOrigin} from '../../packages/fmea-domain/analysis-context';
import { mkdirSync, readFileSync, writeFileSync, openSync, closeSync, unlinkSync, fsyncSync } from 'node:fs';
import { join } from 'node:path';
import { createHash } from 'node:crypto';
import { CoreBufferedFile, Database, Hasher, WriteArrayList, WriteHashMap, ReadHashMap, Bytes } from 'xitdb';
import type { Workspace } from '../../packages/fmea-domain/schema';
import { seedWorkspace } from '../../packages/fmea-domain/seed';
import { upgradeWorkspace } from '../../packages/fmea-domain/auto-sync';
import {writeConnectedField,reconcile} from '../../packages/fmea-domain/auto-sync';
import { completeProcessExample } from '../../packages/fmea-domain/example-upgrade';
import { completeSoftwareExample } from '../../packages/fmea-domain/software-upgrade';
import { applyCommand, CommandError, isId, type Command } from '../../packages/fmea-domain/commands';
import { readWorkspace, writeWorkspace } from '../../packages/fmea-domain/xit-store';
import { LOCAL_USER, type Principal } from './identity';

/** How an item degrades while warm or cold: an estimate on the operating rate, or a fit to data taken in that state. */
export type StateModel = {estimate: number; basis: string} | {reference: {run_id: string; model: string}};
/** States with their own model: warm and cold (dormant, still available) and Off (not available). */
export const STANDBY_STATES = ['warm', 'cold', 'off'];
/** The conditions an analysis's data can be taken in. */
export const CONDITIONS = ['operating', 'warm', 'cold', 'off'];
export type Part = { id: string; name: string; number: string; revision: string; description: string; model: Record<string,unknown>|null; state_models?: Partial<Record<'warm'|'cold'|'off', StateModel>>; profiles?: PartProfile[]; archived?:boolean };
/** How a Part runs one library profile: each column scaled then offset, or another profile in its place. */
export type ProfileAdjustment = {scale:number;offset:number};
export type PartProfile = {profile_id:string;adjust?:Record<string,ProfileAdjustment>;replace?:string};
export const MAX_PART_PROFILES = 50;
export type Project = {
  id: string; name: string; parts: Part[];
  systems: { id: string; name: string; number: string; revision: string; description?:string; state_models?: Partial<Record<'warm'|'cold'|'off', StateModel>>; archived?:boolean }[];
  fmea: { id: string; system_id: string; family_parts: Record<string, string>; design_parts?: Record<string, string> };
  /** The System the project's mission is evaluated for. Defaults to the FMEA system when unset. */
  top_system_id?: string;
  source: string;
  profiles?: MissionProfile[];
  /** Missions: timelines of phases, each with a profile from the library and the mode the design runs in. */
  missions?: ProjectMission[];
  datasets?: Asset[];
  analyses?: Asset[];
  legacy_document?: Record<string,unknown>;
  receipts?:Record<string,string>;
};
export type Asset={fmea_origin?:FmeaOrigin;id:string;name:string;workspace:string;revision:number;owner_id?:string;rows?:Record<string,unknown>[];settings?:Record<string,unknown>;view?:Record<string,unknown>;dependencies?:Record<string,unknown>;[key:string]:unknown};
/** A mission phase. `mode` names the mode a design runs in; unset, it is the phase's own name. */
export type MissionPhase = {id:string;name:string;duration:number;unit:string;profile_id:string|null;mode?:string};
/** A mission any System can be evaluated for. `version` counts changes to its phases, so results can pin it. */
/** What a mission must achieve: reliability through its last phase, as a fraction. Results are compared with it; it does not change them. */
export type MissionRequirement = {reliability:number};
export type ProjectMission = {id:string;name:string;number:string;revision:string;description?:string;archived?:boolean;version:number;phases:MissionPhase[];requirement?:MissionRequirement|null};
export const MISSION_UNITS = ['hours','days','months','years','cycles','minutes','seconds'];
export const MAX_PHASES = 20;
export type MissionProfile = {id:string;revision:number;name:string;unit:string;channels:{name:string;type:string;unit:string;role:string;custom_unit?:string}[];rows:Record<string,string|number|null>[];owner_id?:string;draft?:boolean;save_command?:string;request_hash?:string};
export type SavedRun = {
  id: string; project_id: string; created_at: string; analysis_id: string;
  owner: { kind: 'part' | 'system'; id: string; name?: string };
  workspace?: string; analysis_name?: string; fmea_origin?: FmeaOrigin;
  input_revision: number; settings: { unit: string; models: string[]; confidence: number; [key: string]: unknown };
  result: { fits: Record<string, { parameters: Record<string, number>; quantiles: { columns: string[]; data: unknown[][] } }>; notices: string[]; build_provenance: unknown; [key: string]: unknown };
  [key: string]: unknown;
};
export type HistoryMoment={workspace:Workspace;project:Project;runs:SavedRun[];reports:SavedReport[]};
export type SavedReport = {id:string;created_at:string;title:string;run_ids:string[];input_revision:number;format:string;mime:string;filename:string;content:string;request_hash:string;options:Record<string,unknown>};
const decode = (cursor: NonNullable<ReturnType<ReadHashMap['getCursor']>>) => JSON.parse(new TextDecoder().decode(cursor.readBytes(64 * 1024 * 1024)));
const stableId = (value: string) => createHash('sha256').update(value).digest('hex').slice(0,24);

/** One live writer process per directory. A dead writer's lock can be reclaimed. */
function acquireLock(directory: string) {
  const lock = join(directory, 'writer.lock');
  const recovery = join(directory, 'writer-recovery.lock');
  const claim = () => {
    const fd = openSync(lock, 'wx', 0o600);
    try { writeFileSync(fd, JSON.stringify({ pid: process.pid })); fsyncSync(fd); }
    finally { closeSync(fd); }
  };
  try { claim(); }
  catch (error) {
    if ((error as NodeJS.ErrnoException).code !== 'EEXIST') throw error;
    let guard: number;
    try { guard = openSync(recovery, 'wx', 0o600); }
    catch { throw new Error('Project recovery is already in progress.'); }
    try {
      const owner = JSON.parse(readFileSync(lock, 'utf8')) as { pid: number };
      if (!Number.isInteger(owner.pid) || owner.pid <= 0) throw new Error('Invalid writer lock; inspect recovery before opening this project.');
      let alive = true;
      try { process.kill(owner.pid, 0); }
      catch (e) { if ((e as NodeJS.ErrnoException).code === 'ESRCH') alive = false; else throw e; }
      if (alive) throw new Error('This project is already open in another application process.');
      unlinkSync(lock);
      claim();
    } finally { closeSync(guard); unlinkSync(recovery); }
  }
  return () => unlinkSync(lock);
}

export class ProjectStore {
  private core!: CoreBufferedFile;
  private history!: WriteArrayList;
  private release: () => void;
  private closed = false;
  constructor(readonly directory: string, initialProject?: {project:Project;runs?:SavedRun[];reports?:SavedReport[];history?:HistoryMoment[]}) {
    mkdirSync(directory, { recursive: true, mode: 0o700 });
    this.release = acquireLock(directory);
    try {
      this.core = new CoreBufferedFile(join(directory, 'project.xitdb'));
      this.history = new WriteArrayList(new Database(this.core, new Hasher('SHA-256')).rootCursor());
      if (this.history.count() === 0) {
        const initial:Workspace = initialProject?{revision:0,rows:[],links:[],events:[],evidence:[],baselines:[],sharedFields:[],syncVersion:1,exampleVersion:1,softwareExampleVersion:1}:seedWorkspace();
        if(initialProject?.history){for(const moment of initialProject.history)this.append(moment.workspace,moment.project,undefined,moment.runs,moment.reports);}
        else this.append(initial, initialProject?.project||this.makeProject(initial),undefined,initialProject?.runs,initialProject?.reports);
      }
      // A process can stop between seed upgrades; resume only the missing, idempotent steps.
      for (const upgrade of [upgradeWorkspace, completeProcessExample, completeSoftwareExample]) {
        const previous = this.workspace(), next = upgrade(previous);
        if (next !== previous) this.append(next, this.makeProject(next, this.project()), previous);
      }
    } catch (error) { this.core?.[Symbol.dispose](); this.release(); throw error; }
  }
  private makeProject(state: Workspace, previous?: Project): Project {
    const project: Project = previous ? structuredClone(previous) : {
      id: 'threadline-thermal-management', name: 'Thermal management', parts: [],
      systems: [{ id: 'system-threadline-tm200', name: 'Thermal management module', number: 'TM-200', revision: '' }],
      fmea: { id: 'fmea-threadline-tm200', system_id: 'system-threadline-tm200', family_parts: {}, design_parts: {} },
      source: 'Synthetic FMEA example; separate from existing Workstation projects',
    };
    project.fmea.design_parts ??= {};
    for (const row of state.rows.filter(row => row.kind === 'DFMEA' && !row.retired)) {
      const family = row.familyId || 'ENTRY-' + row.id;
      const id = project.fmea.design_parts[row.id] || project.fmea.family_parts[family] || 'part-' + stableId('threadline:' + row.id);
      let part = project.parts.find(part => part.id === id);
      if (!part && !row.values.item) continue;
      if (!part) {
        part = { id, name: row.values.item, number: row.values.itemId, revision: '', description: '', model: null };
        project.parts.push(part);
      }
      // Labels are editable; existing entity identities and saved references survive blank labels.
      part.name = row.values.item; part.number = row.values.itemId;
      project.fmea.family_parts[family] = id;
      project.fmea.design_parts[row.id] = id;
    }
    return project;
  }
  private moment(revision = -1) {
    if (!Number.isInteger(revision) || revision < -1 || revision >= this.history.count()) throw new CommandError('Revision not found.', 404);
    const cursor = this.history.getCursor(revision);
    if (!cursor) throw new Error('Project is empty.');
    return new ReadHashMap(cursor);
  }
  workspace(revision = -1): Workspace { return readWorkspace(this.moment(revision).getCursor('fmea')!); }
  project(revision = -1): Project { return decode(this.moment(revision).getCursor('project')!); }
  runs(revision = -1): SavedRun[] {
    const moment = this.moment(revision);
    const ids: string[] = decode(moment.getCursor('runIds')!);
    const runs = new ReadHashMap(moment.getCursor('runs')!);
    return ids.map(id => decode(runs.getCursor(id)!));
  }
  reports(revision = -1): SavedReport[] {
    const moment=this.moment(revision),ids=moment.getCursor('reportIds'),entries=moment.getCursor('reports');
    if(!ids||!entries)return [];
    const reports=new ReadHashMap(entries);
    return (decode(ids) as string[]).map(id=>decode(reports.getCursor(id)!));
  }
  saveAsset(collection:'datasets'|'analyses',asset:Asset,expectedVersion:number,commandId:string,actor:Principal=LOCAL_USER):Asset {
    const before=this.workspace(),project=this.project(),items=project[collection]||[];
    const previous=items.filter(a=>a.id===asset.id).at(-1);
    const hash=createHash('sha256').update(JSON.stringify({collection,asset,expectedVersion})).digest('hex');
    if(project.receipts?.[commandId]){if(project.receipts[commandId]!==hash)throw new CommandError('That save ID belongs to different inputs.',409);return items.find(a=>a.save_command===commandId)!;}
    if(!isId(asset.id, 128)||typeof asset.name!=='string'||!asset.name.trim()||asset.name.length>100)throw new CommandError('Provide an asset identity and name.');
    if((previous?.revision||0)!==expectedVersion)throw new CommandError('This item has a newer version. Reload before saving.',409);
    if(asset.owner_id&&![...project.parts,...project.systems].some(o=>o.id===asset.owner_id))throw new CommandError('Choose an owner in this project.');
    const origin = asset.fmea_origin || previous?.fmea_origin;
    if (origin) {
      const row = before.rows.find(row => row.id === origin.rowId);
      const partId = project.fmea.family_parts[row?.familyId || ''];
      if (!row || origin.studyId !== project.fmea.id || origin.partId !== partId ||
          (asset.owner_id !== partId && asset.owner_id !== project.fmea.system_id)) {
        throw new CommandError('The FMEA origin does not belong to this analysis scope.');
      }
    }
    // Analysis editors that do not show the data condition keep the one already set.
    const condition = 'condition' in asset ? asset.condition : previous?.condition;
    if (condition !== undefined && (collection !== 'analyses' || !CONDITIONS.includes(condition as string))) throw new CommandError('Choose operating, warm standby, cold standby or off data.');
    const saved={...structuredClone(asset),...(origin ? {fmea_origin: origin} : {}),...(condition !== undefined ? {condition} : {}),revision:expectedVersion+1,save_command:commandId};
    project[collection]=[...items,saved];project.receipts={...project.receipts,[commandId]:hash};
    const next=structuredClone(before);next.revision++;next.events.push({id:'EV-'+next.revision,revision:next.revision,principal:actor.id,author:actor.name,at:new Date().toISOString(),description:'Saved '+(collection==='datasets'?'dataset':'analysis')+' · '+asset.name,commandId,changes:[{field:'Version',before:previous?String(previous.revision):'',after:String(saved.revision)}]});
    this.append(next,project,before);return saved;
  }
  cloneHistory(identity:string):HistoryMoment[] {
    const seenRuns=new Set<string>(),seenReports=new Set<string>();
    return Array.from({length:this.history.count()},(_,revision)=>{
      const project=this.project(revision);project.source='Imported copy of '+project.id;project.id=identity;
      const runs=this.runs(revision).filter(r=>!seenRuns.has(r.id)).map(r=>{seenRuns.add(r.id);return {...r,project_id:identity,source_project_id:r.project_id};});
      const reports=this.reports(revision).filter(r=>!seenReports.has(r.id));reports.forEach(r=>seenReports.add(r.id));
      return {project,workspace:this.workspace(revision),runs,reports};
    });
  }
  restoreInputs(revision:number,expectedRevision:number,commandId:string,actor:Principal=LOCAL_USER):Project {
    const before=this.workspace();if(before.events.some(e=>e.commandId===commandId))return this.project();
    if(expectedRevision!==before.revision)throw new CommandError('Project changed. Reload before restoring.',409);
    const next=structuredClone(this.workspace(revision)),historical=this.project(revision),current=this.project();
    historical.parts=[...historical.parts,...current.parts.filter(item=>!historical.parts.some(old=>old.id===item.id)).map(item=>({...item,archived:true}))];
    historical.systems=[...historical.systems,...current.systems.filter(item=>!historical.systems.some(old=>old.id===item.id)).map(item=>({...item,archived:true}))];
    historical.missions=[...(historical.missions||[]),...(current.missions||[]).filter(item=>!(historical.missions||[]).some(old=>old.id===item.id)).map(item=>({...item,archived:true}))];
    for(const kind of ['datasets','analyses','profiles'] as const){
      const all=(current[kind]||[]) as Asset[],old=(historical[kind]||[]) as Asset[];
      const desired=new Map(old.map(a=>[a.id,a]));const latest=new Map(all.map(a=>[a.id,a]));
      historical[kind]=[...all,...[...latest].map(([id,last])=>({...structuredClone(desired.get(id)||last),revision:last.revision+1,...(!desired.has(id)?{archived:true}:{})}))] as never;
    }
    historical.receipts=current.receipts;next.revision=before.revision+1;next.events=[...before.events,{id:'EV-'+next.revision,revision:next.revision,principal:actor.id,author:actor.name,at:new Date().toISOString(),description:'Restored project inputs from revision '+revision,commandId,changes:[{field:'Project inputs',before:String(before.revision),after:String(revision)}]}];
    this.append(next,historical,before);return this.project();
  }
  saveLinkedAssets(items:{collection:'datasets'|'analyses';asset:Asset}[],commandId:string,requestHash:string,actor:Principal=LOCAL_USER):Asset[] {
    const before=this.workspace(),project=this.project();
    if(project.receipts?.[commandId]){if(project.receipts[commandId]!==requestHash)throw new CommandError('That handoff identity belongs to different inputs.',409);return (project.analyses||[]).filter(a=>a.save_command===commandId);}
    const owners=new Set([...project.parts,...project.systems].map(o=>o.id));
    for(const {collection,asset} of items){if(!['datasets','analyses'].includes(collection)||!asset.owner_id||!owners.has(asset.owner_id)||(project[collection]||[]).some(a=>a.id===asset.id))throw new CommandError('Linked work has an invalid owner or identity.');project[collection]=[...(project[collection]||[]),{...asset,revision:1,save_command:commandId}];}
    project.receipts={...project.receipts,[commandId]:requestHash};const next=structuredClone(before);next.revision++;next.events.push({id:'EV-'+next.revision,revision:next.revision,principal:actor.id,author:actor.name,at:new Date().toISOString(),description:'Created linked analysis work',commandId,changes:items.filter(i=>i.collection==='analyses').map(({asset})=>({field:'Analysis',before:'',after:asset.name}))});this.append(next,project,before);return (project.analyses||[]).filter(a=>a.save_command===commandId);
  }
  editEntity(input:{id:string;kind:'part'|'system'|'mission'|'project';entity_id:string;expected_revision:number;values:Record<string,unknown>},actor:Principal=LOCAL_USER):Project {
    const before=this.workspace(),project=this.project(),hash=createHash('sha256').update(JSON.stringify(input)).digest('hex');
    if(project.receipts?.[input.id]){if(project.receipts[input.id]!==hash)throw new CommandError('That edit ID belongs to different inputs.',409);return project;}
    if(input.expected_revision!==before.revision)throw new CommandError('The project changed. Reload before saving this edit.',409);
    if(!isId(input.id)||!isId(input.entity_id, 128)||!['part','system','mission','project'].includes(input.kind))throw new CommandError('Choose a project, Part, System or mission.');
    if(input.kind==='project'&&input.entity_id!==project.id)throw new CommandError('Project not found.',404);
    const allowed=input.kind==='project'?['name','top_system_id']:input.kind==='mission'?['name','number','revision','description','archived','phases','requirement']:['name','number','revision','description','archived','model','state_models',...(input.kind==='part'?['profiles']:[])];
    if(!input.values||typeof input.values!=='object'||Array.isArray(input.values)||!Object.keys(input.values).length)throw new CommandError('Choose the item fields to change.');
    if(Object.keys(input.values).some(k=>!allowed.includes(k)))throw new CommandError('Unsupported item fields.');
    for(const [key,value] of Object.entries(input.values)){
      if(key==='archived'){if(typeof value!=='boolean')throw new CommandError('Choose active or archived.');}
      else if(key==='top_system_id'){if(!project.systems.some(s=>s.id===value&&!s.archived))throw new CommandError('Choose an active System as the top-level system.');}
      else if(key==='phases')validatePhases(value,project);
      else if(key==='requirement'){if(value!==null&&(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).join()!=='reliability'||typeof (value as MissionRequirement).reliability!=='number'||!((value as MissionRequirement).reliability>0&&(value as MissionRequirement).reliability<1)))throw new CommandError('Enter a required reliability between 0 and 100%.');}
      else if(key==='profiles')validatePartProfiles(value,project);
      else if(key==='state_models'){if(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).some(k=>!STANDBY_STATES.includes(k)))throw new CommandError('Unsupported state models.');}
      else if(key!=='model'&&(typeof value!=='string'||value.length>(key==='description'?2000:100)||key==='name'&&!value.trim()))throw new CommandError('Enter a name and keep item details within their length limits.');
    }
    const items:{id:string;name:string}[]=input.kind==='part'?project.parts:input.kind==='mission'?(project.missions||=[]):project.systems;
    let entity:Record<string,unknown>|undefined=input.kind==='project'?project as unknown as Record<string,unknown>:items.find(o=>o.id===input.entity_id);
    const created=!entity;
    if(!entity){if(input.kind==='project')throw new CommandError('Project not found.');entity={id:input.entity_id,name:'',number:'',revision:'',description:'',...(input.kind==='part'?{model:null}:input.kind==='mission'?{version:0,phases:[]}:{})};items.push(entity as Part);}
    const old=structuredClone(entity);Object.assign(entity,input.values);
    if(input.kind==='mission'&&(created||'phases' in input.values&&JSON.stringify(old.phases)!==JSON.stringify(entity.phases)))entity.version=Number(old.version||0)+1;
    if(!entity.name)throw new CommandError('Enter an item name.');
    if(input.kind!=='project'&&items.some(o=>o.id!==entity!.id&&o.name.toLowerCase()===String(entity!.name).toLowerCase()))throw new CommandError('Use a distinct item name.');
    const next=structuredClone(before);next.revision++;
    const event:Workspace['events'][number]={id:'EV-'+next.revision,revision:next.revision,principal:actor.id,author:actor.name,at:new Date().toISOString(),description:(created?'Created ':'Updated ')+input.kind+' · '+entity.name,commandId:input.id,changes:Object.entries(input.values).map(([key,value])=>({field:key,before:typeof old[key]==='object'&&old[key]!==null?JSON.stringify(old[key]):String(old[key]??''),after:typeof value==='object'?JSON.stringify(value):String(value)}))};
    if(input.kind==='part')for(const row of next.rows.filter(r=>r.kind==='DFMEA'&&(project.fmea.design_parts?.[r.id]||project.fmea.family_parts[r.familyId||''])===input.entity_id)){
      if('name' in input.values)writeConnectedField(next,row,'item',String(entity.name),event);
      if('number' in input.values)writeConnectedField(next,row,'itemId',String(entity.number),event);
    }
    if(input.kind==='system'&&!project.fmea.system_id)project.fmea.system_id=input.entity_id;
    reconcile(next,event);next.events.push(event);project.receipts={...project.receipts,[input.id]:hash};this.append(next,this.makeProject(next,project),before);return this.project();
  }
  private append(state: Workspace, project: Project, previous?: Workspace, run?: SavedRun|SavedRun[], report?: SavedReport|SavedReport[]) {
    const runIds: string[] = this.history.count() ? decode(this.moment().getCursor('runIds')!) : [];
    const previousReports=this.history.count()?this.moment().getCursor('reportIds'):undefined;
    const reportIds:string[]=previousReports?decode(previousReports):[];
    const incomingRuns=run?(Array.isArray(run)?run:[run]):[],incomingReports=report?(Array.isArray(report)?report:[report]):[];
    runIds.push(...incomingRuns.map(r=>r.id));
    this.history.appendContext(this.history.getSlot(-1), cursor => {
      const root = new WriteHashMap(cursor);
      writeWorkspace(root.putCursor('fmea'), state, previous);
      root.put('project', new Bytes(JSON.stringify(project)));
      const runs = new WriteHashMap(root.putCursor('runs'));
      for(const item of incomingRuns) runs.put(item.id, new Bytes(JSON.stringify(item)));
      root.put('runIds', new Bytes(JSON.stringify(runIds)));
      if(incomingReports.length){
        reportIds.push(...incomingReports.map(r=>r.id));
        const reports=new WriteHashMap(root.putCursor('reports'));
        for(const item of incomingReports)reports.put(item.id,new Bytes(JSON.stringify(item)));
        root.put('reportIds',new Bytes(JSON.stringify(reportIds)));
      }
    });
  }
  commit(command: Command, principal: string, author: string): Workspace {
    const before = this.workspace();
    const next = applyCommand(before, command, principal, author);
    if (next !== before) this.append(next, this.makeProject(next, this.project()), before);
    return next;
  }
  saveRun(run: SavedRun, commandId: string, principal: string, author: string): Workspace {
    const before = this.workspace();
    if (before.events.some(e => e.commandId === commandId)) return before;
    const project = this.project();
    const owners = run.owner.kind === 'part' ? project.parts : run.owner.kind === 'system' ? project.systems : [];
    if (run.project_id !== project.id || !owners.some(p => p.id === run.owner.id)) throw new CommandError('Calculation owner does not belong to this project.');
    if (!Number.isInteger(run.input_revision) || run.input_revision < 0 || run.input_revision > before.revision) throw new CommandError('Invalid calculation input revision.');
    if (this.runs().some(r => r.id === run.id)) throw new CommandError('A saved run cannot be overwritten.', 409);
    const next = structuredClone(before);
    next.revision++;
    next.events.push({ id: 'EV-' + next.revision, revision: next.revision, principal, author,
      at: new Date().toISOString(), description: 'Saved ' + (run.analysis_name || 'Life Data') + ' · ' + (run.owner.name || run.owner.id), commandId,
      changes: [{ field: 'Saved result', before: '', after: run.id }, { field: 'Input revision', before: '', after: String(run.input_revision) }],
    });
    this.append(next, project, before, run);
    return next;
  }
  saveReport(report:SavedReport,actor:Principal=LOCAL_USER):Workspace {
    const before=this.workspace(),existing=this.reports().find(r=>r.id===report.id);
    if(existing){if(existing.request_hash!==report.request_hash)throw new CommandError('That report ID belongs to different inputs.',409);return before;}
    if(!report.run_ids.length||report.run_ids.some(id=>!this.runs().some(r=>r.id===id)))throw new CommandError('Choose saved results in this project.');
    if(report.content.length>24_000_000)throw new CommandError('This report is too large to store. Download it instead.');
    const next=structuredClone(before);next.revision++;
    next.events.push({id:'EV-'+next.revision,revision:next.revision,principal:actor.id,author:actor.name,at:report.created_at,description:'Saved report · '+report.title,commandId:'report-'+report.id,changes:[{field:'Report',before:'',after:report.id},{field:'Included results',before:'',after:report.run_ids.join(', ')}]});
    this.append(next,this.project(),before,undefined,report);return next;
  }
  saveProfile(profile:MissionProfile,ownerId:string|undefined,expectedVersion:number,commandId:string,actor:Principal=LOCAL_USER):MissionProfile {
    const before=this.workspace(),project=this.project(),profiles=project.profiles||[];
    const previous=profiles.filter(p=>p.id===profile.id).at(-1);
    const hash=createHash('sha256').update(JSON.stringify({profile,ownerId,expectedVersion})).digest('hex');
    const prior=profiles.find(p=>p.save_command===commandId);
    if(prior){if(prior.request_hash!==hash)throw new CommandError('That save ID belongs to different profile inputs.',409);return prior;}
    // Profiles are a shared library; an owner, when given, only records which item a profile was made for.
    if(ownerId&&!project.parts.some(p=>p.id===ownerId)&&!project.systems.some(s=>s.id===ownerId))throw new CommandError('Choose an owner in this project.');
    if((previous?.revision||0)!==expectedVersion)throw new CommandError('A newer profile version exists. Load it or duplicate this profile.',409);
    const {owner_id:_,...content}=structuredClone(profile),owner=previous?previous.owner_id:ownerId;
    const saved={...content,revision:expectedVersion+1,...(owner?{owner_id:owner}:{}),draft:false,save_command:commandId,request_hash:hash};
    project.profiles=[...profiles,saved];
    const next=structuredClone(before);next.revision++;
    next.events.push({id:'EV-'+next.revision,revision:next.revision,principal:actor.id,author:actor.name,at:new Date().toISOString(),description:'Saved mission profile · '+saved.name,commandId,changes:[{field:'Profile',before:previous?String(previous.revision):'',after:String(saved.revision)},{field:'Profile ID',before:'',after:saved.id}]});
    this.append(next,project,before);return saved;
  }
  startFmeaAnalysis(input: {id: string; rowId: string; rowRevision: number; tool: string; name: string; system?: boolean}, actor: Principal = LOCAL_USER): Asset {
    const project = this.project();
    const existing = project.analyses?.find(asset => asset.id === input.id);
    if (existing) {
      if (existing.fmea_origin?.rowId !== input.rowId || existing.workspace !== input.tool) {
        throw new CommandError('That analysis identity belongs to different work.', 409);
      }
      return existing;
    }
    const row = this.workspace().rows.find(row => row.id === input.rowId && !row.retired);
    if (!row) throw new CommandError('The FMEA entry is unavailable.', 404);
    if (row.revision !== input.rowRevision) throw new CommandError('The entry changed. Refresh before starting the analysis.', 409);
    const partId = project.fmea.family_parts[row.familyId || ''];
    const ownerId = input.system ? project.fmea.system_id : partId;
    if (!partId || ![...project.parts, ...project.systems].some(owner => owner.id === ownerId && !owner.archived)) {
      throw new CommandError('Assign an active Part or System before starting an analysis.');
    }
    const origin: FmeaOrigin = {
      studyId: project.fmea.id, rowId: row.id, kind: row.kind, rowRevision: row.revision,
      partId, scope: evidenceScope(row),
    };
    return this.saveAsset('analyses', {
      id: input.id, name: input.name, workspace: input.tool, owner_id: ownerId,
      revision: 0, fmea_origin: origin,
    }, 0, 'fmea-analysis-' + input.id, actor);
  }

  linkRun(input: { id: string; runId: string; model?: string; rowId: string; expectedRevision: number; rationale: string }, actor: Principal = LOCAL_USER): Workspace {
    if (!input || typeof input.id !== 'string' || !input.id || input.id.length > 100) throw new CommandError('A command ID is required.');
    const before = this.workspace();
    const requestHash = createHash('sha256').update(JSON.stringify(input)).digest('hex');
    const receipt = this.project().receipts?.[input.id];
    if (receipt && receipt !== requestHash) throw new CommandError('That attachment identity belongs to different evidence.', 409);
    if (before.events.some(event => event.commandId === input.id)) return before;
    if (input.expectedRevision !== before.revision) throw new CommandError('The analysis changed. Reload the evidence choices before linking.', 409);
    const row = before.rows.find(row => row.id === input.rowId && !row.retired);
    const run = this.runs().find(run => run.id === input.runId);
    if (!row || !run) throw new CommandError('Choose a saved result and an analysis row.');
    const model = input.model || '';
    if (model && !Object.hasOwn(run.result.fits || {}, model)) throw new CommandError('Choose a model from this saved result.');
    const project = this.project();
    const partId = project.fmea.family_parts[row.familyId || ''];
    if (partId !== run.owner.id && !(run.owner.kind === 'system' && run.owner.id === project.fmea.system_id)) {
      throw new CommandError('The result belongs to a different Part or System.');
    }
    if (typeof input.rationale !== 'string' || !input.rationale.trim() || input.rationale.length > 2000) throw new CommandError('Describe how this evidence applies to the failure analysis.');
    const duplicate = before.evidence.find(evidence => row.evidenceIds.includes(evidence.id) &&
      evidence.source?.runId === run.id && evidence.source.model === model && evidence.summary === input.rationale.trim() &&
      JSON.stringify(evidence.source.scope) === JSON.stringify(evidenceScope(row)));
    if (duplicate) return before;
    const next = structuredClone(before), target = next.rows.find(r => r.id === row.id)!;
    next.revision++;
    const id = 'EVIDENCE-' + next.revision;
    const title = (model || run.analysis_name || run.workspace || 'Life Data') + ' · ' + (run.owner.name || run.owner.id);
    next.evidence.push({ id, title, type: 'Saved analysis result', reference: run.id,
      version: String(run.input_revision), summary: input.rationale.trim(), items: [],
      source: { runId: run.id, partId: run.owner.id, model, workspace: run.workspace || 'life', ownerKind: run.owner.kind,
        inputRevision: run.input_revision, rowId: row.id, requirement: row.values.requirement || '',
        failureMode: row.values.failureMode || '', scope: evidenceScope(row) } });
    target.evidenceIds.push(id); target.revision = next.revision;
    project.receipts = {...project.receipts, [input.id]: requestHash};
    next.events.push({ id: 'EV-' + next.revision, revision: next.revision, principal: actor.id, author: actor.name, at: new Date().toISOString(),
      description: 'Linked saved evidence · ' + row.id, rowId: row.id, commandId: input.id,
      changes: [{ field: row.id + ' · Evidence', before: '', after: title + ' · ' + run.id }, { field: row.id + ' · Applicability', before: '', after: input.rationale.trim() }] });
    this.append(next, project, before);
    return next;
  }
  exportBytes() { return readFileSync(join(this.directory, 'project.xitdb')); }
  close() {
    if (this.closed) return;
    this.closed = true;
    try { this.core[Symbol.dispose](); } finally { this.release(); }
  }
}

/** Checks a mission's phases: names, positive durations, supported units, library profiles and mode names. */
function validatePartProfiles(value:unknown,project:Project){
  if(!Array.isArray(value)||value.length>MAX_PART_PROFILES)throw new CommandError(`Change at most ${MAX_PART_PROFILES} profiles.`);
  const library=new Set((project.profiles||[]).map(profile=>profile.id)),seen=new Set<string>();
  for(const entry of value as PartProfile[]){
    if(!entry||typeof entry!=='object'||!library.has(entry.profile_id)||Object.keys(entry).some(key=>!['profile_id','adjust','replace'].includes(key))||('adjust' in entry)===('replace' in entry))throw new CommandError('Adjust or replace a profile from the library.');
    if(seen.has(entry.profile_id))throw new CommandError('Change each profile at most once.');
    seen.add(entry.profile_id);
    if('replace' in entry){if(typeof entry.replace!=='string'||entry.replace===entry.profile_id||!library.has(entry.replace))throw new CommandError('Choose another profile from the library as the replacement.');continue;}
    const adjust=entry.adjust;
    if(!adjust||typeof adjust!=='object'||Array.isArray(adjust)||Object.keys(adjust).length>13)throw new CommandError('Adjust at most the duty and 12 stress columns.');
    for(const [key,change] of Object.entries(adjust))if(!key.trim()||key.length>80||!change||typeof change!=='object'||Object.keys(change).sort().join()!=='offset,scale'||!Number.isFinite(change.scale)||change.scale<0||!Number.isFinite(change.offset))throw new CommandError('Give each adjusted column a scale of at least 0 and an offset.');
  }
}
function validatePhases(value:unknown,project:Project){
  if(!Array.isArray(value)||value.length>MAX_PHASES)throw new CommandError(`Use at most ${MAX_PHASES} mission phases.`);
  const ids=new Set<string>(),profiles=new Set((project.profiles||[]).map(profile=>profile.id));
  for(const phase of value as MissionPhase[]){
    if(!phase||typeof phase!=='object'||typeof phase.id!=='string'||!isId(phase.id)||ids.has(phase.id))throw new CommandError('Every mission phase needs a distinct identity.');
    ids.add(phase.id);
    if(typeof phase.name!=='string'||!phase.name.trim()||phase.name.length>100)throw new CommandError('Give every mission phase a name.');
    if(typeof phase.duration!=='number'||!Number.isFinite(phase.duration)||phase.duration<=0)throw new CommandError(`${phase.name}: enter a duration greater than zero.`);
    if(!MISSION_UNITS.includes(phase.unit))throw new CommandError(`${phase.name}: choose a supported duration unit.`);
    if(phase.profile_id!==null&&!profiles.has(phase.profile_id))throw new CommandError(`${phase.name}: choose a profile from the library.`);
    if(phase.mode!==undefined&&(typeof phase.mode!=='string'||!phase.mode.trim()||phase.mode.length>100))throw new CommandError(`${phase.name}: choose a mode.`);
    if(Object.keys(phase).some(key=>!['id','name','duration','unit','profile_id','mode'].includes(key)))throw new CommandError('Unsupported mission phase fields.');
  }
}

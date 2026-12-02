import {existsSync,mkdirSync,readdirSync,mkdtempSync,writeFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {randomUUID} from 'node:crypto';
import {ProjectStore,type Project,type SavedRun,type SavedReport,type HistoryMoment} from './store';
import {CommandError} from '../../packages/fmea-domain/commands';

/** Each request retains its store; changing projects never redirects an in-flight save. */
export class Projects {
  readonly primary:ProjectStore;
  private readonly stores=new Map<string,ProjectStore>();
  private readonly collection:string;
  constructor(directory:string){
    this.primary=new ProjectStore(directory);this.stores.set(this.primary.project().id,this.primary);
    this.collection=join(directory,'projects');mkdirSync(this.collection,{recursive:true,mode:0o700});
    try{for(const entry of readdirSync(this.collection,{withFileTypes:true})){if(entry.isDirectory()&&!entry.isSymbolicLink()&&/^[a-zA-Z0-9-]{1,128}$/.test(entry.name)&&existsSync(join(this.collection,entry.name,'project.xitdb'))){const store=new ProjectStore(join(this.collection,entry.name));if(this.stores.has(store.project().id)){store.close();throw Error('Duplicate project identity in local library.');}this.stores.set(store.project().id,store);}}}catch(e){this.close();throw e;}
  }
  get(id?:string){const store=id?this.stores.get(id):this.primary;if(!store)throw new CommandError('Project not found.',404);return store;}
  list(){return [...this.stores.values()].map(s=>({id:s.project().id,name:s.project().name,revision:s.workspace().revision,parts:s.project().parts.length,systems:s.project().systems.length,runs:s.runs().length,source:s.project().source}));}
  create(name:string){
    if(typeof name!=='string'||!name.trim()||name.length>100)throw new CommandError('Enter a project name of 1–100 characters.');
    const id=randomUUID(),project:Project={id,name:name.trim(),parts:[],systems:[],fmea:{id:'fmea-'+id,system_id:'',family_parts:{},design_parts:{}},source:'Local project',datasets:[],analyses:[],profiles:[]};
    return this.import({project});
  }
  importBytes(bytes:Buffer){
    if(bytes.length<32)throw new CommandError('Choose a complete workstation project backup.');
    const directory=mkdtempSync(join(tmpdir(),'rw-import-'));let source:ProjectStore|undefined;
    try{writeFileSync(join(directory,'project.xitdb'),bytes,{mode:0o600});source=new ProjectStore(directory);const history=source.cloneHistory(randomUUID());if(!history.length||history.length>10000||history.some(m=>!Array.isArray(m.project.parts)||!Array.isArray(m.workspace.rows)))throw new CommandError('Invalid project backup.');return this.import({project:history[0].project,history});}
    finally{source?.close();rmSync(directory,{recursive:true,force:true});}
  }
  import(value:{project:Project;runs?:SavedRun[];reports?:SavedReport[];history?:HistoryMoment[]}){
    const id=value.project.id;
    if(!/^[a-zA-Z0-9-]{1,128}$/.test(id))throw new CommandError('Invalid project identity.');
    if(this.stores.has(id))throw new CommandError('This project is already in the workstation library.',409);
    const store=new ProjectStore(join(this.collection,id),value);this.stores.set(id,store);return store.project();
  }
  close(){for(const store of this.stores.values())store.close();this.stores.clear();}
}

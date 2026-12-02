import { CoreMemory, Database, Hasher, WriteArrayList, WriteHashMap, ReadHashMap, Bytes, type ReadCursor, type WriteCursor } from 'xitdb';
import type { Workspace, Row } from './schema';

export function openStore(data?: Uint8Array) {
  const core=new CoreMemory();
  if(data?.length){core.memory.write(data);core.seek(0);}
  const db=new Database(core,new Hasher('SHA-256'));
  return {core,history:new WriteArrayList(db.rootCursor())};
}
export function readSnapshot(data: Uint8Array, index=-1): Workspace {
  const {history}=openStore(data);
  if(index>=history.count()||index< -1)throw new Error('Revision not found.');
  const cur=history.getCursor(index);if(!cur)throw new Error('Empty database.');
  return readWorkspace(cur);
}
export function readWorkspace(cur: ReadCursor): Workspace {
  const map=new ReadHashMap(cur);
  const meta=JSON.parse(new TextDecoder().decode(map.getCursor('meta')!.readBytes(16*1024*1024)));
  if(meta.storageVersion===2){
    const {storageVersion,orders,hasSharedFields,...rest}=meta;
    const read=(name:string)=>{const entries=new ReadHashMap(map.getCursor(name)!);return orders[name].map((id:string)=>JSON.parse(new TextDecoder().decode(entries.getCursor(id)!.readBytes(1024*1024))));};
    return {...rest,rows:read('rows'),links:read('links'),events:read('events'),evidence:read('evidence'),baselines:read('baselines'),...(hasSharedFields?{sharedFields:read('sharedFields')}:{})};
  }
  const rowMap=new ReadHashMap(map.getCursor('rows')!);
  const rows=meta.ids.map((id:string)=>JSON.parse(new TextDecoder().decode(rowMap.getCursor(id)!.readBytes(1024*1024))) as Row);
  const {ids,...rest}=meta; return {...rest,rows};
}
export function appendSnapshot(data: Uint8Array | undefined, state: Workspace, previous?: Workspace): Uint8Array {
  const {core,history}=openStore(data);
  history.appendContext(history.getSlot(-1),(cursor)=>{
    writeWorkspace(cursor,state,previous);
  });
  return core.memory.toByteArray();
}
export function writeWorkspace(cursor: WriteCursor,state: Workspace,previous?: Workspace) {
    const root=new WriteHashMap(cursor);
    const orders:Record<string,string[]>={};
    for(const name of ['rows','links','events','evidence','baselines','sharedFields'] as const){
      const entries=new WriteHashMap(root.putCursor(name));
      const old=new Map(previous?.[name]?.map(entry=>[entry.id,entry]));
      orders[name]=(state[name]||[]).map(entry=>entry.id);
      for(const entry of state[name]||[]) {
        // Earlier roots only stored rows separately. Missing maps must be populated during upgrade.
        if(!entries.getCursor(entry.id)||JSON.stringify(old.get(entry.id))!==JSON.stringify(entry))entries.put(entry.id,new Bytes(JSON.stringify(entry)));
      }
    }
    const {rows,links,events,evidence,baselines,sharedFields,...meta}=state;
    root.put('meta',new Bytes(JSON.stringify({...meta,storageVersion:2,orders,hasSharedFields:sharedFields!==undefined})));
}

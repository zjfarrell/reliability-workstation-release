import type {SavedRun} from './store';

/** Describe frozen input links without asserting anything about unsaved UI drafts. */
export function reportContext(selected:SavedRun[],runs:SavedRun[]){
  const byId=new Map(runs.map(run=>[run.id,run]));
  return Object.fromEntries(selected.map(run=>{
    const seen=new Set<string>(),trace:Record<string,string>[]=[],notices:string[]=[];
    const visit=(snapshot:SavedRun,relationship:string)=>{
      if(seen.has(snapshot.id))return;seen.add(snapshot.id);
      trace.push({'Relationship':relationship,'Analysis / asset':snapshot.analysis_name||'Life Data','Model / version':String((snapshot.view as Record<string,unknown>)?.selected||snapshot.workspace||'life'),'Dataset':String(snapshot.dataset_name||''),'Saved run / asset ID':snapshot.id,'Data version':String(snapshot.data_hash||'')});
      const references=new Set<string>();
      const collect=(value:unknown,depth=0)=>{if(depth>24||!value||typeof value!=='object')return;for(const [key,child] of Object.entries(value)){if(key==='run_id'&&typeof child==='string')references.add(child);else if(key==='designs'&&Array.isArray(child))child.forEach(id=>typeof id==='string'?references.add(id):collect(id,depth+1));else collect(child,depth+1);}};
      collect(snapshot.dependencies);collect(snapshot.settings);
      for(const id of references){const source=byId.get(id);if(source)visit(source,'Pinned source');else notices.push('Source '+id+' is unavailable in this project; the saved calculation retains its frozen inputs.');}
    };
    visit(run,'Selected result');return [run.id,{trace,notices}];
  }));
}

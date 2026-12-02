import {apiFetch as fetch} from '../api';
import {useState} from 'react';
import type {SavedRun} from '../../services/project-api/store';

export default function ArtifactDownloads({run,jobId,disabled=false}:{run:SavedRun;jobId?:string;disabled?:boolean}) {
  const [format,setFormat]=useState('zip'),[busy,setBusy]=useState(false),[error,setError]=useState('');
  async function download(){setBusy(true);setError('');try{const response=await fetch(`/api/${jobId?'jobs':'runs'}/${jobId||run.id}/artifact?format=${format}`);if(!response.ok){const data=await response.json();throw new Error(data.error||'Export failed.');}const url=URL.createObjectURL(await response.blob()),a=document.createElement('a');a.href=url;a.download=`${run.workspace||'life'}-${run.id.slice(0,8)}.${format}`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  return <div className="artifact-download"><label>Export format<select value={format} onChange={e=>setFormat(e.target.value)} disabled={busy}><option value="zip">Scenario bundle · charts, tables and reports</option><option value="pdf">PDF report</option><option value="html">HTML report</option></select></label><button disabled={disabled||busy} onClick={()=>void download()}>{busy?'Preparing download…':'Download'}</button>{error&&<p role="alert">{error}</p>}</div>;
}

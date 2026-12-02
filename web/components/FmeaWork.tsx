import {useState} from 'react';
import type {Project, SavedRun} from '../../services/project-api/store';
import type {Row, Workspace} from '../../packages/fmea-domain/schema';
import AnalysisCatalog from './AnalysisCatalog';
import EvidenceLink from './EvidenceLink';
import {latestAssets} from './AnalysisDrafts';
import {analysisUrl, resultUrl, navigate, pageUrl} from '../navigation';
import {methodName} from '../analysis-methods';

export default function FmeaWork({row, state, project, runs, onSaved, readOnly}: {
  row: Row; state: Workspace; project: Project; runs: SavedRun[]; onSaved: () => unknown; readOnly: boolean;
}) {
  const [mode, setMode] = useState('');
  const [runId, setRunId] = useState('');
  const partId = project.fmea.family_parts[row.familyId || ''];
  const drafts = latestAssets(readOnly ? [] : project.analyses).filter(asset => !asset.archived && asset.fmea_origin?.rowId === row.id);
  const evidenceRuns = new Set(state.evidence.filter(evidence => row.evidenceIds.includes(evidence.id)).map(evidence => evidence.source?.runId));
  const linked = runs.filter(run => !readOnly && run.fmea_origin?.rowId === row.id || evidenceRuns.has(run.id));
  const available = runs.filter(run => run.owner.id === partId || run.owner.kind === 'system' && run.owner.id === project.fmea.system_id);
  const run = available.find(run => run.id === runId);
  return <section className="fmea-work">
    <h3>Analyses & evidence</h3>
    {!readOnly && <div className="result-actions">
      <button onClick={() => setMode('catalog')}>Run analysis</button>
      <button onClick={() => setMode('evidence')}>Attach existing evidence</button>
    </div>}
    {mode === 'catalog' && <AnalysisCatalog project={project} row={row} onSaved={onSaved} onClose={() => setMode('')}/>}
    {mode === 'evidence' && <section>
      <div className="section-toolbar"><h4>Saved result</h4><button onClick={() => setMode('')}>Close</button></div>
      <select aria-label="Result to attach" value={runId} onChange={event => setRunId(event.target.value)}>
        <option value="">Choose a saved result</option>{[...available].reverse().map(run => <option key={run.id} value={run.id}>{run.analysis_name} · {methodName(run.workspace || 'life')} · {new Date(run.created_at).toLocaleDateString()}</option>)}
      </select>
      {!available.length && <p>Save a result for this Part or System to attach it here.</p>}
      {run && <EvidenceLink key={run.id} run={run} project={project} initialRowId={row.id} onSaved={onSaved} onLinked={() => setMode('')}/>}
    </section>}
    {drafts.map(asset => <button className="linked-study" key={asset.id} onClick={() => navigate(analysisUrl(asset))}>
      <strong>{asset.name}</strong><span>{methodName(asset.workspace)} · {linked.some(run => run.analysis_id === asset.id) ? 'Saved results available' : 'Draft'}</span>
    </button>)}
    {linked.map(run => <button className="linked-study" key={run.id} onClick={() => navigate(resultUrl(run,{rowId:row.id,kind:row.kind,partId}))}>
      <strong>{run.analysis_name}</strong><span>{evidenceRuns.has(run.id) ? 'Evidence attached' : 'Result saved'} · {new Date(run.created_at).toLocaleDateString()}</span>
    </button>)}
    {!drafts.length && !linked.length && <p>No numerical analyses linked to this entry.</p>}
    <button className="text-button" onClick={() => navigate(pageUrl({view: 'analyses', part: partId}))}>All analyses for this Part</button>
  </section>;
}

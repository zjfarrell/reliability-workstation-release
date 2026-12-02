import {useEffect, useState} from 'react';
import {evidenceScope, type FmeaOrigin} from '../../packages/fmea-domain/analysis-context';
import type {Workspace} from '../../packages/fmea-domain/schema';
import type {Project} from '../../services/project-api/store';
import {apiFetch} from '../api';
import {fmeaUrl, navigate} from '../navigation';

export default function AnalysisOrigin({origin, project}: {origin?: FmeaOrigin; project: Project}) {
  const rowId = new URLSearchParams(window.location.search).get('fmeaRow');
  const [context, setContext] = useState<FmeaOrigin>();
  useEffect(() => {
    if (!rowId) return;
    let active = true;
    void apiFetch('/api/workspace').then(async response => {
      if (!response.ok) return;
      const workspace: Workspace = await response.json();
      const row = workspace.rows.find(row => row.id === rowId && !row.retired);
      if (active && row) setContext({studyId: project.fmea.id, rowId: row.id, kind: row.kind,
        partId: project.fmea.family_parts[row.familyId || ''], rowRevision: row.revision, scope: evidenceScope(row)});
    }).catch(() => {});
    return () => {active = false;};
  // eslint-disable-next-line react-hooks/exhaustive-deps -- the parent remounts this component by key when these change
  }, [project.id, rowId]);
  const shown = context || origin;
  if (!shown) return null;
  return <section className="analysis-origin" aria-label="Originating FMEA entry">
    <div><strong>{shown.rowId} · {shown.scope.failureMode || shown.scope.function}</strong>
      <p>{shown.scope.requirement}</p>
      <small>{shown.kind} · {context ? 'Current entry' : 'Scope recorded at row revision ' + shown.rowRevision}</small>
    </div>
    <button onClick={() => navigate(fmeaUrl(shown))}>Return to {shown.rowId}</button>
  </section>;
}

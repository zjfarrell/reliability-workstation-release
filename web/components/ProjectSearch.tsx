import {useEffect, useState} from 'react';
import type {Project, SavedRun} from '../../services/project-api/store';
import type {Workspace} from '../../packages/fmea-domain/schema';
import {apiFetch} from '../api';
import {analysisMethods} from '../analysis-methods';
import {latestAssets} from './AnalysisDrafts';
import {analysisUrl, resultUrl, fmeaUrl, itemUrl, missionUrl, navigate, pageUrl, profilesUrl} from '../navigation';
import {profileChoices} from '../analysis/mission';

export default function ProjectSearch({project, runs}: {project: Project; runs: SavedRun[]}) {
  const [query, setQuery] = useState('');
  const [workspace, setWorkspace] = useState<Workspace>();
  const [error, setError] = useState('');
  useEffect(() => {
    if (!query) return;
    let active = true;
    void apiFetch('/api/workspace').then(async response => {
      if (!response.ok) throw new Error('FMEA search is unavailable.');
      const value = await response.json();
      if (active) {setWorkspace(value); setError('');}
    }).catch(error => {if (active) setError(error.message);});
    return () => {active = false;};
  // eslint-disable-next-line react-hooks/exhaustive-deps -- loads once a search starts, not on every keystroke
  }, [project.id, !!query]);
  const matches = (text: string) => text.toLowerCase().includes(query.toLowerCase());
  function go(url: string) {setQuery(''); navigate(url);}
  const results = query.trim() ? [
    ...[...project.parts, ...project.systems].filter(item => !item.archived && matches(item.name + ' ' + item.number)).map(item => ({id: item.id, label: item.number + ' · ' + item.name, type: 'Item', url: itemUrl(item.id, 'overview')})),
    ...(project.missions || []).filter(mission => !mission.archived && matches(mission.name + ' ' + mission.number + ' ' + mission.phases.map(phase => phase.name).join(' '))).map(mission => ({id: mission.id, label: (mission.number ? mission.number + ' · ' : '') + mission.name, type: 'Mission', url: missionUrl(mission.id)})),
    ...profileChoices(project.profiles || []).filter(profile => matches(profile.name)).map(profile => ({id: profile.id, label: profile.name, type: 'Profile', url: profilesUrl()})),
    ...(workspace?.rows || []).filter(row => !row.retired && matches(row.id + ' ' + Object.values(row.values).join(' '))).map(row => ({id: row.id, label: row.id + ' · ' + (row.values.failureMode || row.values.function || row.values.item), type: row.kind, url: fmeaUrl({rowId: row.id, kind: row.kind, partId: project.fmea.family_parts[row.familyId || '']})})),
    ...latestAssets(project.analyses).filter(asset => !asset.archived && matches(asset.name + ' ' + asset.workspace)).map(asset => ({id: asset.id, label: asset.name, type: 'Study', url: analysisUrl(asset)})),
    ...runs.filter(run => matches(run.analysis_name + ' ' + run.id)).map(run => ({id: run.id, label: run.analysis_name || 'Saved result', type: 'Result', url: resultUrl(run)})),
    ...analysisMethods.filter(method => matches(method.name + ' ' + method.aliases)).map(method => ({id: method.id, label: method.name, type: 'Method', url: pageUrl({view: 'analyses', catalog: '1', method: method.name, part: new URLSearchParams(window.location.search).get('part')||undefined})})),
  ] : [];
  return <div className="project-search" onKeyDown={event => {if (event.key === 'Escape') setQuery('');}}>
    <label><span className="sr-only">Search this project and analysis methods</span><input type="search" placeholder="Search entries, analyses, items, missions and methods…" value={query} onChange={event => setQuery(event.target.value)}/></label>
    {query.trim() && <div className="project-search-results" aria-label="Search results">
      <div className="section-toolbar"><span>{results.length} matches</span><button onClick={() => setQuery('')}>Close</button></div>
      {error && <p role="status">{error}</p>}
      {results.slice(0, 40).map(result => <button key={result.type + result.id} onClick={() => go(result.url)}><small>{result.type}</small><span>{result.label}</span></button>)}
      {!results.length && <p>No matching entries or methods.</p>}
      {results.length > 40 && <p>Refine your search to see more specific matches.</p>}
    </div>}
  </div>;
}

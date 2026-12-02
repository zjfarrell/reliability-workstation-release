import {useEffect, useState} from 'react';
import {apiFetch} from '../api';
import type {Project, SavedRun} from '../../services/project-api/store';
import {latestDesignRun} from '../analysis/subsystems';
import type {DesignTab} from '../navigation';
import {Banner} from '../ui';
import SystemAnalysis, {type DesignView, type SystemsConfig} from './SystemAnalysis';

const views: Record<DesignTab, DesignView> = {diagram: 'design', reliability: 'calculated'};
let config: Promise<{id: string; name: string; systems?: SystemsConfig}> | undefined;
function systemTool() {
  config ??= apiFetch('/api/tools').then(async response => {
    const value = await response.json();
    if (!response.ok) throw new Error(value.error || 'Request failed.');
    const tool = value.tools.find((entry: {id: string}) => entry.id === 'system');
    if (!tool?.systems) throw new Error('System Reliability is unavailable.');
    return tool;
  });
  config.catch(() => {config = undefined;});
  return config;
}

/**
 * A System's design on its Block diagram and System reliability tabs. The two tabs
 * share one analysis session (mounted once by the caller), opened on the result or inputs in the URL,
 * else on the latest saved design, else a new design.
 */
export default function SystemDesign({tab, project, runs, systemId, runId, onSaved}: {tab: DesignTab; project: Project; runs: SavedRun[]; systemId: string; runId: string; onSaved: () => unknown}) {
  const [tool, setTool] = useState<{name: string; systems?: SystemsConfig}>();
  const [error, setError] = useState('');
  useEffect(() => {void systemTool().then(setTool).catch(failure => setError((failure as Error).message));}, []);
  const [initialRun] = useState(() => runId || (new URLSearchParams(window.location.search).get('analysis') ? '' : latestDesignRun(runs, systemId)?.id || ''));
  if (error) return <Banner tone="danger" title="System Reliability could not be opened.">{error}</Banner>;
  if (!tool?.systems) return <p role="status">Loading the system design…</p>;
  return <SystemAnalysis id="system" title={tool.name} config={tool.systems} project={project} runs={runs} initialRun={initialRun || undefined} onSaved={onSaved} view={views[tab]}/>;
}

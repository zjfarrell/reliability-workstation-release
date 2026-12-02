import {useEffect, useState} from 'react';
import {apiFetch} from '../api';
import type {Asset, Project, SavedRun} from '../../services/project-api/store';
import type {Row, Workspace} from '../../packages/fmea-domain/schema';
import {criticality} from '../../packages/fmea-domain/schema';
import {activeRows} from '../../packages/fmea-domain/auto-sync';
import {analysisStudies} from '../analysis-studies';

/** The FMEA workspace for the current project, reloaded whenever the project revision changes. */
export function useWorkspace(projectId: string, revision: number) {
  const [workspace, setWorkspace] = useState<Workspace>();
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    void apiFetch('/api/workspace').then(async response => {
      if (!response.ok) throw new Error('FMEA rows could not be loaded.');
      const value = await response.json();
      if (active) {setWorkspace(value); setError('');}
    }).catch(failure => {if (active) setError((failure as Error).message);});
    return () => {active = false;};
  }, [projectId, revision]);
  return {workspace, error};
}

export type Item = Project['parts'][number] | Project['systems'][number];
export const findItem = (project: Project, id: string): Item | undefined => [...project.parts, ...project.systems].find(item => item.id === id);
export const isSystem = (project: Project, id: string) => project.systems.some(system => system.id === id);

/** FMEA failure rows for an item, scoped the same way as the FMEA worksheet. Process-flow and control-plan rows are excluded. */
export function failureRows(workspace: Workspace | undefined, project: Project, itemId: string): Row[] {
  if (!workspace) return [];
  const part = project.parts.find(item => item.id === itemId);
  if (itemId && !part && itemId !== project.fmea.system_id) return [];
  return activeRows(workspace).filter(row => !['PFD', 'CP'].includes(row.kind) && (!part || project.fmea.family_parts[row.familyId || ''] === part.id));
}
export const isHigh = (row: Row) => criticality(row) === 'High';
export const hasEvidence = (row: Row) => row.evidenceIds.length > 0;
/** High-criticality rows that have no evidence attached yet. */
export const openHighRows = (rows: Row[]) => rows.filter(row => isHigh(row) && !hasEvidence(row));

export function studiesFor(project: Project, runs: SavedRun[], itemId: string) {
  return analysisStudies(project.analyses || [], runs).filter(study => (!itemId || study.ownerId === itemId) && !study.draft?.archived);
}
export function datasetsFor(project: Project, itemId: string): Asset[] {
  return [...new Map((project.datasets || []).map(asset => [asset.id, asset])).values()].filter(asset => !asset.archived && (!itemId || asset.owner_id === itemId));
}
export const runsFor = (runs: SavedRun[], itemId: string) => runs.filter(run => !itemId || run.owner.id === itemId).sort((a, b) => b.created_at.localeCompare(a.created_at));
export const formatDate = (iso: string) => new Date(iso).toLocaleString(undefined, {day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit'});

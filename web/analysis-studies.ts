import type {Asset, SavedRun} from '../services/project-api/store';

export type AnalysisStudy = {key: string; name: string; workspace: string; ownerId: string; draft?: Asset; runs: SavedRun[]};

export function analysisStudies(assets: Asset[], runs: SavedRun[]): AnalysisStudy[] {
  const drafts = [...new Map(assets.map(asset => [asset.id, asset])).values()];
  const studies = new Map<string, AnalysisStudy>();
  for (const draft of drafts) studies.set(draft.id, {
    key: draft.id, name: draft.name, workspace: draft.workspace, ownerId: draft.owner_id || '', draft, runs: [],
  });
  for (const run of runs) {
    const workspace = run.workspace || 'life';
    const draft = drafts.find(draft => draft.id === run.analysis_id && draft.owner_id === run.owner.id &&
      (draft.workspace === workspace || draft.workspace === 'alt_dual' && workspace === 'alt'));
    // Older ad-hoc runs reused a per-owner analysis ID across differently named studies.
    const key = draft?.id || JSON.stringify([run.analysis_id || run.id, run.owner.id, workspace, run.analysis_name || '']);
    const study = studies.get(key) || {
      key, name: run.analysis_name || 'Life Data', workspace, ownerId: run.owner.id, runs: [],
    };
    study.runs.push(run);
    studies.set(key, study);
  }
  for (const study of studies.values()) study.runs.sort((a, b) => b.created_at.localeCompare(a.created_at));
  return [...studies.values()];
}

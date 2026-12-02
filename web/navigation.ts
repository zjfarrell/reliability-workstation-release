import {currentProject} from './api';
import type {SavedRun, Asset} from '../services/project-api/store';
import type {FmeaOrigin} from '../packages/fmea-domain/analysis-context';

export function pageUrl(values: Record<string, string | undefined>): string {
  const params = new URLSearchParams();
  const project = currentProject();
  if (project) params.set('project', project);
  for (const [key, value] of Object.entries(values)) if (value) params.set(key, value);
  return '?' + params;
}

export function navigate(url: string): void {
  window.history.pushState(null, '', url);
  window.dispatchEvent(new PopStateEvent('popstate'));
}

export function analysisUrl(asset: Asset): string {
  if (asset.workspace === 'system') return pageUrl({view: 'diagram', analysis: asset.id, part: asset.owner_id});
  const tool = asset.workspace === 'alt_dual' ? 'alt' : asset.workspace;
  return pageUrl({view: tool === 'life' ? 'life' : 'tools', tool, analysis: asset.id, part: asset.owner_id});
}

export function resultUrl(run: SavedRun, context?: Pick<FmeaOrigin, 'rowId' | 'kind' | 'partId'>): string {
  const tool = run.workspace || 'life';
  if (tool === 'system') return pageUrl({view: 'reliability', run: run.id, part: run.owner.id});
  return pageUrl({view: tool === 'life' ? 'life' : 'tools', tool, run: run.id, part: run.owner.id, fmeaRow: context?.rowId, fmeaKind: context?.kind, fmeaPart: context?.partId});
}

export function fmeaUrl(origin: Pick<FmeaOrigin, 'rowId' | 'kind' | 'partId'>): string {
  const prior=sessionStorage.getItem('fmea-return:'+currentProject()+':'+origin.rowId);
  if(prior)return prior;
  return pageUrl({view: 'fmea', row: origin.rowId, kind: origin.kind, part: origin.partId});
}

/** A mission's page. */
export const missionUrl = (id: string) => pageUrl({view: 'mission', mission: id});
/** The project's profile library. */
export const profilesUrl = () => pageUrl({view: 'profiles'});

/** Item views. The selected Part/System (`part`) and the tab (derived from `view`) are kept independently. */
export type ItemTab = 'overview' | DesignTab | 'profiles' | 'fmea' | 'analyses' | 'tests' | 'data' | 'reports' | 'settings';
/** A System's design, one view per tab: the block diagram with its modes, and the calculated reliability. */
export type DesignTab = 'diagram' | 'reliability';
export const DESIGN_TABS: DesignTab[] = ['diagram', 'reliability'];
export const isDesignTab = (tab: string): tab is DesignTab => (DESIGN_TABS as string[]).includes(tab);
const tabViews: Record<ItemTab, string[]> = {
  overview: ['overview', 'systems', 'parts'],
  // Modes are edited on the block diagram; older links to the Modes tab open it.
  diagram: ['diagram', 'modes'],
  reliability: ['reliability'],
  profiles: ['part-profiles'],
  fmea: ['fmea'],
  analyses: ['analyses', 'life', 'tools', 'models', 'results'],
  tests: ['tests'],
  data: ['datasets'],
  reports: ['reports'],
  settings: ['project'],
};
export function tabForView(view: string): ItemTab {
  return (Object.keys(tabViews) as ItemTab[]).find(tab => tabViews[tab].includes(view)) || 'overview';
}
export function landingView(tab: ItemTab): string {
  return tabViews[tab][0];
}
/** Opens a tab for an item, or for the project when `item` is empty. */
export function itemUrl(item: string, tab: ItemTab, extra: Record<string, string | undefined> = {}): string {
  return pageUrl({view: landingView(tab), part: item || undefined, ...extra});
}

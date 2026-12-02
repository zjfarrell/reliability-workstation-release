import {apiFetch as fetch, selectProject, currentProject, SIGNED_OUT, type Me} from './api';
import {useEffect, useRef, useState} from 'react';
import {Layers3, Settings} from 'lucide-react';
import ProjectSettings from './components/ProjectSettings';
import DatasetManager from './components/DatasetManager';
import AnalysisLibrary from './components/AnalysisLibrary';
import AnalysisCatalog from './components/AnalysisCatalog';
import ModelLibrary from './components/ModelLibrary';
import ReportBuilder from './components/ReportBuilder';
import LifeData from './components/LifeData';
import Studio from './components/Studio';
import Workbench, {ResultsLibrary} from './components/Workbench';
import ProductTree, {installedParts} from './components/ProductTree';
import ItemOverview from './components/ItemOverview';
import SystemDesign from './components/SystemDesign';
import MissionPage from './components/MissionPage';
import ProfileLibrary from './components/ProfileLibrary';
import PartProfiles from './components/PartProfiles';
import ProjectSearch from './components/ProjectSearch';
import ItemHeader from './shell/ItemHeader';
import ProjectOverview from './shell/ProjectOverview';
import {datasetsFor, failureRows, findItem, studiesFor, useWorkspace} from './shell/itemData';
import type {Project, Part, SavedRun} from '../services/project-api/store';
import {analysisUrl, isDesignTab, itemUrl, missionUrl, navigate, pageUrl, profilesUrl, resultUrl, tabForView, type ItemTab} from './navigation';
import {ItemScope} from './item-scope';
import Gallery from './ui/Gallery';
import {Actions, Banner, Button, DataTable, Field, IconButton, Panel, Select, Tabs, TextInput, type TabItem} from './ui';
import './shell/shell.css';
import './shell/forms.css';

type ProjectResponse = {project: Project; revision: number; runs: SavedRun[]};
type Legacy = {id: string; name: string; revision: number; parts: Part[]; systems: Project['systems']; saved_runs: number; read_only: true};
async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options);
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || 'Request failed.');
  return value;
}

const testWorkspaces = ['planning', 'system_allocation'];

export default function App() {
  const [route, setRoute] = useState(window.location.search);
  const [navigationId, setNavigationId] = useState(0);
  const params = new URLSearchParams(route);
  const view = params.get('view') || 'overview';
  const routeTab = tabForView(view);
  const partId = params.get('part') || '';
  const toolId = params.get('tool') || 'system';
  const runId = params.get('run') || '';
  const [current, setCurrent] = useState<ProjectResponse>();
  const [library, setLibrary] = useState<{id: string; name: string}[]>([]);
  const [legacy, setLegacy] = useState<Legacy[]>([]);
  const [selectedProject, setSelectedProject] = useState(currentProject() || 'threadline-thermal-management');
  const [newProject, setNewProject] = useState(false);
  const [projectName, setProjectName] = useState('');
  const [sampleRun, setSampleRun] = useState<SavedRun>();
  const [error, setError] = useState('');
  const [catalogError, setCatalogError] = useState('');
  const {workspace} = useWorkspace(current?.project.id || '', current?.revision ?? -1);
  const [me, setMe] = useState<Me>();
  const [signedOut, setSignedOut] = useState(false);
  useEffect(() => {
    void request<Me>('/api/me').then(setMe).catch(() => {});
    const ended = () => setSignedOut(true);
    window.addEventListener(SIGNED_OUT, ended);
    return () => window.removeEventListener(SIGNED_OUT, ended);
  }, []);
  const designMount = useRef({key: '', tab: '', item: ''});

  useEffect(() => {
    const sync = () => {
      const next = new URLSearchParams(window.location.search);
      const project = next.get('project');
      if (project && project !== currentProject()) {selectProject(project); setSelectedProject(project); setCurrent(undefined);}
      setRoute(window.location.search);
      setNavigationId(value => value + 1);
    };
    window.addEventListener('popstate', sync);
    return () => window.removeEventListener('popstate', sync);
  }, []);

  async function refresh() {
    try {
      const value = await request<ProjectResponse>('/api/project');
      if (currentProject() && value.project.id !== currentProject()) return;
      setCurrent(value);
      const all = await request<{projects: {id: string; name: string}[]}>('/api/projects');
      setLibrary(all.projects);
    } catch (failure) {setError((failure as Error).message);}
  }
  useEffect(() => {void refresh();}, [selectedProject, view]);
  useEffect(() => {
    void request<{projects: Legacy[]}>('/api/catalog').then(value => setLegacy(value.projects)).catch(failure => setCatalogError(failure.message));
  }, []);
  useEffect(() => {
    const timer = setInterval(() => {
      void request<{revision: number}>('/api/workspace?head=1').then(head => {
        if (head.revision !== current?.revision) void refresh();
      }).catch(() => {});
    }, 3000);
    return () => clearInterval(timer);
  }, [current?.revision, selectedProject]);

  const imported = legacy.find(project => project.id === selectedProject && !library.some(item => item.id === project.id));
  const project = imported || current?.project;
  function switchProject(id: string) {
    setSelectedProject(id); setSampleRun(undefined);
    if (!legacy.some(project => project.id === id) || library.some(project => project.id === id)) {
      selectProject(id); setCurrent(undefined);
    }
    navigate(itemUrl('', 'overview'));
  }
  async function createProject(importId?: string) {
    try {
      const value = await request<{project: Project}>(importId ? '/api/projects/import' : '/api/projects', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(importId ? {project_id: importId} : {name: projectName}),
      });
      selectProject(value.project.id); setSelectedProject(value.project.id); setCurrent(undefined);
      setNewProject(false); setProjectName(''); navigate(itemUrl('', 'overview'));
    } catch (failure) {setError((failure as Error).message);}
  }
  if (view === 'kit') return <Gallery/>;
  if (!current || !project) return <div className="ws-loading" role="status">{error || 'Opening Reliability Workstation…'}</div>;

  const live = current.project;
  // Missions and the profile library are project pages beside the item views.
  const page = view === 'mission' ? params.get('mission') || '' : view === 'profiles' ? 'profiles' : '';
  async function newMission() {
    try {
      const names = new Set((live.missions || []).map(mission => mission.name.toLowerCase()));
      let n = 1, name = 'New mission';
      while (names.has(name.toLowerCase())) name = `New mission ${++n}`;
      const id = 'mission-' + crypto.randomUUID(), head = await request<{revision: number}>('/api/workspace?head=1');
      await request('/api/entities', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: crypto.randomUUID(), kind: 'mission', entity_id: id, expected_revision: head.revision,
        values: {name, phases: [{id: crypto.randomUUID(), name: 'Operations', duration: 1, unit: 'years', profile_id: null}]}})});
      await refresh(); navigate(missionUrl(id));
    } catch (failure) {setError((failure as Error).message);}
  }
  const item = findItem(live, partId);
  const itemId = item?.id || '';
  const isSystem = live.systems.some(system => system.id === itemId);
  const usedIn = item && !isSystem ? live.systems.filter(system => !system.archived && installedParts(current.runs, system.id).includes(item.id)) : [];
  const workspaceKey = live.id + ':' + navigationId;
  // Links to a System's System Reliability analysis open its design tabs; Parts have none, and only Parts have Profiles.
  const tab: ItemTab = isSystem && view === 'tools' && toolId === 'system' ? 'reliability' : isDesignTab(routeTab) && !isSystem || routeTab === 'profiles' && (!item || isSystem) ? 'overview' : routeTab;
  // The design tabs share one analysis session, so switching between them keeps unsaved changes.
  if (isDesignTab(tab) && !(isDesignTab(designMount.current.tab) && designMount.current.item === itemId)) designMount.current.key = workspaceKey;
  designMount.current.tab = tab; designMount.current.item = itemId;
  /** Selecting an item keeps the current tab; records from the previous item are not carried over. */
  function selectItem(id: string) {
    setSampleRun(undefined);
    const next: ItemTab = (tab === 'settings' && id) || (isDesignTab(tab) && !live.systems.some(system => system.id === id)) || (tab === 'profiles' && !live.parts.some(part => part.id === id)) ? 'overview' : tab;
    navigate(itemUrl(id, next, next === 'fmea' ? {kind: new URLSearchParams(window.location.search).get('kind') || undefined} : {}));
  }
  /** Changing tab keeps the item. */
  function openTab(next: ItemTab, extra?: Record<string, string | undefined>) {
    setSampleRun(undefined);
    const keep = isDesignTab(tab) && isDesignTab(next) ? ['analysis', 'run', 'trail'].map(key => [key, new URLSearchParams(window.location.search).get(key) || undefined]) : [];
    navigate(itemUrl(itemId, next, {...Object.fromEntries(keep), ...extra}));
  }
  const tabs: TabItem<ItemTab>[] = [
    {id: 'overview', label: itemId ? 'Overview' : 'Parts & systems'},
    ...(isSystem ? [{id: 'diagram' as ItemTab, label: 'Block diagram'}, {id: 'reliability' as ItemTab, label: 'System reliability'}] : []),
    ...(item && !isSystem ? [{id: 'profiles' as ItemTab, label: 'Profiles', count: (item as {profiles?: unknown[]}).profiles?.length || undefined}] : []),
    {id: 'fmea', label: 'FMEA', count: workspace ? failureRows(workspace, live, itemId).length : undefined},
    {id: 'analyses', label: 'Analyses', count: studiesFor(live, current.runs, itemId).length},
    {id: 'tests', label: 'Tests & requirements'},
    {id: 'data', label: 'Data', count: datasetsFor(live, itemId).length},
    {id: 'reports', label: 'Reports'},
    ...(itemId ? [] : [{id: 'settings' as ItemTab, label: 'Settings'}]),
  ];
  const analysisView = view === 'analyses' && params.has('catalog') ? 'catalog' : view;
  const analysisTabs: TabItem<string>[] = [
    {id: 'analyses', label: 'Studies'}, {id: 'catalog', label: 'New analysis'}, {id: 'results', label: 'Saved results'},
    ...(itemId ? [] : [{id: 'models', label: 'Models'}]),
  ];

  return <div className="workstation ws-app">
    <header className="ws-header">
      <button className="ws-brand" onClick={() => selectItem('')}><Layers3 size={18} aria-hidden/>Reliability Workstation</button>
      <div className="ws-project-picker">
        <Select aria-label="Project" value={selectedProject} onChange={event => switchProject(event.target.value)} options={[
          ...(library.length ? library : [live]).map(project => ({value: project.id, label: project.name})),
          ...legacy.filter(project => !library.some(item => item.id === project.id)).map(project => ({value: project.id, label: project.name + ' · existing'})),
        ]}/>
      </div>
      {!imported && <ProjectSearch project={live} runs={current.runs}/>}
      <div className="ws-header-actions">
        {me?.mode === 'server' && <span className="ws-user" title={me.user.email || me.user.id}>{me.user.name}</span>}
        <IconButton label="Project settings" icon={<Settings size={15} aria-hidden/>} disabled={!!imported} onClick={() => navigate(itemUrl('', 'settings'))}/>
        <Button onClick={() => setNewProject(!newProject)}>New project</Button>
      </div>
    </header>
    {newProject && <form className="ws-banner-form" aria-label="New project" onSubmit={event => {event.preventDefault(); void createProject();}}>
      <Field label="Project name" inline><TextInput value={projectName} maxLength={100} required autoFocus onChange={event => setProjectName(event.target.value)}/></Field>
      <Actions><Button type="submit" variant="primary">Create project</Button><Button onClick={() => setNewProject(false)}>Cancel</Button></Actions>
    </form>}
    {signedOut && <div className="ws-banner-row"><Banner tone="warning" title="Your sign-in has ended." action={<Button onClick={() => window.location.reload()}>Reload</Button>}>Reload to sign in again. Unsaved edits on this page are lost.</Banner></div>}
    {error && <div className="ws-banner-row"><Banner tone="danger" title="Something went wrong." action={<Button onClick={() => setError('')}>Dismiss</Button>}>{error}</Banner></div>}

    {imported ? <main className="ws-content ws-imported">
      <Panel title={imported.name} description={`Existing Streamlit project · revision ${imported.revision} · ${imported.saved_runs} saved results`} actions={<Button variant="primary" onClick={() => void createProject(imported.id)}>Import editable copy</Button>} flush>
        {catalogError && <div className="ws-panel-pad"><Banner tone="warning" title="Existing project list unavailable.">{catalogError}</Banner></div>}
        <DataTable label="Parts and systems" rows={[...imported.systems, ...imported.parts]} rowKey={entry => entry.id} columns={[
          {key: 'name', header: 'Name', cell: entry => entry.name}, {key: 'number', header: 'Number', cell: entry => entry.number || '—'}, {key: 'revision', header: 'Revision', cell: entry => entry.revision || '—'},
        ]}/>
      </Panel>
    </main> : <div className="ws-body">
      <ProductTree project={live} runs={current.runs} workspace={workspace} itemId={page ? '' : itemId} onSelect={selectItem} page={page}
        onMission={id => navigate(missionUrl(id))} onProfiles={() => navigate(profilesUrl())} onNewMission={() => void newMission()}/>
      {page ? <main className="ws-main">
        {page === 'profiles' ? <div className="ws-content"><ProfileLibrary key={live.id} project={live} onSaved={refresh}/></div>
          : <MissionPage key={live.id + ':' + page} project={live} revision={current.revision} runs={current.runs} missionId={page} onSaved={refresh} onOpenItem={selectItem}/>}
      </main> : <main className="ws-main">
        <ItemHeader project={live} revision={current.revision} item={item} kind={!item ? 'project' : isSystem ? 'system' : 'part'} usedIn={usedIn} onOpen={selectItem} onSaved={refresh}/>
        {partId && !item && <div className="ws-banner-row"><Banner tone="warning" title="That Part or System is no longer in this project.">Showing the whole project.</Banner></div>}
        <div className="ws-tabs"><Tabs label={(item?.name || live.name) + ' views'} items={tabs} value={tab} onChange={id => openTab(id)}/></div>
        <div className={'ws-content' + (tab === 'fmea' ? ' ws-content-fill' : '')}>
          <ItemScope.Provider value={itemId}>
            {tab === 'overview' && (item
              ? <ItemOverview key={workspaceKey} project={live} revision={current.revision} runs={current.runs} workspace={workspace} itemId={itemId} onSaved={refresh} onOpenItem={selectItem}/>
              : <ProjectOverview project={live} revision={current.revision} runs={current.runs} workspace={workspace} onOpen={selectItem} onSaved={refresh}/>)}
            {isDesignTab(tab) && <SystemDesign key={designMount.current.key} tab={tab} project={live} runs={current.runs} systemId={itemId} runId={runId} onSaved={refresh}/>}
            {tab === 'profiles' && <PartProfiles key={workspaceKey} project={live} revision={current.revision} partId={itemId} onSaved={refresh}/>}
            {tab === 'fmea' && <Studio key={workspaceKey} embedded project={live} runs={current.runs} userName={me?.user.name || 'Local user'} scopeId={itemId} onSaved={refresh}/>}
            {tab === 'analyses' && <div className="ws-stack">
              <Tabs size="sm" label="Analysis views" items={analysisTabs} value={['life', 'tools'].includes(view) ? '' : analysisView} onChange={id => id === 'catalog' ? openTab('analyses', {catalog: '1'}) : navigate(pageUrl({view: id, part: itemId || undefined}))}/>
              {analysisView === 'catalog' && <AnalysisCatalog key={workspaceKey} project={live} scope={itemId} onSaved={refresh}/>}
              {analysisView === 'analyses' && <AnalysisLibrary key={workspaceKey} project={live} runs={current.runs} scope={itemId} onSaved={refresh} onOpen={asset => navigate(analysisUrl(asset))} onRun={run => navigate(resultUrl(run))}/>}
              {view === 'models' && <ModelLibrary key={workspaceKey} project={live} revision={current.revision} runs={current.runs} initialOwner={itemId} lockOwner={!!itemId} onSaved={refresh} onOpen={run => navigate(resultUrl(run))}/>}
              {view === 'results' && <ResultsLibrary runs={itemId ? current.runs.filter(run => run.owner.id === itemId) : current.runs} onOpen={run => navigate(resultUrl(run))}/>}
              {view === 'life' && <LifeData key={workspaceKey} project={live} parts={live.parts} selected={itemId} runs={current.runs} familyParts={live.fmea.family_parts} initialRun={runId} sampleRun={sampleRun} onSaved={refresh}/>}
              {view === 'tools' && <Workbench key={workspaceKey} project={live} runs={current.runs} onSaved={refresh} initialTool={toolId} initialRun={runId} showNavigation={!itemId} onLifeData={(owner, sample) => {setSampleRun(sample); navigate(pageUrl({view: 'life', part: owner}));}}/>}
            </div>}
            {tab === 'tests' && <div className="ws-stack">
              <Panel title="Tests and requirements" description={`Test plans and reliability allocations${item ? ' for ' + item.name : ''}.`} actions={<>
                <Button onClick={() => openTab('analyses', {catalog: '1', method: 'Test Planning'})}>New test plan</Button>
                {(isSystem || !itemId) && <Button onClick={() => openTab('analyses', {catalog: '1', method: 'Reliability Allocation'})}>New allocation</Button>}
              </>}>
                <AnalysisLibrary key={workspaceKey} project={live} runs={current.runs} scope={itemId} workspaces={testWorkspaces} onSaved={refresh} onOpen={asset => navigate(analysisUrl(asset))} onRun={run => navigate(resultUrl(run))}/>
              </Panel>
            </div>}
            {tab === 'data' && <DatasetManager key={workspaceKey} scope={itemId} project={live} runs={current.runs} onSaved={refresh} onOpen={asset => navigate(analysisUrl(asset))}/>}
            {tab === 'reports' && <ReportBuilder key={workspaceKey} scope={itemId} projectId={live.id} runs={current.runs} onSaved={refresh}/>}
            {tab === 'settings' && <ProjectSettings key={workspaceKey} project={live} revision={current.revision} onSaved={refresh} onImported={id => {switchProject(id); return refresh();}}/>}
          </ItemScope.Provider>
        </div>
      </main>}
    </div>}
  </div>;
}

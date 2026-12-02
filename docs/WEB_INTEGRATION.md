# Unified web workstation

The React/TypeScript workstation combines the FMEA editor with the existing Python reliability engines. Local mode binds to `127.0.0.1` and records edits as **Local user**. Server mode, for a team behind company sign-in, records each signed-in person; see [SERVER.md](SERVER.md).

## Run

Use Node 22.13 or newer and the repository's locked Python environment:

```sh
uv sync --locked
npm ci
npm run dev
```

Open the printed address, normally `http://127.0.0.1:4173`. `PORT` changes the port. `RELIABILITY_PYTHON` selects an interpreter with the locked dependencies. Stop with Ctrl+C.

Data lives in the ignored `.integration-data/` directory. `RELIABILITY_WEB_DATA` selects another directory. The project selector can import an editable copy of an existing `projects/*/project.sqlite3`; those original databases are opened read-only and never changed.

## Using the workstation

- **Parts / Systems:** create or edit identities, filter/sort the library, archive items, select Part models, and open their analyses or FMEA. System reliability includes the original RBD/fault-tree renderer, block selection, zoom/pan and SVG export.
- **Life Data / Tools:** dedicated controls expose the original models, methods, diagnostics and chart choices. Fitting runs on explicit request; lighter view/exploration changes update live previews. Cancel abandoned calculations. Save a result explicitly to retain an immutable snapshot.
- **Analyses:** keep named input drafts independently of calculated results; copy, rename, reassign, archive or reopen studies. Owner-specific session drafts retain working controls. Saved runs reopen exact original settings and observations.
- **Datasets:** import mapped CSV or edit rows, save immutable versions, distinguish label correction from physical conversion, duplicate datasets, and start analyses. Analyses pin a dataset version; later edits cannot silently rewrite old calculations. Loading a physically converted version also converts dimensioned analysis controls.
- **Models:** search saved model versions, pin eligible positive-lifetime models to Parts, or create maintenance/duration plans. Allocation, mission and mechanism results also provide direct linked-work creation.
- **Results:** search and reopen frozen runs with plots, complete tables, assumptions, provenance and exports. JSON, CSV, interactive HTML charts, PNG, PDF/HTML reports and scenario ZIP are available.
- **Reports:** compose and order saved results, choose individual charts/tables/data, write an executive summary, preview, export PDF/HTML/ZIP, save an immutable report or reuse its outline.
- **Project:** rename, import native or Streamlit ZIP backups, export the full native database, inspect history or restore earlier inputs as a new revision. Completed runs and reports remain available after restoration.
- **FMEA:** all six synchronized analysis views and compact revision diffs are retained. Life Data evidence links pin a saved model and applicability statement; later fits do not replace evidence or change risk ratings. Different-field concurrent edits merge; conflicting shared-field edits require resolution.

## UI structure

The interface is organized around the product rather than kinds of work:

- **Product tree** (left): the project, the top-level system with the subsystems and parts in its latest saved System Reliability design, missions and the profile library, every system, and every part. A red dot marks a part with a high-criticality FMEA row and no evidence; a green dot marks items with saved results.
- **Item tabs**: every Part, System and the project have the same tabs: Overview, FMEA, Analyses, Tests & requirements, Data and Reports (plus Settings for the project). Changing the item keeps the tab; changing the tab keeps the item. URLs keep the `part` and `view` parameters.
- **System designs** are edited directly on the diagram (`web/analysis/SystemDesigner.tsx`). A "+" on a line adds in series, including beside a member of a parallel or K-of-N group (that branch becomes a series group); the fork button under a parallel or K-of-N group adds a branch; dropping a part on a block puts it in parallel; dropping on a group's background adds to the end of that group. Drag from the palette, or click an item and then where it goes. Palette items and blocks are drag sources with the button role rather than native buttons, so dragging works in Firefox and Safari too. New Series, Parallel and K-of-N groups come from the Groups section of the palette (dropped in a gap they start empty; dropped onto a block they take it as their first member), or by Shift-clicking blocks that sit side by side and choosing Group in series, Group in parallel or Group as K of N. Groups stay as made; Ungroup and Remove are explicit. The selection bar changes a block's part and model, a group's logic and K, and duplicates, moves, ungroups or removes. Edits are undoable, and the tree operations in `web/analysis/systemTree.ts` keep the diagram normalized. The calculated diagram, fault tree and block equations are on the second tab.
- **Analysis screens** share one frame (`LiveAnalysis`): a sticky action bar with the calculation state and save action, inputs on the left and results on the right. The lifecycle lives in `web/analysis/useAnalysisSession.ts`.

Code layout:

| Path | Contents |
| --- | --- |
| `web/ui/` | Design tokens (`tokens.css`) and the component kit. `?view=kit` shows every component. |
| `web/shell/` | Header, item header, project overview, shared item data (`itemData.ts`), shell styles and `forms.css`, which puts the remaining legacy tool controls on the tokens. |
| `web/components/` | Tab content and the per-method analysis screens. |

New screens use kit components only. Use one primary button per area, put secondary row actions behind a row `Menu`, and use `RecordLink` for links to other records. Legacy `workstation.css` and `fmea.css` remain for the FMEA worksheet and the inner controls of the tool screens.

## Implementation and storage

`packages/fmea-domain/` contains the FMEA domain rules. `web/` is the React application. `services/project-api/` owns HTTP, project selection, jobs, assets and revisions. Private `integration_*.py` adapters reuse the original calculation, chart, validation, snapshot and report implementations. The adapters do not write project databases.

Each project revision is a xitdb transaction containing identities, FMEA state, audit events, assets and saved-result/report references. Results contain frozen observations, settings, source dependencies, owner identity, evidence and calculation/build provenance. Requests resolve source models on the server; browser-provided fitted payloads are not trusted. A bounded server cache reuses fitted results for chart/view changes.

Requests carry the selected project explicitly. Background saves and cancellations cannot be redirected by switching projects. Repeated saves/handoffs are idempotent, and stale input versions are rejected. One application process owns each project directory; a competing writer is rejected, and a terminated writer's lock can be reclaimed after restart. Corrupt or ambiguous lock metadata fails closed.

Streamlit imports copy latest editable inputs and all frozen runs into the web store, retaining original IDs and source provenance. Native backup copies preserve the complete web revision history under a new project identity. Historical Streamlit project documents remain in the original SQLite/ZIP; they are not recast as web FMEA revisions.

Process-flow requirements retain stable identities across exact-text reordering. Equal-length replacements retain unmatched entry identities; insertions/deletions create or retire unmatched branches. Make combined renames and moves as separate edits to avoid ambiguous matching. Identical requirements preserve their relative order.

## Verification

```sh
npm run typecheck
npm run test:web
npm run build
uv run --locked python -m quality check
uv run --locked python -m pytest --ignore=tests/browser
uv run --locked python -m pytest tests/browser
RELIABILITY_NODE=$(which node) uv run --locked python -m pytest tests/browser/web --browser chromium
```

The web tests cover calculations, cancellation, immutable saves, independent/conflicting FMEA edits, exact historical reads, retries, pinned evidence, owner/project validation, dataset/analysis versions, atomic handoffs, report persistence, backups/restoration and crash recovery. Python adapters are compared with the Streamlit app's functions across model families, methods, plots and non-default settings; frozen imported snapshots are rendered without refitting.

## Deployment boundary

Server mode takes the signed-in person from the company sign-in proxy; every signed-in person is an editor of every project. Project-level roles and multi-user load targets are not implemented. Backup, restore and deployment are in [SERVER.md](SERVER.md). The original Streamlit application remains available until the team deployment is accepted.

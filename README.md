# Reliability Workstation

A web workstation for reliability engineering: life data, accelerated testing, system models, test planning and FMEA, organized around the Parts and Systems of a project. It runs on one computer or as a shared team server behind company sign-in. Calculations use [the `reliability` library](https://github.com/MatthewReid854/reliability) and independent engines for methods the library lacks.

## Capabilities

**Projects, Parts and Systems**
- Projects hold Parts, Systems and Missions. Every analysis, test plan and profile belongs to one of them.
- Datasets are versioned and shared between analyses, with CSV import, column mapping, unit conversion and recorded engineering evidence.
- Saved results are immutable and reopen without refitting. Each records its inputs, software versions and source hashes.
- Reports build PDF and HTML from saved results. Projects export and import as ZIP archives.

**Life data**
- 18 models: Weibull, Lognormal, Exponential, Normal, Gamma, Gumbel, Loglogistic, Beta, shifted variants, mixtures, competing risks, and defective and zero-inflated Weibull.
- MLE, least squares and rank regression, with right censoring and grouped counts.
- Probability plots, goodness-of-fit tests, likelihood profiles, and confidence bounds on parameters, percentiles and curves.

**Accelerated life testing**
- Single-stress models (exponential/Arrhenius, Eyring, power) and dual-stress models (dual-exponential, power-exponential, dual-power), each with a choice of lifetime distribution.
- Generalized Eyring, thermal-cycling (Coffin–Manson, Norris–Landzberg) and static-stress mechanism fits.

**Systems**
- Reliability block diagrams and fault trees: series, parallel, K-of-N, subsystems, standby groups with switching, and deployment items.
- Survival, hazard, percentiles and restricted mean life, with confidence bands from the pinned Part fits.
- Importance measures and minimal cut sets.
- Design comparison, and reliability allocation by equal, ARINC and feasibility-of-objectives methods.
- Phased missions: phase timelines, operating modes with On, Warm, Cold and Off states, and requirements that change by phase.

**Test planning**
- Reliability demonstration (zero- and failure-allowed binomial), MTBF and MTTF exposure plans, sequential tests, and test duration from a fitted model.

**Other tools**
- Distribution explorer and simulation, and stress–strength interference.
- Mission profiles: cumulative damage over load profiles.
- Repairable systems: Crow–AMSAA, Duane, MCF, and minimal repair.
- Maintenance planning: optimal age and block replacement intervals.
- Physics of failure: S–N and strain-life fatigue, Miner damage, and Paris crack growth.

**FMEA**
- DFMEA, PFMEA, supplier and software FMEA, process flow and control plan.
- Revision history and conflict-checked edits. Rows link to the analyses that supply their evidence.

## Architecture

```
browser ── React UI (web/) ──HTTP──▶ Node project API (services/project-api)
                                          │  project store (xitdb files)
                                          │  FMEA rules (packages/fmea-domain)
                                          └─▶ Python calculation bridge (integration_bridge.py)
                                                 └─ engines (*.py, reliability_core/)
```

- **UI:** React and TypeScript, built with Vite. Plotly draws the charts.
- **Project API:** stores projects, versions and saved results, applies FMEA commands, and runs calculations. Each calculation runs in its own Python process, under a concurrency limit and a time limit.
- **Engines:** Python modules, one per method. `reliability_core` holds the shared core, kept independent of UI and storage.
- **Modes:**
  - **Local mode** listens on `127.0.0.1` and records edits as the local user.
  - **Server mode** serves the production build and takes each person's identity from a sign-in proxy (nginx with oauth2-proxy).
- **Legacy app:** the original Streamlit app (`app.py`, `*_ui.py`) still runs on the same engines. It will be removed after the team deployment is accepted.

## Workflow

1. Open a project, or the built-in example **Cooling unit**.
2. Add a Part, attach failure data, and fit a Life Data or ALT model.
3. Build a System from Part instances. Each instance pins its fit and revision, so later edits don't silently change a result.
4. Calculate the System, optionally over a Mission's phases. Review the curves, importance and cut sets.
5. Allocate targets to Parts, or plan a demonstration test from a requirement.
6. Link FMEA rows to the analyses behind them, and build a report from saved results.

## Run locally

Needs [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node 22.13 or newer.

```sh
uv sync --locked
npm ci
npm run dev
```

Open http://127.0.0.1:4173. Data is stored in `.integration-data/`, or in the directory named by `RELIABILITY_WEB_DATA`.

## Team server

`npm run build`, then `npm start` in server mode behind the sign-in proxy. [SERVER.md](docs/SERVER.md) covers configuration, deploy files, backups and the acceptance steps.

## Development

`uv run --locked python -m quality <gate>` runs the checks that CI runs:

| Gate | What it runs |
| --- | --- |
| `check` | Ruff, Pyrefly, import contracts, Vulture |
| `test` | Python tests (3.12 and 3.13) |
| `web` | TypeScript, ESLint, API tests, build, `npm audit` |
| `browser` | Playwright in Chromium, Firefox and WebKit |
| `security` | gitleaks, pip-audit, Semgrep, Trivy |

[QUALITY.md](docs/QUALITY.md) covers setup and policy. [VALIDATION.md](docs/VALIDATION.md) lists the independent numerical checks.

## Documentation

| Document | Contents |
| --- | --- |
| [Parts and systems](docs/PARTS_AND_SYSTEMS.md) | System calculations, uncertainty and allocation |
| [Systems of systems](docs/SYSTEM_OF_SYSTEMS.md) | Subsystems, phased missions, standby and deployment |
| [Mission profiles](docs/MISSION_PROFILES.md) | Cumulative-exposure equations and limits |
| [Capability audit](docs/CAPABILITY_AUDIT.md) | Coverage of the `reliability` library |
| [Web workstation](docs/WEB_INTEGRATION.md) | Running and testing the web app |
| [Team server](docs/SERVER.md) | Hosting behind company sign-in |
| [Glossary](CONTEXT.md) | Domain terms |

## License

[MIT](LICENSE).

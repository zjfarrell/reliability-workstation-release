# Quality and validation

This process protects development of Reliability Workstation as a shared internal engineering service. Passing its checks is required evidence for a release; it does not certify every engineering method or make the current local application ready for company-wide hosting.

## Known limitations

- **Pyrefly.** The recorded diagnostics in engine and bridge modules are false positives from branches the checker cannot correlate and from incomplete third-party stubs. They stay in the baseline.
- **Streamlit.** The Streamlit fit-recovery browser tests can time out under heavy machine load. Streamlit is being retired.
- **Calculation limits.** Very large calculation settings are bounded by the 3-minute timeout, the Python queue and two running calculations per person. The engines do not have their own size limits.

## Developer setup

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run from the repository root:

```sh
uv sync --locked --group mutation
uv run --locked playwright install chromium firefox webkit
npm ci
uv run --locked python -m quality.install_security_tools
uv run --locked pre-commit install
```

Linux browser hosts also need Playwright's system dependencies: `uv run --locked playwright install --with-deps chromium firefox webkit`. The scanner installer supports Apple Silicon macOS and x86-64 Linux, validates the official release SHA-256, and installs only into `quality-results/tools`. Add and verify a platform's checksum before extending it. Scans download vulnerability databases; Semgrep runs in a separate uv tool environment to avoid changing the application's dependency graph.

The default interpreter is Python 3.13.16; CI tests both 3.12 and 3.13. Tool and application versions are resolved in `uv.lock`. uv itself is pinned to 0.13.4 in development and CI. Ty is not installed or configured.

## Commands and gates

| Command after `uv run --locked` | Coverage and failure policy |
| --- | --- |
| `python -m quality check` | Lock/export consistency; Ruff formatting, imports, errors, bug patterns, blind `except`, naive datetimes, stray `print`, performance and Ruff-specific rules; Pyrefly; deptry; import-linter; Vulture. All failures block CI. |
| `python -m quality test` | Non-browser pytest suite in parallel and in random order, with warnings from our code as errors. Includes Streamlit AppTest, Hypothesis, independent numerical references, storage races and rollback. Writes JUnit and coverage reports; coverage floors block CI. `HYPOTHESIS_PROFILE=thorough` runs every property test with 20 times the examples before a release. |
| `python -m quality web` | TypeScript checking, ESLint (recommended, React hook and promise rules) with no warnings allowed, the web API tests with coverage floors (90% lines, 80% branches), the production build and `npm audit` of runtime packages (High/Critical fail). Needs Node 22.13+ and `npm ci`; `NPM_CLI` and `RELIABILITY_NODE` locate them when they are not on `PATH`. |
| `python -m quality browser` | `tests/browser/web` covers the React workstation against a disposable Node server in Chromium, Firefox and WebKit: core workflows, server mode behind a stand-in sign-in proxy with the production build and its Content Security Policy, and an axe-core WCAG 2.1 AA scan of the main screens (serious and critical findings fail). It needs Node 22.13+ on `PATH` or in `RELIABILITY_NODE` and `npm ci`, and is skipped locally without Node. The Streamlit suite runs in Chromium only, until Streamlit is retired. Failed runs retain traces. |
| `python -m quality security` | Gitleaks full available Git history and working tree; pip-audit runtime and development locks; reviewed local Semgrep rules; Trivy filesystem vulnerability/configuration checks; runtime CycloneDX SBOM. Findings fail the relevant scan; Trivy blocks High/Critical. |
| `--group mutation python -m quality mutation` | mutmut changes the typed core and evaluates its dedicated tests. Runs weekly and on demand; survivors are reported for review, not yet a release threshold. |
| `python -m quality manifest` | Records commit, dirty-worktree status, interpreter/platform, installed packages and lock hash for the validation environment. |

Use `uv run --locked ruff format .` and `uv run --locked ruff check --fix .` for routine cleanup. Pre-commit runs formatting, lint, the Pyrefly debt check, core architecture contracts and a staged-secret scan. CI reruns checks independently of hooks. Test and browser storage is disposable; tests must not use real project databases.

`.github/workflows/quality.yml` runs static checks, the Python matrix, browsers and security on pull requests and pushes to main, with weekly rescans. Third-party actions are pinned to commits and receive read-only repository permissions. Once the workflow has run on GitHub, configure branch protection to require `static`, `tests (3.12)`, `tests (3.13)`, `web`, `browser`, and `security`. Repository files cannot activate that hosting setting. Mutation is additional scheduled evidence. Retained reports live in `quality-results/`; browser traces can contain test inputs, so use synthetic fixtures only.

Where the hosting plan does not support branch protection, reviewers verify all six checks on the exact PR revision before merging. That is a manual release policy, not an enforced repository rule.

## Type debt and architecture

The Pyrefly baseline records **944 existing errors**, largely in unannotated application code and tests. A green check means no growth in those recorded diagnostics, not that all code is type-correct. Checking includes unannotated function bodies. No errors are recorded in `reliability_core` or the quality tooling.

Pyrefly 1.3.2's native concise-description matching is set-based. `quality/typecheck.py` additionally compares counts per file, diagnostic kind and description, so an extra occurrence cannot silently reuse an existing baseline entry. It also fails when resolved findings remain in the baseline. See [Pyrefly's baseline documentation](https://pyrefly.org/en/docs/error-suppressions/).

Fix findings as affected code changes. After confirming that a change resolves errors, regenerate and review the baseline:

```sh
uv run --locked pyrefly check --baseline-error-level=error --baseline quality/pyrefly-baseline.json --update-baseline --output-format=json
uv run --locked python -m quality.typecheck
git diff -- quality/pyrefly-baseline.json
```

The first command may exit nonzero because it displays existing errors. Baseline updates must remove resolved debt; do not accept new entries to make CI pass. Tool upgrades require explicit review of diagnostic changes. The current matcher cannot distinguish replacing one occurrence with an identical diagnostic in the same file; code review still matters.

`reliability_core` is the first independent package boundary: percentile parsing, unit conversions and identity generation. Root import wrappers preserve existing callers. Import-linter forbids core dependencies on UI/storage/reporting and rejects cycles among core modules. The rest of the application is more tightly coupled; move calculations behind this boundary incrementally. The contracts do not claim that every calculation is already isolated.

## Test evidence and numerical correctness

The [engineering validation register](VALIDATION.md) records independent cases, source discrepancies, tolerances, assumptions and outstanding review. It includes failure-allowed binomial plans, fixed-exposure and fixed-failure mean-life bounds, sequential decisions and a closed-form censored ALT fit, alongside the published Life Data and generated system references.

Coverage includes application modules even when tests never import them. The enforced floors are **90% combined statement/branch coverage**, **84% overall branch coverage**, and **90% branch coverage in each core module**. Raise these as gaps close. Coverage is execution evidence, not proof of correct mathematics.

The validation layers are:

| Area | Evidence in the repository | Remaining release work |
| --- | --- | --- |
| Reliability demonstration | Independent all-pass formulas, exact finite-binomial enumeration and bounds, published sequential entries and exact likelihood-ratio boundaries/first-crossing decisions | Engineering sign-off, additional risk settings and achieved sequential error-rate studies. |
| Mean exposure | Independent zero-failure bound, Poisson-sum inversion for nonzero failures and both stopping rules, one/two-sided bounds and published NIST factors | Engineering review of censoring/stopping assumptions and representative operating ranges. |
| Units and percentiles | Independent conversion constants; generated round trips, ordering, uniqueness and rejected inputs in `tests/core` | Review supported physical quantities and numerical ranges against actual company usage. |
| System reliability | Generated independent enumeration of all component states; existing nested-system and density tests | Approved benchmark cases and review of independence/redundancy assumptions. |
| Censored life data | `test_published_life_references.py`: NIST Weibull MLE and Lognormal AIC, independent Lognormal score equations, grouped counts, time-unit changes, parameter uncertainty and quantile bands | Broader censoring patterns, extreme tails and engineering reviewer sign-off. |
| Distribution, ALT and physics methods | Closed-form two-cell censored exponential ALT coefficients and uncertainty with grouped observations and unit scaling, plus existing regression/upstream/application tests | Broader independent references for other families and physics methods; see the validation register. An upstream comparison alone is not an independent oracle. |
| Persistence | Simultaneous writers, transactional rollback, consistent backups during writes, killed-writer rollback, actual SQLite FULL and generated edit/restore sequences | Upgrade/restore drills and representative multi-user load on the intended server. |
| User interface | Streamlit AppTest and real Chromium CSV mapping, invalid replacement, direct grid editing, fit/save/reopen, PDF/HTML report recovery and diagram tests | Long fits, reconnects, independent user sessions and broader browser engines. |
| Import/display boundaries | Malformed project archives, untrusted SVG labels and browser HTML payloads | Fuzzing at larger scale, resource-exhaustion limits and deployment-level authorization tests. |

New engineering reference cases should record the independent formula or published source, inputs, expected units, expected result, tolerance and why that tolerance is acceptable. Separate float-rounding tolerance from model and measurement uncertainty. Include boundaries, monotonicity, extreme tails, invalid values and failure behavior. Seed stochastic reference cases; Hypothesis's CI profile is deterministic, while local runs continue exploring examples. Do not derive the expected value by calling the same implementation being tested.

The published life-data case uses [NIST/SEMATECH Handbook 8.4.1.3](https://www.itl.nist.gov/div898/handbook/apr/section4/apr413.htm): ten observed failures in hours and ten units right-censored at 500 hours. The HTML table begins at 54 hours; its linked R script begins at 55 hours and has different expected results. Tests use the HTML data and its rounded Weibull parameters and Lognormal AIC. Independent Lognormal likelihood-score equations additionally check convergence. Two-parameter Lognormal fitting centers log-times by normalizing time units, then restores parameters, intervals and likelihood scores to the original units; without that, the optimizer stops early on this case and B10 shifts by about 6.5%. Regression checks span a millionfold smaller and larger unit, preserve grouped counts, and cover a fixed sigma. Tolerances in the tests describe numerical precision; they do not quantify model uncertainty or constitute engineering approval.

Mutation testing targets the small core, so it cannot establish test strength across all engineering workspaces. Investigate surviving mutants and distinguish behavior-changing survivors from equivalent code or wording-only changes. The quality command explicitly retests every core mutant to avoid reusing stale results after tests change. CI starts from a fresh checkout.

## Dependencies, security and reproducibility

`pyproject.toml` declares dependencies, `uv.lock` fixes their resolution, and `requirements.txt` is a hashed runtime export. Regenerate the export after an intentional dependency change:

```sh
uv export --locked --no-default-groups --no-emit-project --no-header --format requirements.txt --output-file requirements.txt --quiet
```

Use targeted upgrades, inspect the lock diff, regenerate the export, and run all gates. Updating a direct dependency with an exact version also requires changing its declaration. See [uv's locking and sync behavior](https://docs.astral.sh/uv/concepts/projects/sync/). A production environment should be created with `uv sync --locked --no-default-groups`; developer tools belong in development/CI. For a pip-only runtime, install the generated export with `python -m pip install --require-hashes -r requirements.txt` using a supported Python version.

Ruff's security rules and the ten local Semgrep rules overlap intentionally. Semgrep guards dynamic execution/deserialization, shell subprocesses, archive extraction, SQL interpolation, disabled TLS verification, unsafe YAML loading and UI code bypassing the authorized storage adapter; on the Node server it guards shell commands, dynamic code and file paths built from requests (only `confine()` may turn a URL into a path). Positive and negative scanner fixtures run before each security scan; these snippets are never executed. These narrow rules do not constitute a full security audit. pip-audit detects known Python-package advisories, not malicious packages or vulnerabilities without advisories. Vulture currently gates only its highest-confidence findings; lower-confidence dynamic-code cleanup needs review. deptry checks dependency declarations, not vulnerability or license policy.

Trivy currently scans the repository and its lockfiles. There is no container or deployment manifest to validate yet; add image and infrastructure scans when those artifacts exist. Vulnerability scans require network access or company-managed mirrors, and their answers change as advisory databases change. Keep scheduled rescans. No broad security-findings baseline is installed. Any future exception needs a specific finding, reason, owner, compensating control and expiry.

The runtime SBOM and environment manifest describe dependencies and validation provenance. New result snapshots also record software versions, source/lock hashes, units and submitted engineering evidence; historical snapshots without these records remain explicitly unspecified. Background fits capture software provenance at calculation startup and freeze the submitted evidence. These records are not a signed build attestation or engineering approval. Verify historical-result replay through upgrades.

## Shared-server release requirements

Team hosting of the React workstation is described in [SERVER.md](SERVER.md). The company's sign-in runs at a reverse proxy (nginx with oauth2-proxy, or IT's gateway). The Node server accepts a person's identity only from that proxy, records each change under that person, and refuses every other request. Every signed-in person can edit every project, so restrict who can sign in at the identity provider.

Tests cover identity headers sent from other hosts, the proxy secret, Host and Origin checks, the production build's security headers, the private data directory, malformed requests, the calculation queue, and backup and restore. They use a stand-in for the proxy, so they do not replace checks on the company's own host and identity provider. Before opening access to engineers, complete:

1. Live sign-in, sign-out and session expiry through the company proxy. Confirm that a request sent straight to the Node port is refused.
2. TLS, proxy timeouts and upload limits as listed in SERVER.md, with a service account that owns a `chmod 700` data directory.
3. A backup schedule with off-host copies, a timed restore on the actual host, and an upgrade and rollback rehearsal.
4. Capacity tests with concurrent engineers running fits, against agreed latency targets. Tune `RELIABILITY_MAX_PYTHON` from the results.
5. Engineering review of the numerical validation register for the methods the company will rely on.

No company server, identity-provider application, certificate, firewall rule or backup schedule has been set up from this repository. The Streamlit server guide stays in [SERVER_STREAMLIT.md](SERVER_STREAMLIT.md) until that app is retired.

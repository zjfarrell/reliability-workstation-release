# Parts, systems, and inspectable calculations

## Organization

Projects organize Parts and Systems. Every analysis, test plan, and mission profile
has one owning Part or System; a workspace is a tool used on that owner's work,
not the organizational home of the record.

A System is a named configuration of installed Part instances defined through
its System Reliability analysis. The RBD and fault tree describe that same
configuration. The System remains identifiable when its calculation is rerun;
saved results pin the configuration and input model versions used at the time.
Other analyses, such as analysis of observed whole-system failures, and the
System's test plans and mission profiles belong alongside its diagram analysis.

Ownership and reuse are separate relationships. A Part may appear in several
Systems. A System-owned mission profile may be referenced by analyses of its
Parts; those references must be visible and retain the exact version used in
saved results. Reuse must not silently move ownership, duplicate records, or
update historical calculations.

Navigation is Project → Parts / Systems → selected item → Analyses,
Test plans, Mission profiles, and Models / Diagrams. Searchable tables provide
the Parts and Systems entry points. Creating work from an item inherits that
owner; general creation requires an owner. Workspace changes keep the current
owner and must not create unrelated analyses merely by navigating.

Project Overview stays focused on summaries, project settings, and reports.
Reports can combine work across owners while identifying each source Part or
System. Calculations continue to expose equations, substituted inputs, curves,
assumptions, and source versions.

`organization.py` owns association validation, inherited ownership, stable System
identity, and additive migration. Analysis and profile records use mutually
exclusive `part_id` / `system_id` references. System records point to their primary
System Reliability analysis. Saved runs capture owner names and revisions for
reporting without looking up mutable labels.

Loading older projects preserves IDs, data, saved results, and source links.
System Reliability analyses identify their corresponding Systems; Part
associations are retained. Profiles with exactly one known owner through their
existing analyses inherit that association. Ambiguous work appears under Needs
assignment, where users assign it explicitly before editing. Empty projects and
portable ZIP imports are supported. Historical result snapshots are not rewritten.

A new installation starts with the synthetic Cooling unit example. Clearing the
local demonstration projects is a deliberate maintenance action, not an app
startup behavior; archived project folders remain recoverable outside `projects`.

## Workflow and storage

1. Create a Part with name, number, revision, and optional description.
2. Create owned analyses, test plans, and mission profiles. Existing unassigned analyses can be assigned explicitly. Datasets remain project assets with visible consumers; using data or a saved model does not change ownership.
3. For reliability prediction, explicitly choose a saved positive-lifetime Life Data or ALT fit as the Part's system model. Allocation can begin before models exist.
4. Add installed instances to a system. Instances copy the exact fit payload, source run, data version, units, conditions, and Part revision. Reusing one Part creates separate physical instances with an independence assumption, not one repeated physical event.
5. Build nested series, parallel, and K-of-N groups. RBD and fault tree are views of this one structure.
6. Calculate and save a result. Reopening restores the JSON snapshot without refitting. Project history and portable archives retain Parts, drafts, and results. Updating an instance model is explicit.

Existing projects remain valid through additive migration. New work requires an owner; unassigned legacy records remain recoverable until assignment.

The Systems library and System Reliability workspace share an always-visible
diagram editor. Selecting a block stays on the current page and reruns only the
editor fragment; it neither saves a project version nor recalculates results.
Structural edits autosave and invalidate affected calculations. The installation
operation accepts a project Part identity, verifies its membership, then copies an
independently identified instance with its selected model if available. Prediction
requires a model for every instance; allocation does not. Connection groups are
logical arrangements, not additional Parts.

## Calculation contract

For independent children with survival R_i(t), series survival is the product of R_i; parallel survival is one minus the product of (1-R_i). For K-of-N, expand the probability-generating polynomial product [(1-R_i)+z R_i] and sum coefficients j=K..N. This supports unequal child reliabilities and nested groups. Propagating each coefficient's derivative gives the system density without finite differencing. Hazard is f/R; cumulative hazard is -log R; CDF is 1-R. FIT is hazard per hour times 10^9, not a separate fitted model.

Series success becomes an OR failure gate; parallel success becomes an AND failure gate; K-of-N success becomes N-K+1-of-N failure. Distinct node identities are required. Shared physical failures cannot be represented by copying a leaf.

Part time is converted to the source model's unit, including the derivative scale needed for density. Cycles cannot be converted to hours without a physical conversion model. ALT sources are evaluated at their pinned constant use conditions, converting temperatures to kelvin. The calculation sheet shows the conditional lifetime distribution and the fitted stress-life law.

Life percentiles solve R(t)=1-q numerically. Restricted mean life integrates R over the explicitly reported finite horizon; it is not presented as full MTTF. Curves omit exactly zero because valid model densities may be singular there. Hazard is unavailable where survival underflows to zero.

### Importance and minimal cut sets

System reliability is multilinear in each part's survival R_i, so the **Birnbaum importance** of a part is exactly R_sys(R_i = 1) - R_sys(R_i = 0): the system reliability with that part never failing minus the system reliability with it failed from the start. **Criticality** is Birnbaum times (1 - R_i) / (1 - R_sys), the share of system failure probability attributable to the part, and **improvement potential** is R_sys(R_i = 1) - R_sys. Each is reported at the operating life, ranked by Birnbaum, and charted over time (**Importance over time**) for the five highest-ranked parts. For a phased mission the part is held working through every phase, or failed throughout, and the values are for the whole mission.

**Minimal cut sets** come from the success logic alone. Parts are distinct instances, so a group fails exactly when more than N - K of its members fail, and each cut set is the union of one cut set from each failed member. Off elements are failed and not-required groups cannot fail; a cut set with no elements means the logic fails without any failure. A cut set's probability is the product of its parts' failure probabilities at the operating life. Enumeration lists cut sets of up to six parts, lowering that order until at most 1,000 fit; the summary states the order when larger ones were left out. A phased mission lists cut sets for each run of consecutive phases with the same requirements, with probabilities at the end of the last phase in the run.

This evaluator covers static, conditionally independent, nonrepairable systems with active redundancy. Standby groups and deployment items (see [Systems of systems](SYSTEM_OF_SYSTEMS.md#standby-groups-sparing)) extend it with switched spares and one-shot items; spares are modelled only in standby groups, and a parallel or K-of-N group may not mix working and dormant members. It does not model repair, common cause, shared physical events, load sharing, variable mission conditions, or the prototype's Bayesian component/system evidence update. Those need explicit extensions to the calculation contract rather than additional diagram decorations.

## Parameter uncertainty

System survival propagates the saved parameter covariance by a first-order delta method:
`Var(R_system(t)) ≈ Σ_g gradient_g(t)ᵀ Cov_g gradient_g(t)`.
Each `g` identifies a distinct fitted parameter vector. Within-fit covariance is retained.
For a K-of-N gate, the derivative with respect to child reliability is the probability
that exactly K−1 of its other children work; these derivatives compose through nested
groups. Analytic distribution derivatives are used except for Gamma shape, which uses
a five-point numerical derivative. ALT derivatives map conditional lifetime parameters
back to the full stress-life coefficient covariance at each instance's pinned conditions.

Instances sharing a fit add their gradients **before** applying its covariance. Their
physical lifetimes can be independent even though uncertainty about their common model
is shared. The identity ignores presentation-only snapshot changes and use conditions;
identical fits to the same recorded data are shared across analyses. Different fits
that reuse a recorded dataset, data hash or analysis are rejected for interval calculation
because their joint covariance is unknown. Other source datasets are assumed independent;
unrecorded overlapping samples cannot be detected. Sources pin dataset identity in new
snapshots; older sources also use their data hash and analysis identity.

Phased missions, standby groups and deployment items find the same gradients
numerically: each fit is moved 0.01 standard deviation both ways along each axis of
its covariance and the mission calculation is repeated (see [Phased
uncertainty](SYSTEM_OF_SYSTEMS.md#phased-uncertainty)).

Two-sided survival intervals use `log(-log(R))`, keeping bounds in [0, 1]. CDF and
cumulative-hazard bounds transform those endpoints. At a life quantile `t_q`, implicit
differentiation gives `gradient(t_q) = gradient(R(t_q)) / f_system(t_q)`; intervals use
the log of positive time. These are approximate pointwise parameter-confidence bounds,
not simultaneous bands or individual-system prediction intervals. Fixed shape/spread
constraints are treated as known. Model selection, uncertain future conditions,
measurement error and dependence among physical failures are excluded. Small samples,
heavy censoring and extrapolation can impair coverage.

Supported sources are unshifted MLE Weibull, Lognormal, Exponential, Gamma and Loglogistic,
and Weibull/Lognormal/Exponential ALT fits under any supported single/dual-stress law.
Covariance must be finite and positive definite on estimated parameters, checked on the
correlation scale. Known fixed parameters may have zero variance; an all-zero covariance
is unavailable, not certainty. Shifted, compound and non-MLE fits currently retain point
estimates. Missing or unsupported sources disable **all** system intervals; partial
covariance is never presented as complete uncertainty. Rounded probability endpoints
and unresolved quantile bounds are marked unavailable. Density, hazard, FIT and restricted
mean have no intervals in this version.

**Uncertainty details** shows source-fit shares of estimation variance at the operating
life, not probabilities that those parts cause system failure. The confidence setting,
source grouping, method, bounds and shares are saved with the result and exported without
refitting. Existing point-only snapshots remain readable and unchanged. Calculating again
adds uncertainty; changing confidence invalidates the displayed calculation until rerun.

Method references: [NIST covariance propagation](https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-appendix-law-propagation-uncertainty)
and the [reliability library's confidence-interval derivation](https://reliability.readthedocs.io/en/latest/How%20are%20the%20confidence%20intervals%20calculated.html).

## Comparing system designs

Use **System Reliability → Compare designs → Create a design alternative** to copy
an existing system. The copy has its own system, analysis, diagram and instance IDs;
it retains exact pinned part models and does not inherit a calculated result.
Edit its connections or installed parts in **System & diagrams**. Select two to four
project systems, choose a baseline, and set a common operating life, horizon, unit
and confidence. The calculation evaluates the current diagrams without refitting
parts or changing the individual systems' calculation settings.

The comparison overlays survival or failure-probability curves and their available
pointwise bands. It records mission reliability, failure probability, B10, median,
restricted mean through the shared horizon and installed part count. Differences
are candidate minus baseline in percentage points. It does not infer cost, weight,
common-cause effects or an overall winning design. Hours and other elapsed-time
units convert through each pinned model; cycles cannot be compared to elapsed time.
Pinned ALT conditions remain specific to each design.

For a mission reliability contrast D = R_candidate − R_baseline, the delta method uses
`Var(D) ≈ Σ_g (g_candidate,g − g_baseline,g)ᵀ Cov_g (g_candidate,g − g_baseline,g)`.
The normal interval is clipped to the probability-difference range [-1, 1]. Shared
fits use one covariance contribution across both designs. Different fits reusing
one dataset disable that pair's difference interval, while valid individual-system
intervals remain available. These are approximate pairwise intervals without a
multiple-comparison adjustment; individual band overlap is not a test of improvement.
The existing source eligibility, covariance checks and uncertainty limitations apply.
See [NIST's covariance propagation law](https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-appendix-law-propagation-uncertainty).

A comparison is a separate immutable result (`system_comparison`) associated with
the active system analysis through `comparison_run_id`; it never replaces that
analysis's ordinary `last_run_id`. It saves every input design tree, source payload,
common setting, computed curve and interval. The draft selection is saved separately.
Changing inputs displays a stale-result notice and keeps the previous comparison
available until **Compare designs** is pressed. Project archives retain comparisons,
and reopening, CSV/JSON downloads and PDF/HTML reports use saved numbers. Reports
trace every pinned model and flag changed or missing source designs. Historical
comparisons are reviewable without overwriting current diagram drafts.

## Reliability allocation

Open **System Reliability → Reliability allocation**. Set the system reliability
target, operating life and time unit, overall demonstration confidence, operating
conditions and a part pass criterion. Choose **Equal**, **ARINC** or **FOO**, optionally
enter fixed part targets, then press **Allocate part targets**. This creates a
requirements snapshot; it does not change installed fits or claim achieved reliability.
Parts without fitted models can be installed for early design allocation. Existing
model time units must remain compatible with the allocation unit; elapsed time and
cycles are not interchangeable.

One requirement groups all instances with the same Part ID, installed revision and
exact pinned ALT use-condition fields. Different conditions or revisions receive
separate requirements. Unowned legacy instances remain distinct. All physical
instances remain in the system probability calculation, including repeated Parts.
A subsystem block or a standby group is allocated as one element, and a deployment
item like a part; copies of one System revision share a requirement, which that
System can allocate further or assess its prediction against.
The model assumes independent physical failures and constant conditions, as
described above; it excludes repair, common causes and load sharing. An allocation is only as meaningful as that system definition.

The three choices follow the [ECSS digital handbook draft v0.4.5,
§1.5.4.2.2](https://handbook.reliability.space/en/latest/methodologies/handbook/reliability_prediction_during_project_life_cycle.html#allocation-of-reliability-requirements):

- **Equal:** every free installed instance receives score 1.
- **ARINC:** enter a positive historical failure probability (%) per instance, at the
  allocation operating life and comparable conditions. This version normalizes these
  inputs across free installed instances, using the handbook example's rare-failure
  series approximation. The denominator is not an exact historical union probability.
  Do not enter instantaneous FIT or treat zero observed failures as proof of zero risk.
- **FOO:** enter integer ratings from 1 to 10 for complexity, technology maturity,
  operating time and environment. The product is the allocation score. Higher means
  more complex, less mature, longer operation or harsher conditions, respectively.
  Blank ratings are not silently filled with assumed values.

An optional **Allocation basis / reference** records the history source or review
rationale. Inputs are entered explicitly; the application does not invent historical
data or infer engineering ratings from fitted curves. Fixed requirements do not need
scores. The rating guidance and method reference live in a closed expander and column
tooltips. Inputs, calculated products, per-instance normalized weights, scope and
handbook version are saved and reported. Linked part requirements retain the method
and scope as well as the source allocation ID.

For a free requirement g with score q_g and n_g installed instances, the displayed
weight is `w_g = q_g / sum(n_j q_j)` across free groups. Thus the weights of physical
instances sum to one; a repeated Part's combined share is `n_g w_g`. For a series
system without fixed targets, `R_g = R_system^w_g`. With fixed contribution P_fixed,
`R_g = (R_target/P_fixed)^w_g`. A larger score permits a lower reliability target.
The solver evaluates `R_g = exp(-q_g s)` through the complete success tree. Its
monotone bisection retains the feasible side of the numerical bracket. It rejects
infeasible fixed targets, targets requiring perfect parts, and cases where fixed
branches already satisfy the system goal without free parts. Set the remaining
targets explicitly in the latter case; all-fixed targets may exceed the goal.

The handbook methods are for **series systems**. For parallel or K-of-N diagrams,
the same scores are inputs to the existing exact tree solver. This application
extension is labeled **Architecture-adjusted extension** in the UI, saved result
and report. Its normalized weights are not interpreted as shares of system failure
probability. Fixing individual targets is separately identified as a constrained
extension. Neither FOO scores nor an allocation calculation establishes hardware
feasibility or minimizes cost. Operating-time ratings do not shorten the allocated
mission or generated tests. Independent engineering review is still needed.

Earlier custom **Weighted** snapshots retain their original inputs, numerical
results, labels and notes. Their drafts require explicit selection of a new method;
custom weights are never silently reinterpreted as ARINC history or FOO grades.
Switching methods preserves entered values for later reuse, but inactive fields do
not falsely mark the current saved allocation stale. Existing linked part work
remains pinned to its original saved requirements.

For m requirements and overall confidence C, each part receives one-sided confidence
`C_g = 1 - (1-C)/m`. This is the
[Bonferroni bound](https://www.itl.nist.gov/div898/handbook/prc/section4/prc473.htm):
the chance that any of m valid lower bounds misses its true reliability is at most
the sum of their individual error probabilities. Independence between the datasets
is not needed for this confidence bound. Physical failure independence is still
needed for the system roll-up. Fixed targets count among the requirements; declaring
a target fixed does not supply evidence. Repeated instances within one requirement
share one confidence budget. The guarantee depends on valid predeclared bounds;
post-hoc model/condition selection and approximate fitted-model bounds do not acquire
exact joint coverage merely by using this confidence adjustment.

**Create part test plan** (or **Create test plans for all parts**) produces part-owned
fixed-mission exact-binomial plans, initially with zero allowed failures. Target,
confidence, mission, unit, conditions and pass criterion carry over. Users may change
allowed failures or evaluate completed fixed-sample outcomes. The requirement check
uses an exact one-sided Clopper–Pearson bound and refuses a requirement comparison
when target, confidence, mission, conditions or criterion have changed. A planned
sample size remains **Plan only · no test outcomes**. Every planned unit must be
observed through the required mission, with failures counted and no optional stopping.
The existing 10-million-unit planning limit applies before creating drafts.

**Create part data analysis** starts with no observations. **Use an existing part
analysis** attaches the target to a Life Data analysis owned by the same Part and
revision, converts only its mission view into the data's time unit, and leaves the
data, fitting settings and saved fits intact. It will not overwrite an existing
different allocation requirement. The selected eligible MLE model is checked at the
allocated operating life using its saved covariance and a one-sided log-minus-log
delta bound, independent of the plot's two-sided confidence setting. This uses the
same supported Life Data models and covariance checks as system uncertainty.
Unsupported or missing covariance retains point estimates without a confidence
claim. The assessment is conditional on the selected model and on representative
revision, conditions and failure criteria; it is not automatic qualification.
ALT fits can inform the diagram and separate use-condition requirements; automatic
ALT evidence assessment is not included in this version.

The allocation result (`system_allocation`) is saved through `allocation_run_id`,
separately from ordinary system results and comparisons. Every linked analysis and
saved part run carries an immutable `allocation_requirement`, including the source
allocation ID. Later diagram or target changes do not rewrite existing part work.
The **Linked part work** table shows saved assessments, plans awaiting outcomes, and
changed-input notices; it does not make an automatic overall system-demonstrated claim.
JSON/CSV exports, portable projects and PDF/HTML reports retain targets and provenance.
Report traceability follows the allocation source; missing sources retain the embedded
requirement. Reopening and reporting do not rerun allocation or refit data.

## UI components

- A local Streamlit components-v2 canvas provides automatic nested RBD and fault-tree layout, clickable/focusable blocks, keyboard activation, zoom, pan, and SVG download. Selection updates the native inspector within one Streamlit fragment and retains the canvas viewport. Native controls perform validated structural edits. This avoids requiring users to position every connector or construct arbitrary graphs with ambiguous reliability semantics. The canvas uses theme variables and serves no external assets.
- `streamlit-aggrid==1.2.0.post2` supplies the searchable Part and System tables and an optional editor choice in Dataset settings, using Community features only. Each table selects one record by stable item ID, with details shown below; filters hide details when the selected Part is excluded. Dataset cell commits use the existing project save path. A hidden row identity restores original order, and `AS_INPUT` returns all rows even under filters. Incomplete values remain editable drafts. Ordinary edits preserve filters and widths; structural changes or external dataset updates remount the grid.
- [PyGWalker](https://github.com/Kanaries/pygwalker) is a strong candidate for a separate exploratory visualization surface, but is not installed in this pass. Integration should use explicit offline/local computation, pin chart specifications to dataset versions, and label exploration separately from censor-aware reliability inference. Raw generic histograms are not survival estimates.
- [itables](https://itables.org/apps/streamlit.html) is a candidate for searchable read-only result tables and HTML reporting. It is not installed: the current gap was editing, and adding overlapping grid libraries would increase maintenance without improving the initial workflow.
- [streamlit-flow](https://github.com/dkapur17/streamlit-flow) was considered for freeform graph editing. The initial system contract is a structured success tree, so automatic layout with constrained native edits is a smaller, clearer interface. A future canvas can add direct structural gestures without changing the saved system model.

## References

- [Streamlit components v2](https://docs.streamlit.io/develop/concepts/custom-components/components-v2)
- [Streamlit AgGrid](https://github.com/PablocFonseca/streamlit-aggrid)
- NIST: [series](https://www.itl.nist.gov/div898/handbook/apr/section1/apr182.htm), [parallel](https://www.itl.nist.gov/div898/handbook/apr/section1/apr183.htm), [r-of-n](https://www.itl.nist.gov/div898/handbook/apr/section1/apr184.htm)

## Verification

Tests independently enumerate unequal-part K-of-N outcomes and compare the analytic density with a numerical derivative. Nested logic is checked against failure truth tables. App tests cover Part creation, analysis ownership, model pinning, system construction, unit conversion, result invalidation, reopening without refitting, reports, archives, and source traceability. Browser checks cover canvas selection and fault-tree conversion, and AgGrid cell commits under filtering while all stored observations are retained. Exported PDF pages are rendered and visually inspected.

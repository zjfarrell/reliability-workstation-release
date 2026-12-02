# Reliability Workstation

The workstation is a React/TypeScript web app over the Python reliability engines, with FMEA built in. It replaces the original Streamlit app (`app.py`), which remains until the team deployment is accepted. See the [web run guide](docs/WEB_INTEGRATION.md) and [Streamlit parity audit](docs/WEB_PARITY_AUDIT.md).

For team hosting behind company sign-in, see the [server guide](docs/SERVER.md). Local mode is the default.

A local browser interface to [Matthew Reid's reliability library](https://github.com/MatthewReid854/reliability), for Life Data analysis, accelerated life testing, and reliability demonstration test planning.

See the [capability audit](docs/CAPABILITY_AUDIT.md) for complete library coverage, current implementation status, and remaining workspaces.

## Parts and systems

Projects organize **Parts** and **Systems**. Both sidebar entries open searchable tables with sortable columns and column filters. Select a row to open its details, analyses, test plans, mission profiles, and models or diagrams. Every new analysis, test plan, and mission profile has one owning Part or System; model handoffs retain ownership. Create an identified part, attach existing analyses or start a new one, and select a saved Life Data or ALT model. A system uses distinct installed instances of these Parts. Each instance pins the selected fit and Part revision so later edits do not silently change a completed system calculation.

Select a System to see its diagram and block editor immediately. Click a block to update the editor in place; selection preserves the page, zoom, and pan. **Existing part → Add instance** installs a Part from this project's table, pinning its selected model. Create Parts in **Parts** first; choose their saved models before calculating predicted system reliability. **Add connection group** organizes instances in series, parallel, or K-of-N. A System's design has two tabs of its own: **Block diagram** (the editor, with its modes) and **System reliability** (the calculated diagram, inputs and results). They share one draft, so changes carry between them until saved; they open on the latest saved design. A new System Reliability analysis or Reliability Allocation starts from a copy of the latest saved design's diagram. Layout is automatic; zoom, pan, and SVG export are available. **Fault tree** shows the corresponding failure logic from the same system definition. The calculation sheet includes survival, CDF, density, hazard, cumulative hazard, FIT for time units, life percentiles, restricted mean life, and substituted equations. Results rank each part by **importance** (Birnbaum, criticality and improvement potential, also charted over time) and list the **minimal cut sets** with their probabilities and the number of single-point failures. PDF/HTML reports include diagrams and source versions. A **Standby group** holds one active unit and up to three spares switched in, in order, by a switch with a fixed probability of success; it is the only way to model spares; a part can be a **Deployment item** that must deploy once. Both take a probability of success on demand, stated with its basis or from a pass/fail test (its exact lower confidence bound). Otherwise systems use independent, nonrepairable, active redundancy; common cause, load sharing and Bayesian system-data updating are not implemented.

**System confidence (%)** controls approximate parameter-confidence intervals for system survival and B10/B50/B90 life. **Show confidence band** toggles pointwise bands on survival, failure probability and cumulative hazard. **Uncertainty details** explains availability and shows each source fit's share of estimation variance at the selected operating life. Repeated instances using the same fit share its parameter uncertainty. Different source datasets are assumed independent. Supported sources are unshifted MLE Weibull, Lognormal, Exponential, Gamma and Loglogistic fits, plus eligible single/dual-stress ALT fits with valid saved covariance. If any source is unsupported or covariance is missing, the system retains point estimates and explains why intervals are unavailable. Density, hazard, FIT and restricted mean remain point estimates. Saved results, JSON/CSV downloads and PDF/HTML reports preserve the calculated bounds; older results require an explicit recalculation to add them. See the [propagation contract](docs/PARTS_AND_SYSTEMS.md#parameter-uncertainty).

**Subsystems**: a System's diagram can contain other Systems. Drag one from **Subsystems** in the palette; the block pins that System's newest saved design, or a system-level Life Data/ALT fit when it has no design yet (choose under **Pinned source**). A **Not latest** badge marks pins older than the newest saved source; **Update to latest** changes them explicitly. Double-click a subsystem, or choose **Open subsystem**, to open its design with a path back to the parent. The product tree shows the top-level System (chosen in **Project settings → Top-level system**) with its subsystems and parts nested, then Missions, every System, and every Part. A System can never contain itself. See the [system-of-systems design](docs/SYSTEM_OF_SYSTEMS.md).

**Missions and modes**: **Missions** are project items in the sidebar, beside Systems. A mission is a timeline of phases (for example ground storage, launch, orbit operations), each with a duration, a profile from the **Profile library** that repeats to fill it, and the name of the mode a design runs in, by default the phase's own name. Any System can be evaluated for any mission: choose it under **Mission** on the System's **System reliability** tab, or keep **Constant operation**. A Part's **Profiles** tab runs any library profile harder or easier for that part, scaling and offsetting its duty and stress columns, or replaces it with another profile; placed blocks copy these, and **Use the Part's profiles** updates a block. A result embeds the mission and its profiles, and offers **Update to latest** when either has changed; a mission's **Overview** compares the newest result for each System with the mission's optional **required reliability**, and its **Results** tab lists every result for it. A System's overview lists each mission with its newest result. **Test Planning** can cite a mission as its operating life and target, and the **Mission Profiles** analysis can load a mission phase's profile for a part. A design's **modes** say how it operates and are edited on the **Block diagram**: choose a mode in the bar above the diagram, which then shows each block's state and requirement in it, and select a block to change them. Each **mode** sets every part or subsystem **On**, **Warm**, **Cold** or **Off**, and the requirement of each group and of each element directly in the system (as designed, at least K working, or not required; elements inside a group follow its rule). **Nominal** always exists and is used without a mission; other modes follow Nominal's requirements unless they set their own. Every mode name a mission phase uses is listed; a design runs as Nominal in a mode it has not changed, and editing one stores it. A subsystem runs in its own mode of the parent mode's name (its Nominal if it has none) unless the parent's mode chooses another of its modes or sets it On, Warm, Cold or Off as a whole. Mode names are distinct, ignoring case. When requirements change between phases, the mission succeeds only if each phase's requirement is met at its end, evaluated exactly with a phased binary decision diagram. Warm and Cold are dormant states: a dormant element still counts toward requirements, so a parallel or K-of-N group may not mix On and dormant members (nothing would switch the dormant one in); use a standby group, where the first member's state is the active unit's and each spare's is how it waits (hot, warm, cold or off). Earlier designs with spares in parallel groups open with those groups converted to standby groups with a perfect switch. A deployment item is **Un-deployed** until a mode sets it **Deployed**: it ages by its Off model in storage, deploys at the end of its last Un-deployed phase and is not required afterwards. An element that is Off does not count until it is On, Warm or Cold again, though it still ages, and a mode warns when Off states leave the system unable to succeed. Warm, cold and off degradation comes from the Part's **State models** (Overview tab): an estimate, a multiplier on the operating rate with its basis, or a fit from an analysis marked as warm standby, cold standby or off data (**Edit details → Data condition**). Blocks pin these when placed; **Use the Part's state models** updates a block. Age carries across state changes by equal survival, and results list each phase's mode, reliability at the end of each phase and every element's state and survival by phase. Phased missions, standby groups and deployment items have confidence intervals; switch and deployment probabilities and state estimates are treated as fixed inputs.

System Reliability now includes **Compare designs**: copy an existing design, edit its diagram, then compare two to four systems at a common operating life. Saved comparisons include overlaid survival/failure curves, mission reliability, B10 and median life, part counts, shared-fit difference intervals, CSV/JSON exports and PDF/HTML reports.

**Reliability allocation** starts from a system reliability target at a specified operating life. Choose **Equal allocation**, **Proportional allocation (ARINC)** using historical mission failure probabilities, or **Feasibility-of-objectives (FOO)** using four 1–10 engineering ratings. Individual targets can be fixed. Series systems follow the handbook formulas; parallel and K-of-N diagrams use a clearly labeled architecture-adjusted extension. Parts can be installed before they have fitted models. Repeated instances of the same Part revision and pinned conditions share one requirement. A subsystem block or standby group is one element and a deployment item is allocated like a part; a subsystem's System takes its target under **Allocated System target**, in its own allocation or its prediction, and the parent allocation lists **Subsystem targets**. Create linked part test plans or empty Life Data analyses, or explicitly attach a target to an existing part analysis. The workflow preserves the target, operating life, revision, conditions and confidence in saved results and reports. Overall demonstration confidence is distributed conservatively across part requirements; generating a plan does not demonstrate reliability. See the [allocation contract](docs/PARTS_AND_SYSTEMS.md#reliability-allocation).

**Dataset settings → Table editor → AgGrid** adds searchable, filterable cell editing with row selection, insertion, removal, and autosave. Sorting and filtering affect the view only; the adapter preserves all observations and their original order. The standard editor remains available. This integration uses AgGrid Community features and locally served assets.

See [Parts and systems design](docs/PARTS_AND_SYSTEMS.md) for the calculation contract and component choices.

## Start

The web workstation needs Node 22.13 or newer and [uv](https://docs.astral.sh/uv/getting-started/installation/):

```sh
uv sync --locked
npm ci
npm run dev
```

Open http://127.0.0.1:4173.

### Streamlit app (being retired)

On this Mac, double-click **Start Reliability.command**. Leave its terminal window open while using the app. Press Control-C in that window to stop the server.

For manual setup, install [uv](https://docs.astral.sh/uv/getting-started/installation/), then:

```sh
uv sync --locked --no-default-groups
uv run --locked --no-default-groups python -m streamlit run app.py --server.address=127.0.0.1
```

Open http://127.0.0.1:8501 if the browser does not open automatically. The server listens only on this computer. First-time installation requires internet access; ordinary analysis does not. Streamlit usage telemetry is disabled.

The development interpreter is pinned in `.python-version`; Python 3.12 and 3.13 are supported. `uv.lock` is the dependency source of truth. `requirements.txt` is a generated, hashed runtime export for environments that require pip. See [Quality and validation](docs/QUALITY.md) for developer setup and the additional requirements before deploying on a shared company server.

## Use

The sidebar contains the Project selector, Project overview, Parts, and Systems. Inside an analysis, the owner is visible with a back button; Workspace and Analysis selectors show only existing work for that owner. **New analysis** creates work explicitly. Project Overview provides summaries, settings, and reports. Existing unassigned work is preserved in **Needs assignment** until the user gives it a Part or System.
Analysis inputs are in visible main-page sections, with related fields side by side.
Data import, model-source selection, operating life, and acceptance criteria stay visible;
expanders are reserved for advanced fitting options, assumptions, and history. Results
use tabs for charts, estimates, and diagnostics where applicable.

**Your data → Project dataset** reuses compatible datasets in Life Data, ALT, and
Repairable Systems. Selecting a dataset previews the choice; **Use selected dataset**
applies it after saving current edits. Previous datasets and completed runs remain saved.
Shared datasets identify the other analyses affected by edits. Dataset selection does
not convert units; match the analysis units to the stored values.

**Dataset settings → Unit change** distinguishes **Correct labels (keep numbers)** from
**Convert values**. Conversion requires a preview and explicit apply step. It updates
time observations, mission/MTBF targets, fixed Normal sigma, stress observations and
use stresses across every linked analysis, including inactive modes. Months use
365.25/12 days and years use 365.25 days. Cycles, fractions, unrelated stress types and
custom labels cannot be converted automatically. Saved results and pinned downstream
models retain their original inputs; run the analysis again after conversion.
Restoring a saved run creates a separate dataset with the saved units and evidence.

Life Data and ALT dataset settings include **Engineering evidence**: origin,
source/reference revision, represented population, functional failure criterion,
censoring/stopping description, and applicable conditions/limits. Evidence is separate
from calculation settings. Editing it never refits a model. **Attach evidence** creates
a new saved version of an unchanged result; earlier records remain immutable. The
attachment date and earlier result ID identify a later annotation, not evidence
documented at the original fit. Changed calculation inputs must be run first.
New built-in examples and Explorer samples are marked **Synthetic**; unspecified
records in older projects remain **Unspecified**. Replacing observations by import
clears the previous evidence description for review.

Saved results record the application version, Git revision (when available), working
tree state, source and lock-file hashes, Python and numerical-library versions at
first serialization. This is a software record, separate from engineering evidence.
Reopening preserves the original record; older results without one stay
**Unspecified**. Source hashes identify the files present when saved, not an attestation
that a particular engineering method has been approved. Model references and mission
sources pin these records, and PDF/HTML reports and Life Data/ALT bundles include them.
Editing current dataset evidence never rewrites an already pinned downstream source.

Saved-model selectors show the model, original unit, date/time, and run ID. Model
handoff buttons are visible beneath the selected fit. Plans retain pinned fits and
explicit source-update review. Editable model copies in Explorer and Stress–Strength
show their source, whether parameters were modified, and an **Open source analysis**
action; navigation does not overwrite those edits or refit the source.

1. Explore **Example · Cooling unit**: three Parts with distinct synthetic failure data, a controller and power supply in series with two parallel fans, a demonstration test plan, and a shared operating profile. Choose **Systems → Cooling unit → Open system analysis** to inspect the equations, or **Parts** to inspect the component data and fits.
2. Open **Your data** to edit the table, import a CSV with column mapping, or paste failure and censored times. **Count** defaults to 1; enter a larger whole number for repeated observations at exactly the same time and outcome. **Load grouped example** provides a counted dataset.
3. Select your time unit, candidate models, and confidence level, then **Run analysis**. **Custom** accepts confidence levels from 0.01% to 99.99%. **Failure percentiles (%)** accepts up to 20 failure percentiles, such as `1, 5, 10, 50, 90` (also `B1` or `5%`); 1 means 1% failed, not a fraction of 1. Duplicate percentiles are combined and results sorted. **Advanced fitting options** adds MLE, least squares, rank regression on X/Y, optimizer selection (including **Try all**), and optional fixed Weibull 2P shape or Normal/Lognormal 2P sigma. Blank fixed parameters are estimated.
4. Choose the model to explore and a target time. Inspect survival probability, B10, median life, model comparison, and confidence intervals.
   **Plot view** switches between survival, failure probability, Weibull probability, density, hazard, cumulative hazard, Q–Q, and P–P. Q–Q/P–P use **Reference** to compare against observed data or another fitted model. The selected view autosaves and appears in reports and the interactive export. **Confidence bounds on** switches fitted bands between reliability at a fixed time and time at a fixed failure probability, where supported. This changes the chart without refitting. Kaplan–Meier intervals remain on reliability; life-table intervals remain on time.
5. Download the analysis bundle to save the input data, results, settings, and an offline interactive chart.

CSV format:

```csv
Time,Status
230,Failed
410,Failed
560,Failed
900,Censored
```

Status also accepts F/C, failure/suspended, or 1/0, where **1 means failure**. A CSV without status can be explicitly imported as all failures. Unknown status values and invalid times are rejected; observations are never silently removed.

Counted CSV format:

```csv
Time,Status,Count
230,Failed,2
560,Failed,4
900,Censored,3
```

Map an optional **Count column** when importing, or choose **One per row** for individual records. Blank, zero, fractional, and negative counts are rejected. The 10,000-observation limit applies to the **sum of Count**. Counts mean repeated observations at an exact time, not failures anywhere within a time interval. CSV downloads, project history, and report source-data appendices retain the original rows and counts.

Observed-data Q–Q/P–P plots use censor-adjusted failure ranks (including counts), while model comparisons use probabilities 0.001–0.999. The diagonal marks agreement; diagnostics are not formal goodness-of-fit tests and have no CI or Kaplan–Meier overlays.

The actual fitting method and optimizer are saved with every result. Gamma, Beta, and shifted models use nonlinear least squares when a least-squares/rank-regression method is requested. Least-squares fit scores evaluate those estimates, not MLE estimates; intervals use the library’s likelihood-curvature approximation. Fixed-parameter intervals are conditional on the supplied value. Normal sigma is in time units; Lognormal sigma is on the natural-log scale. **Try all** with counted Weibull data expands the counts because the native grouped fitter does not support that optimizer mode.

Changing units only changes labels. Editing data or analysis settings hides stale results until the analysis is rerun. Target-time and chart controls do not refit models.

## Accelerated life testing (ALT)

Select a Part or System, choose **New analysis**, and select **ALT**. Use **Load temperature example** for synthetic observations or enter your own data. Workspace navigation only switches between existing analyses for the selected owner. A project report can combine saved Life data and ALT runs across owners.

1. Edit the ALT table or import a CSV with **Time**, **Status**, **Stress**, and optional **Count**. CSV column mapping and pasted tables are supported. Each row is a unit (or repeated identical units) tested at one constant stress throughout its observation.
2. Choose **Stress type → Unit**, then import or enter values in that unit. Select candidate ALT models and confidence level, then **Run ALT analysis**. All 12 single-stress combinations are available: Weibull, Lognormal, Normal, and Exponential lifetimes crossed with Exponential, Eyring, and Power stress–life relationships. **Try all** optimizers is the ALT default; failed fits are excluded explicitly.
3. Enter a **Use stress** and **Target time**. View survival, B10, median and mean life, custom life-percentile intervals, and acceleration factors. Changing the use condition, target, percentiles, or chart updates predictions without refitting.
4. Choose **Life vs stress**, **Survival by stress**, or **Weibull probability by stress**. Life vs stress shows fitted median life and individual failure/censored observations. The other views show stress-specific curves, censor-adjusted failure ranks, censored-time ticks, and the use-condition curve. Kaplan–Meier curves and intervals are optional by stress group. The probability view uses a shared Weibull scale for every candidate family.
5. Save reports or download the ALT bundle containing the original data, fitted parameters and full covariance, life estimates, stress summary, model comparison, and offline interactive plot. Project autosave, recovery history, portable ZIPs, and reopening without fitting work across both workspaces.

**Stress types and units:** Temperature (°C, °F, K); Humidity (%RH, RH fraction); Voltage (mV, V, kV); Current (mA, A); Current density (A/cm², A/mm², A/m²); Power (mW, W, kW); Pressure (Pa, kPa, MPa, bar, psi); Force / load (N, kN, lbf); Mechanical stress (MPa, GPa, ksi); Custom (named unit). The stress type labels the analysis and filters units; it does not select a stress–life relationship. Unit labels follow the data, use-condition controls, plots, exports, and reports. Conversion factors follow [NIST SP 811](https://www.nist.gov/pml/special-publication-811/nist-guide-si-appendix-b-conversion-factors/nist-guide-si-appendix-b8).

**ALT interpretation and scope:**

- Celsius and Fahrenheit inputs and the use condition are converted to Kelvin internally, including for Power relationships. Original input units are retained in data, plots, and reports; temperature-model coefficients are expressed using Kelvin. Changing units within a stress type converts both its data column and use condition; rerun the analysis afterward. Non-temperature coefficients use the selected unit. Changing stress type clears that stress column and resets its use condition for new input; previous inputs remain in autosave history. Shared datasets are copied before these changes so other analyses keep their units. **Custom** supports a user-entered unit label without automatic conversion.
- The Exponential relationship is `life = b exp(a / stress)`; Eyring is `life = exp(a / stress − c) / stress`; Power is `life = a stress^n`. Characteristic life is Weibull scale, Lognormal median, Normal mean, or Exponential mean. The model uses a common Weibull shape or Normal/Lognormal sigma across stress levels. Per-stress fit diagnostics help assess that assumption.
- Fitting normalizes time and stress for numerical stability, then maps parameters, covariance, diagnostic estimates, and likelihood scores back to the entered time unit and calculation stress unit. Model ranking uses the full failed/right-censored likelihood and BIC; AICc is unavailable when there are too few units.
- Approximate pointwise confidence intervals propagate the **full ALT parameter covariance**, obtained from the observed likelihood Hessian. Life intervals use the delta method on log life (additive for Normal quantiles); use-condition survival bands use the corresponding propagated distribution covariance. Singular or non-positive-definite information matrices produce unavailable intervals, not zero-width placeholders. These are app calculations using the upstream fitted likelihood; upstream ALT use-condition distribution objects alone do not supply prediction uncertainty.
- Life-vs-stress confidence bands describe the **median**. Other fitted bands describe **survival at the use condition**. Kaplan–Meier intervals are independent group-specific estimates. Mean life is a point estimate. No interval includes model-choice uncertainty or establishes that the same failure mechanism continues at normal use.
- Predictions outside the tested stress range are marked as extrapolation. Acceleration factors are characteristic-life ratios; with Normal's common absolute sigma they are not a common multiplier for every quantile. Normal lifetimes are untruncated, with negative-life probability disclosed when material.
- This version requires positive observation times, at least two stress levels with failures, at least three distinct failure time/stress pairs, and within-stress variation in failure times at at least one level. Censored-only stress levels are explicitly rejected because the upstream fitter's group diagnostics do not handle them consistently. All rows and exact counts are retained; the limit is 10,000 total units.
- Step-stress/time-varying exposure, interval/left censoring, and labeled competing failure mechanisms remain outside the ALT workspace.

### Dual-stress ALT

In **Workspace → Accelerated life testing**, choose **Number of stresses → Two stresses**. Both stress counts share the Analysis list. Switching stress count retains each mode’s data, settings, and saved results; the first switch copies the existing observations into a separate draft so other analyses are unaffected. Enter the second stress in **Your data**, or load the temperature/humidity example there. Existing dual-stress projects open in this same ALT workspace. Import or paste **Time, Status, Stress, Stress2, Count** (Count is optional). Set each stress’s type and unit independently. Humidity supports **%RH** and **RH fraction**, with automatic conversion between them; valid values are greater than zero and at most 100 %RH or 1 as a fraction. Legacy **Other (positive)** analyses reopen as Custom without changing their numbers or saved fits.

All 12 combinations of Weibull, Lognormal, Normal, and Exponential lifetimes with these relationships are available:

- **Dual Exponential:** `life = c exp(a / S1 + b / S2)`.
- **Power Exponential:** `life = c exp(a / S1) S2^n`. Stress **1** is the exponential/thermal term; stress **2** is the power term. The order matters.
- **Dual Power:** `life = c S1^m S2^n`.

Enter both use stresses for life estimates, survival, confidence bounds, and acceleration factors. The **Life heatmap** shows median life on a logarithmic color scale, tested stress-pair markers, and the use condition. Hover for median confidence limits when fitted CI is enabled. Survival and Weibull-probability views show each stress pair's curves and actual failure ranks, with optional Kaplan–Meier estimates and confidence intervals. PDF reports contain the heatmap and use-condition interval table; interactive exports also contain hover values.

Both stresses must vary, with at least three distinct stress pairs containing failures, at least four distinct failure time/stress combinations, and within-pair variation in failure time. Censored-only pairs are rejected without dropping observations. A model is excluded when its transformed stress terms are linearly dependent and the separate effects cannot be estimated. Predictions outside the convex hull of tested pairs are marked as extrapolation, even when each stress separately lies inside its observed range. The same shared-shape, constant-stress, uncertainty, and 10,000-unit limits apply as for single-stress ALT. Saved single- and dual-stress analyses remain separate and can be combined in project reports.

Implementation references: [single-stress fitting](https://reliability.readthedocs.io/en/latest/Fitting%20a%20single%20stress%20model%20to%20ALT%20data.html) and [ALT model equations](https://reliability.readthedocs.io/en/latest/Equations%20of%20ALT%20models.html).

## Test planning

Choose **Workspace → Test planning**. Plans calculate and save as inputs change.

- **Plan a test:** enter target reliability, one-sided confidence, and allowed failures. The result is the minimum integer sample size. For example, 95% reliability at 90% confidence requires 45 units with zero failures, or 77 units with at most one failure.
- **Evaluate a test:** enter the completed fixed sample’s total units and observed failures. Read the exact one-sided reliability lower bound and whether the target is demonstrated. Units that have not completed the mission are not counted as passes.
- **Plan test duration:** choose a saved two-parameter Weibull fit, a saved Weibull ALT fit (one or two stresses), or an assumed shape. Set the use mission and solve for duration given a unit count, or units given a duration. ALT plans include use/test stress controls and extrapolation notices. Compare alternatives on the units-versus-duration chart. This mode permits zero failures only.
- **Mission & acceptance criteria:** specify the use mission, conditions, and pass criterion. Binomial plans require every unit to complete that mission; duration plans calculate an equivalent test exposure using the fixed Weibull shape and, for ALT, acceleration factor.
- The curve shows the probability of passing at each actual reliability, separate from confidence. Open the **Alternatives** tab to compare allowed-failure policies. For evaluated results the curve uses the observed failure count as a threshold, not an inferred predeclared plan.
- Plans and completed results support named analyses, autosave history, reopening without recalculation, portable project ZIPs, downloadable JSON/CSV/interactive-chart bundles, and mixed Life Data/ALT/planning PDF or HTML reports.

The calculation assumes independent, representative units with the same mission success probability, a sample size and acceptance rule fixed in advance, and one assessment at completion. Sequential looks or adding units until passing are outside this design. Allowed failures for planning are limited to 1,000 and sample sizes to 10,000,000; no unit-level array is allocated.

The zero-failure result uses the library’s [sample-size planner](https://reliability.readthedocs.io/en/stable/Sample%20size%20required%20for%20no%20failures.html) for one full mission. Nonzero allowed failures use an exact binomial-tail integer search. Evaluation uses the [one-sided exact binomial lower bound](https://itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbino.htm), consistently for zero or nonzero failures. The library’s `one_sample_proportion` switches to two-sided bounds for intermediate counts, so the app computes the one-sided beta quantile directly.

Duration planning solves `n × (AF × t / mission)^beta >= ln(1-confidence) / ln(target reliability)`, consistent with the library's Weibull lifetime-exposure adjustment. `AF` is the saved ALT characteristic life at use conditions divided by that at test conditions; without ALT it is 1. Shape and acceleration are held fixed, so the confidence claim is conditional and excludes fitted-parameter uncertainty. The historical Weibull scale is not used as demonstration evidence. All new units must complete the same planned exposure with zero failures, with the plan fixed before testing and no optional stopping.

Each duration plan embeds its source fit version, parameters, stress units, and provenance. Updating the original analysis does not silently change an existing plan; explicitly select the newer saved fit. Time units stay locked to a selected fit; changing to a source with different units clears mission and test-duration inputs. Shifted, mixture, competing-risk, and adjusted Weibull fits are excluded.

### MTBF / MTTF

Choose **Test planning → MTBF / MTTF**. Select MTTF for time to first failure (exponential lifetimes) or MTBF for operating time between failures (a homogeneous Poisson failure process). Both assume a constant rate. Solve for total operating exposure, a mean-life lower confidence bound, the maximum compatible failure count, or confidence. One-sided lower bounds and two-sided intervals are available.

Exposure is the sum of operating time across comparable units, not elapsed calendar duration. For MTTF, count each unit only until its first failure or censoring. For MTBF, exclude repair downtime. A fixed-exposure test uses a predetermined operating-time limit; a fixed-failure-count test stops at a positive predetermined failure count. In the latter design, the target requires exposure at the final failure to be **at least** the calculated threshold; it is not a promise of how long that test will take.

The calculation uses the [library planner's chi-square model](https://reliability.readthedocs.io/en/latest/Reliability%20test%20planner.html): the lower bound is `2T / chi2.isf(tail, 2r+p)`, with `p=2` for fixed exposure and `p=0` for fixed failure count. The upper two-sided bound uses `2T / chi2.ppf(tail, 2r)`. Zero failures have no finite point estimate or upper bound. Point estimates use `T/r`, following [NIST's constant-rate model](https://www.itl.nist.gov/div898/handbook/apr/section4/apr451.htm). Failure-count inversion uses a bounded integer search rather than the library's linear search, and rejects impossible plans and zero-failure stopping rules. Calculated confidence below 50% is shown with a notice; impossible two-sided confidence is rejected.

The mean-life planner supports autosave, immutable snapshots, project export/import, and mixed PDF/HTML reports. Producer/consumer-risk duration planning is deferred.

### Sequential testing

Choose **Test planning → Sequential testing** for an item-by-item Bernoulli sequential probability ratio test. Set good and bad mission reliability, false-rejection and false-acceptance risk targets, and the common mission/pass criterion. The app uses the [Wald sampling boundaries documented by NIST](https://www.itl.nist.gov/div898/handbook/pmc/section2/pmc26.htm) and the library's [sequential sampling model](https://reliability.readthedocs.io/en/latest/Sequential%20sampling%20chart.html).

Use **Record pass / Record failure** or paste completed outcomes in their predefined order. `P`, `pass`, and `0` mean pass; `F`, `fail`, and `1` mean failure. Commas, spaces, semicolons, and new lines are accepted. Incomplete or censored units are not passes. Plan settings lock while outcomes are present; create a separate analysis for another plan. Outcomes can be corrected, with prior versions retained in autosave history.

The chart and integer threshold table identify **Accept**, **Reject**, or **Continue**. The first crossing ends the test; later pasted outcomes remain in the audit record but cannot reverse the decision. The chart range expands to include outcomes and is never a forced stopping rule. The app supports up to 10,000 ordered outcomes; an unresolved test at that limit remains inconclusive.

Risks are nominal Wald targets, not exact confidence intervals; discrete overshoot can change actual error rates. The gap between good and bad reliability is an indifference region. This is a pass/fail design, not sequential MTBF exposure testing, a group-sequential design, or a truncated plan. Reports retain the decision, plan, graph, and selected threshold/history rows; the downloadable ZIP includes every threshold and outcome, including excluded post-stop entries.

## Repairable systems

Choose **Repairable systems** for recurring failures on systems that return to service after repair. Import CSV with column mapping, paste a table, or edit rows directly. Use `System`, `Time`, and `Status` columns: Status is `Failure` or `End`. Each system requires exactly one End row, including systems with no failures. Times are cumulative operating ages from zero, not intervals between events; failures at the observation end are included. Repeated failure times are retained as separate events. Maximum 10,000 rows.

The cumulative view shows actual failure ages at their **mean cumulative function (MCF)** estimates, with separate observed-MCF, MCF-confidence, and fitted-confidence controls. MCF is average accumulated failures per system, adjusted for the systems still observed at each age. Its bounds use [`MCF_nonparametric`](https://reliability.readthedocs.io/en/latest/Mean%20cumulative%20function.html); the app converts the library's one-sided confidence argument to the selected two-sided level. Empirical bounds are unavailable for a single system or a fleet with no failures.

**Crow–AMSAA** fits a common power-law nonhomogeneous Poisson process by ordinary maximum likelihood, accounting for each observation end and every failure, including exposure from failure-free systems. This is a full-history likelihood fit, not the library's least-squares fit to MCF points. The model is `M(t) = M(T) × (t/T)^β`, with `T` the latest observation end. See [NIST's power-law process reference](https://www.itl.nist.gov/div898/handbook/apr/section4/apr452.htm). This version uses ordinary MLE, without the small-sample bias correction described in that reference.

β below 1 means declining failure intensity; above 1 means increasing intensity. **Improving/Worsening** is shown only when the whole selected β confidence interval lies below/above 1; otherwise the result is **No clear trend**. The failure-intensity chart and instantaneous MTBF card describe the rate at a given operating age, not a lifetime distribution or constant mean between failures. Intensity is plotted from the first observed failure because its value at zero can be singular.

Fitted intervals use the full observed-information covariance and a log-scale delta approximation. These are two-sided, pointwise mean-process confidence bounds, not prediction limits for individual systems. Systems must be independent and comparable, increments must follow the common NHPP, and observation ends must be non-informative. The histories assume no delayed entry or repair age resets; maintenance policies are handled separately below. Unidentifiable growth fits retain empirical results with an explanation.

Histories, view controls, and completed results participate in project autosave, reopening without refitting, portable project ZIPs, and combined PDF/HTML reports. The analysis ZIP includes all source histories, MCF estimates, growth parameters, system summaries, and an offline interactive chart.

## Distribution Explorer & Simulation

Choose **Distribution explorer** to enter parameters for all eight standard families and their supported shifted variants (13 models). Compare two scenarios across survival, failure probability, density, failure rate, and cumulative hazard. Inputs update the curves and estimates automatically. Each scenario retains separate parameters for each model. Changing model selection does not reset the percentile list.

Use **Start from a saved fit** to copy the latest compatible standard Life Data fit into either scenario. The source run, original parameters, units, and date remain pinned in the saved scenario; edits are identified as modifications from that source. Compound/DSZI and ALT source models are not supported in this first version. Scenario parameters are fixed point estimates: fitted covariance is not carried into these curves or simulations, and no confidence bands are claimed.

Estimates include mean, standard deviation, median, survival at the target, custom failure percentiles, and mean remaining life conditional on surviving the entered age. Infinite moments are identified explicitly (for example, Loglogistic mean when shape ≤ 1); numerically unresolved conditional estimates are marked unavailable. Beta uses dimensionless fractions between 0 and 1. Normal and minimum Gumbel retain their full real-valued support, including negative values. Units label parameters and outputs; changing a unit does not convert values.

The **Simulate** tab generates 1–10,000 independent observations from Scenario A using a local seeded random generator. A fixed seed reproduces the sample for the same parameters and library versions. Optional fixed-time right censoring replaces lifetimes beyond the observation end with that end and a Censored status. Negative samples are preserved for CSV export; they cannot be sent to Life Data. Parameter uncertainty and model-choice uncertainty are not simulated.

**Send sample to Life Data** creates a new dataset and analysis, retaining the synthetic-source run and seed. Existing observations are unchanged. Run the Life Data fit when ready; its usual validation requirements apply, including at least three failures. Samples with fewer failures can still be stored as drafts. Simulated observations are never evidence of demonstrated reliability.

Scenarios, parameters, source provenance, view settings, and generated samples are autosaved and reopen without regenerating the sample. Scenario ZIPs include settings, estimates, percentiles, simulated CSV, and an offline chart. PDF/HTML reports include both scenarios and simulation settings; the optional data appendix contains the synthetic sample.

## Stress–Strength

Choose **Stress–Strength** to estimate `P(stress > strength)` for independent load and capacity. Enter either distribution directly using the Explorer's shared parameter controls, or load point estimates from standard Life Data fits and saved Explorer scenarios. All 13 standard models are supported; compound and DSZI inputs are not yet exposed.

Both distributions must describe the same physical quantity in the same **Shared unit** (for example MPa, N, V, or fraction). Saved models can be loaded only when their unit matches. Changing the unit does not convert parameters. A source can be explicitly detached to permit manual conversion/reinterpretation; prior snapshots retain its provenance. Beta requires the dimensionless `fraction` unit. The user must establish that a saved dataset represents the intended load or capacity.

The result shows **failure probability**, **reliability**, and **failures per million**. Enable **Compare another design** to edit an independent second pair; both results appear in the comparison table, with a selector for the displayed design. The **Distribution overlap** chart shades the common density area for visual comparison. That shaded area is not failure probability. The alternative **Failure contribution** chart plots strength density multiplied by stress survival, whose full integral is failure probability. Plots cover central quantiles; probability calculations use full distributions.

Normal/Normal uses the exact independent-normal formula with separately evaluated tails. Other pairs use adaptive integration of bounded conditional probabilities over the 0–1 probability domain, checked against the alternative conditioning direction and the complement. Closely spaced integration breakpoints are coalesced to avoid numerical roundoff failures. Exact zeros/ones are available for disjoint supports; unresolved rare probabilities are labeled below numerical resolution. Numerical resolution is not a confidence interval. Integration failures do not silently display an unverified result.

Assumptions are fixed parameters and independent load–capacity pairings. Fitted covariance, correlation, repeated-cycle exposure, fatigue, and cumulative damage are not modeled. Normal and minimum Gumbel retain negative support. Source runs, modifications, settings, results, and chart choices are autosaved and reopen without recalculation. Analysis ZIPs include both designs' parameters and probabilities, provenance, and an offline chart. PDF/HTML reports include both designs, the selected chart, and assumptions.

## Projects, autosave, and reports

**Project overview** opens three project pages: **Overview**, **Project Settings**, and **Reports**. Overview is a read-only inventory of analyses, saved models, datasets, and mission profiles, with buttons to open analyses and model sources. Project Settings contains project creation, naming, import/export, and autosave history. Reports assembles saved results into reports. Dataset, profile, and analysis editors stay in their workspaces. **New analysis** opens a separate creation screen from the overview or analysis sidebar.

For a Life Data **Weibull 2P** fit, **Use this model… → Create maintenance plan** creates a separate age-replacement analysis with the selected saved fit and units pinned. Existing analyses and observations are retained. Maintenance uses fixed parameter values; saving covariance with the source does not imply that the maintenance calculation propagates that uncertainty.

Maintenance sources show **Open source analysis** and, when a changed newer fit exists, **Review source update → Update to newer fit**. Chart-only saves do not trigger an update notice. Updating is explicit, preserves costs, and retains the replacement interval when units match; if units differ, the interval resets to the new Weibull scale and the review says so. Older pinned maintenance sources remain readable without rewriting their settings or forcing a recalculation. Source runs and the new references travel with project ZIPs and analysis snapshots.

**Use this model… → Create duration plan** is available for Life Data Weibull 2P fits and all supported single- and dual-stress Weibull ALT fits, beside the fitted results. It creates a separate Test Planning analysis, pins the exact source, and asks for the required operating life. Life Data supplies shape only; ALT also supplies the acceleration relationship, saved use condition, and tested stress pairs. The first tested pair initializes the test conditions; review these for the intended test. Fitted parameter uncertainty is saved with the reference but is not propagated into the plan's confidence claim.

Duration planning uses the shared model selector, **Open source analysis**, and **Review source update**. Updates preserve the target reliability, confidence, sample count, acceptance criterion, mission, and specified duration when time units match. Time-unit changes clear mission and specified duration for re-entry. Compatible ALT updates preserve the plan's customized use and test conditions; changes in stress types, units, or number of stresses reset them to the new saved conditions and say so in the review. Older pinned plans, including ones without shared references, still reopen from their saved results.

Model-consuming workspaces use the same **Model source** selector with analysis, model, units, saved time, and run ID. Each destination filters supported sources: Weibull 2P for age replacement, Weibull lifetime/ALT for duration planning, power-law growth for minimal-repair maintenance, positive-lifetime/ALT/repairable/mechanism models for missions, and standard distributions for Explorer and Stress–Strength. Stress–Strength additionally accepts saved Explorer scenarios and requires matching shared units.

Pinned sources show **source inputs changed**, **Newer fit available**, or an unavailable/incompatible source status. **Review source update → Update to newer fit** compares parameters and applies an explicit update. Mission profiles/repetitions, planning criteria, maintenance costs, and other copied distributions are retained; changed units or incompatible channels are either explicitly handled or block the update with a reason. Edited Explorer/Stress–Strength copies show their current values in the comparison. Chart-only source saves do not trigger fit updates. Source catalogs show models from the latest saved result per analysis mode; removed models remain usable only through existing pinned copies.

**Open source analysis** saves the destination and opens the source's workspace/mode. A sidebar **Return to [analysis]** button restores the destination, including nested Test Planning → Mission Profiles → fitted-model navigation. Existing saved results and archived pinned copies retain their original source versions.

- **Your data → Dataset settings** supports creating, importing, editing, renaming, duplicating, and exporting Life Data, one-/two-stress ALT, and repairable-history datasets from Life Data, ALT, and repairable-history workspaces. CSV imports explicitly map source columns to Time, Status, Count, stress, or System roles; only mapped columns are imported. Numeric system identifiers retain leading zeros. Table edits autosave incomplete drafts, with validation guidance beside the table.
- **Save dataset details** records shared time/stress units and stress meanings with the dataset. These are declarations for the entered numbers, not conversions. New analyses inherit them; linked analyses use the same declarations, with unit controls managed in Dataset settings. Older datasets retain their existing behavior until details are saved or a data-manager handoff adopts them. Conflicting legacy unit declarations must be resolved explicitly before duplication or handoff.
- The dataset dependency list includes saved analysis modes and marks results **Needs update** when fitting inputs change. Saved runs and reports remain immutable. **Start … analysis** shares the selected dataset; **Duplicate dataset** creates an independent copy first. Scenario/specification records remain listed but are edited in their respective analysis workspace.
- Mission profiles can be created, renamed, duplicated, edited, imported, and exported in the **Mission Profiles** workspace, including adding/removing stress columns. Profile time/channel unit changes convert values. Each edit saves a new version; mission predictions and test plans retain their pinned copy and show newer versions separately. Select a stored profile in the Mission Profiles workspace to apply it to a model.
- Project actions live on **Project Settings**. Analysis and dataset names and analysis notes stay with their analysis. A project can contain multiple datasets and named analyses; analyses can share a dataset. Pending committed table edits are saved and rebased before opening the overview, including incomplete drafts.
- Edits save automatically **when you press Enter or leave a field/cell**. This is not a timer that captures uncommitted keystrokes. The sidebar shows the last successful save time. Incomplete data edits are preserved too, even when they cannot yet be analyzed.
- Data, settings, chart choices, completed results, and reports live in `projects/<project-id>/project.sqlite3`. The directory is relative to this app, not an external service. Set `RELIABILITY_PROJECTS_DIR` to choose a different parent directory before launching.
- Reopening a project restores saved results and uncertainty without refitting. The newest saved project is opened at startup; choose another from the sidebar. Completed result snapshots remain immutable after data changes. View them under **Project overview → Reports → Saved analysis history** or restore their inputs.
- Autosave history restores the whole project's working state into a new version. Earlier versions, runs, and reports remain available. Changes to a shared dataset affect all analyses using it; their previous results remain saved.
- Concurrent sessions use version checks. If another session saved newer changes, this session shows **Not saved** and offers an unsaved-draft JSON download and reload; it never silently overwrites newer data. The JSON is an emergency copy, not the normal project-import format.
- **Project overview → Reports** combines saved analyses into a PDF or printable, self-contained HTML report. Add an executive summary (purpose, key results, conclusions, recommendations), reorder analyses with **Move up / Move down**, and choose each analysis’s chart and tables. Report drafts autosave with the project.
- **Preview report** shows the composed document before saving. **Save preview** stores exactly those PDF/HTML bytes; changing the outline or source status requires a new preview. **Generate report** also supports immediate generation and saving.
- Reports retain analysis summaries, assumptions, pinned model/data/profile versions, and notices when source inputs have changed or newer saved results are available. Source status is checked at generation time and frozen into the report. Saved reports do not change when working data changes. Notes and source-data appendices are optional.
- **Create report from this analysis** opens Reports and the analysis’s latest saved result selected. Reporting uses saved results without refitting. Analysis workspaces no longer repeat project management or report tabs.
- Changing a current result's model, target, chart settings, or notes creates a new immutable result snapshot automatically. The report selector defaults to the latest snapshots; enable **Show all saved result versions** for older ones.
- **Prepare project ZIP** creates a consistent portable copy, including autosave history and reports. Use **Import project ZIP** to reopen a downloaded copy without overwriting the original project.
- Back up the `projects` directory or exported ZIP files. Autosave is local persistence, not protection against disk loss. No project history is automatically purged in this version.

## Long-running Life Data and ALT analyses

Life Data and single/dual-stress ALT fits run in separate calculation processes. The page shows the current model and the number of models checked. **Cancel analysis** stops the worker, including an optimizer that is not responding. Existing saved results remain available during a replacement run; the page labels them as the previous completed result.

- You can navigate away, refresh, and reopen the same analysis. Its run continues while the application remains running. A matching completed result is recovered and saved when you return.
- Each run uses a frozen copy of its submitted observations, settings and engineering evidence. If calculation inputs changed meanwhile, the completion is identified as using earlier inputs and is not applied. Restore those inputs to use it, or run the current analysis. Saving a result still uses the existing project-version conflict checks.
- Cancelling, reaching a limit, a failed worker, or restarting the application does not replace saved results. An unfinished run is marked interrupted after restart and must be explicitly run again. A completed but not yet applied result survives a restart.
- Two fits can run simultaneously per configured project storage root; additional requests receive a busy message, with no unbounded queue. Each fit has a 10-minute wall-clock limit, a CPU-time fallback, and one numerical-library thread. Linux additionally limits each worker's virtual address space to 4 GiB. The existing 10,000-observation limit still applies. These are initial guardrails, not a measured company capacity target.

The worker service supports macOS and Linux and requires exclusive ownership of `<project-root>/.fit-jobs`. This private scratch directory keeps the latest job per analysis/workspace/user; submitted inputs and outputs are cleared after successful project saving and replaced on the next run. Scratch jobs are not part of portable project ZIPs. Project access is rechecked on every status refresh and result retrieval, and users do not share job controls. This process boundary supports cancellation; it is not a security sandbox. Other workspaces and optional bootstrap diagnostics retain their existing execution model.

After updating source or dependencies, restart the application process and verify an analysis page in the browser. A healthy server response alone does not detect stale imported modules. Reopening saved results and downloading a report are useful smoke checks; do not update source files underneath running fits.

## Statistical scope

- Uses `reliability==0.9.0` directly, with 18 maximum-likelihood model choices: Weibull 2P/3P, Lognormal 2P/3P, Exponential 1P/2P, Gamma 2P/3P, Normal 2P, Gumbel 2P, Loglogistic 2P/3P, Beta 2P, Weibull mixture, Weibull competing risks, and Weibull DS/ZI/DSZI. The original four models remain the default. In the selector, unmarked names mean 2P except Exponential (1P); shifted models have an explicit parameter count.
- **Weibull mixture** fits two Weibull 2P subpopulations and their mixing proportion (5 parameters). **Weibull competing risks** fits two independent latent Weibull mechanisms acting on each unit (4 parameters); the first failure ends life. Both require MLE and at least four distinct failure times; fewer than 20 failures prompts a warning. Component labels are arbitrary and do not identify physical failure causes.
- **Show components** overlays unweighted subpopulation curves for mixtures or latent mechanism curves for competing risks. Component CDFs in a competing-risk model are not cause-specific cumulative incidence. Only parameter confidence intervals are available; combined-curve and life-quantile intervals are explicitly unavailable. Quantile point estimates solve the combined survival function numerically. Singular-Hessian intervals are displayed as unavailable rather than zero-width bounds.
- **Weibull DS / ZI / DSZI** add an eventual failure fraction (DS), a probability mass at time zero (ZI), or both. MLE only. Zero-time failures are preserved; every incompatible candidate is excluded without dropping observations. Censoring at time zero is rejected. DS is a model assumption about eventual failure, not proof that surviving units have unlimited life.
- DS/ZI/DSZI use population quantiles: a quantile within the zero-time mass is 0; a quantile at or above DS has no finite value and is labeled **Not reached**. Saved tables include a status column, and JSON exports use null plus the status. Parameter intervals are available where estimated; boundary/singular-Hessian intervals and curve/life-quantile intervals are unavailable.
- Zero-time failures appear on linear and diagnostic plots. Log-time probability plots omit them with a counted annotation. Density and hazard show only the positive-time continuous part and label the separate zero-time mass. Q–Q/P–P model comparisons omit infinite reference quantiles; P–P compares actual CDFs at common times, including the zero-time jump.
- Exponential fits normalize time for numerical stability, then convert parameters, intervals, and likelihood-based scores back to the original units.
- Handles nonnegative failure times and positive right-censored times, with a minimum of three failures and two distinct positive failure times; maximum 10,000 observations.
- Counts are supported for all 18 models. Weibull 2P uses the library's grouped-count MLE when any count exceeds 1; other models use equivalent repeated observations. Kaplan–Meier, confidence intervals, fit scores, failure ranks, and totals all account for every unit. Failed grouped optimizations are excluded rather than labeled as successful MLE fits.
- Shifted three-parameter models require three distinct failure times. Beta requires **every** failed and censored observation strictly between 0 and 1; incompatible candidates are excluded with an explanation, without deleting rows or rescaling inputs. The optional `fraction` unit is only a label. Beta curves stop at 1; survival beyond 1 is zero and hazard is undefined at/above 1.
- Shifted-model curve and life-quantile intervals treat the fitted threshold as fixed, as in the upstream library. Exponential 2P has no threshold interval; it displays unavailable values instead of upstream zero-width placeholders. Beta offers parameter intervals but no curve or life-quantile intervals.
- Normal and Gumbel fits are untruncated and may assign probability to negative lifetimes. The selected model shows this probability when material. Gumbel uses the minimum extreme-value convention. These models require positive input observations.
- Shows failure points at censor-adjusted plotting positions and censored times as bottom tick marks. Density and hazard show both failures and censored observations as separate rows of bottom ticks; they do not assign an empirical density or hazard to individual observations. All observations are included without downsampling.
- Shows the selected model's pointwise reliability confidence band by default, using the library's fitted parameter uncertainty. Optional time-oriented bands use the same covariance and quantile-bound calculations as the life table. Both are two-sided pointwise intervals, not simultaneous bands. Numerically unavailable tail bounds are omitted. PDF/HTML reports use the same horizontal or vertical band coordinates as the browser.
- Fitted confidence bands and independent Kaplan–Meier overlays are available on survival, failure probability, Weibull probability, and cumulative hazard views. These controls are disabled for density and hazard, where the library does not supply curve intervals. Beta, mixture, and competing risks disable only the fitted-band control; empirical overlays remain available. Unbounded transformed endpoints are omitted.
- Weibull probability uses logarithmic time and a Weibull probability scale: a fitted two-parameter Weibull is straight. Other fitted families can be compared on the same axes. Target time zero is omitted from this logarithmic view. The default probability-axis window is 0.1%–99.9%, expanded as needed to include observed ranks; zoom to explore further.
- Parameter intervals and time intervals for the requested life percentiles use the selected library fit and confidence level. B10/median/B90 are the default table percentiles. The B10 and median summary cards stay fixed when custom table percentiles are entered. Models without quantile intervals still provide point estimates (or explicit zero / not-reached status for DS/ZI/DSZI).
- BIC compares the chosen candidates; the lowest score does not guarantee model suitability.
- Assumes independent units with comparable exposure conditions and non-informative censoring. Labeled failure-cause analysis and left/interval censoring are outside this version. Recurrent-event histories have their own Repairable systems workspace. Single- and dual-stress accelerated life testing are available in the ALT workspace.

The app imports the upstream library as a dependency; it does not copy or modify its source. Upstream is licensed under LGPL-3.0. This interface is an independent project.

## Check

```sh
uv sync --locked
uv run --locked python -m quality check
uv run --locked python -m quality test
```

The process combines Ruff, Pyrefly, dependency and architecture checks, coverage, generated numerical/storage tests, real browser tests, security scans, and scheduled mutation testing. See [Quality and validation](docs/QUALITY.md) for the complete commands, CI gates, existing type debt, and release criteria.


## Physics of Failure: fatigue

The **Physics of Failure** workspace starts with stress-life fatigue and Palmgren–Miner damage. Fit an S–N curve from editable/imported fatigue tests, or specify a reference stress, reference life and slope. Choose Basquin (log–log) or the library's semi-log S–N convention. Stress inputs are **amplitudes**, cycle counts are **cycles rather than reversals**, and tests and loads must share the recorded stress ratio R. Units label values without converting them.

- **Fatigue data:** `Stress,Cycles,Status` columns; Status is `Failure` or `Runout`. At least three failures spanning distinct cycle counts are needed. Runouts appear on the chart but are excluded from regression; they are not processed as failures or used to infer an endurance limit.
- **Load spectrum:** `Stress,Cycles` columns; all rows comprise one repeating spectrum. Each row contributes `n/N`; their sum is damage per spectrum. The displayed repetition and cycle estimates use the conventional D = 1 threshold. They are not failure probabilities or guaranteed service lives.
- **Compare another design:** separate material curves, names and load multipliers. Both designs start in Test data mode with distinct example observations. Design B uses a synthetic comparison material with longer fatigue life; replace each design's data with your own measurements. Points and fitted mean confidence bands apply to both designs. The shared spectrum is evaluated against each curve after its design's load multiplier. The multiplier also applies to the query stress; it does not change the material curve.
- **Endurance limit:** optional, explicitly supplied, never estimated automatically from runouts. Rows at or below it contribute zero modeled damage; this does not establish infinite physical life. Observed failures at or below a supplied limit are rejected as inconsistent.
- **Confidence interval:** optional pointwise fitted-mean stress band, based on Student-t regression uncertainty. For Basquin it describes geometric mean stress in log regression space. It is not a new-specimen prediction interval, fatigue reliability bound, or confidence interval on inverted life. Specified curves have no confidence band.

The app flags extrapolation, preserves both designs' tables and settings, autosaves drafts, and reopens completed JSON snapshots without refitting. Analysis ZIPs contain raw data, curve settings, design comparisons, damage tables and an offline chart. Shared PDF/HTML reports reproduce saved inputs and results; source-data appendices are optional. CSV upload and pasted CSV/TSV require the headers above, with up to 10,000 rows per table.

S–N mode scope: no mean-stress corrections, load-sequence effects, rainflow counting or censored fatigue regression. Strain-life and crack growth are separate analysis types in the same workspace. The semi-log regression is checked against `reliability.PoF.SN_diagram`; Miner uses the same `sum(n/N)` convention as `palmgren_miner_linear_damage` while exposing numeric results for persistence and reports.


### Strain-life fatigue

In **Physics of Failure**, choose **Analysis type → Strain-life (ε–N)**. The S–N and strain-life modes keep separate inputs, views and saved results, and switching back restores the previous mode. Existing S–N analyses and their snapshots remain usable.

Enter the elastic modulus E, fatigue strength/ductility coefficients σ′f and ε′f, fatigue exponents b and c, and cyclic Ramberg–Osgood properties K′ and n′ for each material. Illustrative Design A and B properties differ. E, σ′f, K′ and all stress inputs share the selected stress unit. Changing units relabels values without converting them. ε′f is a dimensionless strain fraction; the loading input and plotted strain amplitudes use percent.

- Choose **strain amplitude** (e.g. 0.5 means 0.5%, or 0.005 strain) or **stress amplitude**, with mean stress entered separately. Amplitude is half the range. Cyclic Ramberg–Osgood resolves the corresponding amplitude and actual elastic/plastic strain contributions. Mean strain and a hysteresis loop are not inferred.
- Life uses **Coffin–Manson–Basquin**, with **Morrow**, **modified Morrow**, and **Smith–Watson–Topper (SWT)** available for nonzero mean stress. At zero mean stress the uncorrected equation is used, matching the library convention. Morrow methods require mean stress below σ′f; SWT requires positive maximum stress. A bracketed logarithmic solver resolves life from 0.5 to 1e15 cycles and rejects unresolved cases rather than returning a misleading number.
- The **strain-life curve** separates model terms and marks the query. With SWT the curve holds the query maximum stress fixed, and its components are elastic/mixed *equation terms*, not the applied physical strain split. Actual elastic/plastic strain amplitudes appear in the metrics and results table. **Cyclic stress–strain** plots the amplitude relationship, not hysteresis.
- Compare two materials under the same loading inputs, save immutable results, restore previous runs, export JSON/CSV/offline plots, and include results in shared PDF/HTML reports. Properties are specified point values: there is no fitting, observed-data overlay, confidence interval or reliability probability in this mode.

The fatigue endpoint is the one represented by the supplied coefficients, commonly crack initiation. Crack propagation, rupture, mean-stress relaxation, variable-amplitude strain damage, and estimating these properties from test data are not included. Material data should match the operating environment and test convention. The correction equations are checked against the installed `reliability.PoF.strain_life_diagram`; the amplitude conversion is explicitly based on cyclic Ramberg–Osgood rather than independent loading/unloading branches.


### Crack growth

In **Physics of Failure**, choose **Analysis type → Crack growth**. This third method keeps its geometry, material, view and saved results separate from S–N and strain-life inputs.

- Specify an **unnotched thin plate** with a through-thickness edge or centre crack. For a centre crack, `a` is the half-length, so total crack length is `2a`. Maximum force is in **kN**, dimensions in **mm**, and fracture toughness in **MPa√m**. Loading is constant amplitude from zero to maximum force (`R = 0`). Paris `C` uses crack growth in **metres/cycle** and ΔK in **MPa√m**, with units dependent on exponent `m`.
- Predict to **fracture** or a **target crack size**. The app reports cycles to the actual stopping point, final crack size, and cycles to fracture when available. A target beyond fracture stops at fracture and is flagged. Already-critical cracks have zero remaining life. The app stops at `a/W = 0.5`; reaching that geometry boundary is explicitly distinguished from fracture.
- Plot **crack size versus cycles**, **stress intensity versus crack size** (with Kc), or **growth rate versus crack size**. Optionally overlay the simplified constant-geometry model and compare two independently editable designs. Default A/B properties differ; plotted markers are predicted endpoints, not measured data.
- The updated model follows the unnotched equations in `reliability.PoF.fracture_mechanics_crack_growth`, including its net-section stress convention `S = 1000 P / [t (W - a)]` for both crack types. Bounded quadrature integrates Paris growth and a bracketed root determines fracture, avoiding an unbounded one-cycle loop. This gives small differences from the upstream Euler cycle counts and also supports `m = 2`. The simplified model uses gross-section stress and fixed geometry factors (1.12 edge, 1 centre).
- Autosave, immutable run restore, archive import/export, PDF/HTML reports, and a ZIP containing JSON, comparison/property tables, both models' growth histories, and an offline chart are included. Reopening stored results does not rerun the solver.

This is fixed-property propagation life from an existing crack. It does not infer confidence bounds or failure probabilities, crack initiation, an inspection interval, threshold/arrest, plastic collapse, variable-load effects, notches or surface cracks. The geometry and linear-elastic applicability must match the case. See the [upstream fracture-mechanics scope](https://reliability.readthedocs.io/en/stable/Fracture%20mechanics.html).


### Mechanism models

Choose **Physics of Failure → Analysis type → Mechanism models** for **Arrhenius**, **Hallberg–Peck**, and **Black’s equation**. This is a separate saved mode under the existing workspace, preserving S–N, strain-life and crack-growth inputs and results.

- Enter specified **activation energy in eV** and, where applicable, the positive inverse-power exponent for humidity or current density. Each mechanism retains its own coefficients for each design. A/B examples have different coefficients.
- Set **use** and **test** temperatures. °C, °F and K convert both designs' temperature values when changed. Hallberg–Peck uses %RH; Black uses conductor **current density**, with conversions among A/cm², A/mm² and A/m². Current in amperes alone is not current density. The time unit labels exposure and reference-life values without converting them.
- **AF = life(use) / life(test)**. Arrhenius uses `exp[(Ea/k)(1/Tuse − 1/Ttest)]`; Hallberg–Peck multiplies by `(RHtest/RHuse)^n`; Black multiplies by `(Jtest/Juse)^n`. Absolute temperatures are in K and `k = 8.617333262145e-5 eV/K`.
- **Equivalent use exposure** is test exposure × AF. **Required test exposure** is target use exposure ÷ AF. An AF below one is valid and explicitly identified. Enable **Project life from a reference** to supply a known lifetime statistic at the entered test conditions; its use-condition projection is reference life × AF. In specified-coefficient mode, no absolute life is inferred without that reference. Fit from data supplies characteristic life directly; neither mode establishes qualification confidence.
- Charts sweep test temperature while keeping use temperature and the secondary stress pair fixed. There are no measured-point overlays or confidence bands for specified coefficients. Numerical overflow, invalid temperatures, zero humidity/current density and invalid reference lives produce an error rather than stale results.
- **Fit this model from test data →** creates or reopens a linked ALT draft. It configures temperature-only Exponential fitting for Arrhenius, or temperature-first Power Exponential fitting with humidity/current density second for Hallberg–Peck/Black. It starts with an empty data table and preserves other ALT analyses. Import observations in **Your data**, including censoring/counts as appropriate, then fit using the existing MLE and confidence-interval workflow.
- Compatible ALT fits now include the **equivalent physical form**, activation energy `Ea = k a`, and physical exponent `n = −n_ALT`, with transformed standard errors/confidence bounds in the UI, CSV exports and reports. Recognizing an equation does not establish that it is the actual failure mechanism; fitted negative coefficients are surfaced for review.
- Autosave, A/B comparisons, immutable run restoration, project archives, offline charts, JSON/CSV exports, and PDF/HTML reports are supported. Specified-coefficient projections are point estimates; they do not establish qualification confidence, combine failure mechanisms, or imply statistical uncertainty. Mission profiles are described below.

Sources: [NIST Arrhenius](https://itl.nist.gov/div898/handbook/apr/section1/apr151.htm), [NIST electromigration models](https://itl.nist.gov/div898/handbook/apr/section1/apr153.htm), and [Hallberg–Peck in the ECSS digital reliability handbook draft](https://nrpmhandbook.reliability.space/en/stable/eee/handbook/reliability_prediction/wear_out_failures.html). Thermal acceleration and generalized Eyring interactions are described below. Variable mission profiles are described below.


### Thermal cycling acceleration

Within **Mechanism models**, select **Thermal Coffin–Manson** or **Norris–Landzberg**. Both use **cycles** for input exposure, reference life and primary projections. Thermal temperatures, cycle counts, reference lives and chart choices are stored separately from the earlier hour-based models. The two thermal models retain separate temperature-range exponents for each design.

- Enter use/test minimum and maximum temperatures and full-cycle frequencies in **cycles/hour**. Minimum and maximum convert together when changing °C/°F/K; ranges use temperature differences without an absolute-temperature offset. Each maximum must exceed its minimum and temperatures must exceed absolute zero.
- **Thermal Coffin–Manson:** `N = A ΔT^(-n)`, so `AFcycles = (ΔTtest/ΔTuse)^n`. It ignores frequency and absolute temperature in cycle life; frequency is still used to convert cycles to elapsed hours. This is distinct from the plastic-strain equation in the strain-life mode.
- **Norris–Landzberg:** `N = A ΔT^(-n) f^m exp[Ea/(k Tmax)]`. The implemented positive-`m` convention gives `AFcycles = (ΔTtest/ΔTuse)^n (fuse/ftest)^m exp[(Ea/k)(1/Tmax,use − 1/Tmax,test)]`. Maximum temperature is absolute K; activation energy is eV. A/B coefficient examples differ and are illustrative, not certified alloy data.
- **Equivalent use cycles** = test cycles × cycle AF; **required test cycles** = target use cycles ÷ cycle AF. Enable reference-cycle-life projection to compute use life in cycles, or use Fit from data for fitted characteristic life. The entered reference may represent a selected lifetime statistic; its projection assumes the same acceleration applies to that statistic.
- **Elapsed time** is a separate expandable result: time AF = cycle AF × test frequency/use frequency; equivalent use hours = equivalent use cycles/use frequency; required test hours = required test cycles/test frequency. These assume continuously repeating cycles and are not calendar-life estimates with unspecified idle time. Required cycle counts are continuous estimates; round upward for a whole-cycle test plan.
- Plot cycle AF against **test temperature range** or **test frequency**, with A/B curves and markers for entered test conditions. A range sweep holds the test minimum fixed, so the maximum-temperature contribution also changes in Norris–Landzberg. A frequency sweep holds all temperatures fixed. Coffin–Manson's frequency curve is flat by definition.
- Includes autosave, snapshots, archive import/export, CSV/JSON/offline plots, and shared PDF/HTML reports. The specified-coefficient mode does not imply fitted CI or observed-data overlays; select Fit from data for fitted results. The ALT fitting button is hidden for these two models; the existing one/two-stress ALT engine does not fit the full three-variable Norris–Landzberg equation. Thermal coefficient fitting and mission-profile accumulation are described below.

The equations follow [TI SPRABY2 section 4.2](https://www.ti.com/lit/an/spraby2/spraby2.pdf) and [NIST's thermal fatigue discussion](https://itl.nist.gov/div898/handbook/apr/section1/apr153.htm). Applicability assumes the same failure mechanism and compatible construction and cycle shape. Frequency does not independently resolve dwell, ramp rate, creep, thermal shock or phase changes.

### Generalized Eyring

Choose **Mechanism model → Generalized Eyring**, then select **Temperature only**, **Temperature + power stress**, or **Temperature + exponential stress**. Use specified coefficients for acceleration, equivalent exposure, required test exposure, and optional reference-life projection. A/B comparisons, saved results, project archives, CSV/JSON, offline charts and PDF/HTML reports are supported.

The implemented convention is `life = A T^alpha exp[Ea/(kT) + (B + C/T) g(S/S0)]`, with absolute temperature in K and activation energy in eV. The power form uses `g(x) = ln(x)`; the exponential form uses `g(x) = x`; temperature-only omits the secondary-stress term. The constant A cancels in `AF = life(use)/life(test)`. Alpha is the exponent in **life**, so classical Eyring uses -1. B and C are signed; C has units K. The **Temperature–stress interaction** toggle enables C; otherwise C is zero.

- Secondary stresses include humidity, voltage, current, current density, power, pressure, force/load, mechanical stress and a named custom positive stress. Each type retains its own input values and unit. Power and exponential forms retain separate B/C coefficients for each design. Hidden coefficients are excluded from calculations.
- **Stress normalization S₀** defines the dimensionless stress basis of the coefficients. It is not a reference lifetime. Changing units converts both stresses and S₀ for both designs, leaving predictions unchanged. Changing S₀ alone generally changes the model and requires corresponding coefficients. For exponential stress, multiplying S₀ by q requires multiplying B and C by q. For power stress, multiplying S₀ by q requires `Ea_new = Ea_old + k C ln(q)` to preserve acceleration (the omitted A also changes for absolute life).
- Alpha zero, B/C zero recovers Arrhenius; alpha zero, B = -n, C zero in the power form recovers the common inverse-power stress multiplier. Defaults are illustrative examples, not universal material coefficients.
- Charts sweep test temperature or secondary test stress, holding other conditions fixed. Humidity sweeps stay within 100% RH. Markers identify the entered test condition. Specified coefficients give point estimates. Fit from data adds observed-point diagnostics and fitted confidence bands.
- Generalized coefficient fitting is available through **Coefficient source → Fit from data**, including the optional interaction. More than one additional non-thermal stress is not yet supported. The ALT shortcut is hidden because the full interaction model is not one of the existing ALT likelihoods. Existing temperature-only ALT Eyring fitting remains available separately.

Equations and stress functions follow [NIST Eyring models, section 8.1.5.2](https://www.itl.nist.gov/div898/handbook/apr/section1/apr152.htm) and [common special cases, section 8.1.5.3](https://www.itl.nist.gov/div898/handbook/apr/section1/apr153.htm), expressed here on an explicit normalized-stress basis.

### Mission Profiles workspace

Open **Mission profiles**, or select **Apply a mission profile** from a saved Life Data, ALT, Repairable Systems or mechanism result. Choose a saved model and a reusable project profile. Edit ordered duration/duty/stress blocks on the Profile tab; view predictions and conditions over elapsed time on the Prediction tab. **Open source analysis** returns to the full fitted-model view.

- Lifetime models show reliability and available pointwise confidence bands. ALT and fitted physics models carry cumulative exposure through changing conditions. Repairable models show expected cumulative failures on an operating-time clock. Specified-coefficient physics models show deterministic damage or equivalent exposure.
- Profiles have independent names, units and versions. They can be reused or duplicated. Existing analyses keep their pinned profile and model versions until explicitly updated. Old mechanism profiles are copied into this workspace through the handoff, and their original saved runs remain readable.
- Duty assumes aging pauses during idle time. Fractional repetitions traverse the next profile in order; they do not proportionally scale every block. Temperature/stress unit changes and compatible time-unit changes convert values.
- Autosave, project archives, immutable runs, CSV/JSON/offline chart exports and PDF/HTML reports preserve the profile and source model. **Create test plan for this mission** pins the protocol in a binomial plan; the target reliability and confidence remain independent of the predicted curve.

See [Mission Profiles calculation contract](docs/MISSION_PROFILES.md) for supported models, cumulative-exposure equations, uncertainty propagation and limitations.

### Fitting thermal models from observations

For **Thermal Coffin–Manson** or **Norris–Landzberg**, select a design and set **Coefficient source → Fit from data**. Enter or import cycles, Failed/Censored outcome, minimum and maximum temperatures, frequency (cycles/hour), and optional Count. A censored observation is a runout at the entered cycles. Choose confidence and select **Fit thermal model**. Synthetic examples are available separately for A/B and are labelled as synthetic.

- Fits use a custom censored Weibull regression engine (SciPy optimization and autograd derivatives), with a common Weibull shape across conditions. The characteristic life follows the same thermal equations used by the specified-coefficient models. Multiple optimizer starts, stationary-gradient checks and a finite shape limit guard against failed or degenerate fits.
- Coffin–Manson estimates the scale, temperature-range exponent and Weibull shape. Norris–Landzberg also estimates frequency exponent and activation energy. The latter requires independently varied temperature range, frequency and maximum temperature; rank-deficient or severely confounded designs are rejected. Repeated counts are likelihood weights and are not mistaken for independent stress levels. Censored-only groups can contribute.
- Confidence intervals use the observed-information covariance. Scale and shape intervals use log transforms; coefficient intervals allow either sign. Prediction intervals for characteristic life, B10 and median (B50), and pointwise AF confidence bands use the full parameter covariance. An ill-conditioned information matrix yields an explicit uncertainty-unavailable notice. Negative physical coefficients and extrapolation outside the tested predictor region are flagged.
- **Observed vs predicted plot** shows actual failures and runout limits against predicted median cycles, separately for fitted A/B designs. **Observed points** and **Fitted confidence interval** are toggles. CI bands appear on the range/frequency acceleration curves; the diagnostic scatter is not a confidence or prediction band for individual observations.
- The fitted model automatically supplies characteristic life at the entered use/test conditions. These lifetimes correspond to **63.2% failed**, not MTTF or median. The prediction table labels B10 and median separately. **Apply a mission profile** uses the saved coefficients and Weibull shape to predict time-varying survival, with pointwise parameter-confidence bands where available, in the separate Mission Profiles workspace.
- Coefficient sources, data and completed fits are retained independently for each design/model. Editing thermal observations or confidence invalidates the fit; results stay hidden until explicitly refitted. Switching to specified coefficients preserves the data and fit. Temperature-unit changes convert only the display of stored Kelvin data and do not refit. Saved results, covariance, observations, diagnostics, exports and PDF/HTML reports are restored without optimization.

This version supports right censoring and a common-shape Weibull lifetime model; it does not fit competing mechanisms, variable-shape models, generalized Eyring, interval censoring, or mission-profile test histories as individual constant-condition observations. Model uncertainty and small-sample coverage limitations remain. See [NIST's censored Weibull estimation example](https://www.itl.nist.gov/div898/handbook/apr/section4/apr413.htm).


### Fitting static-stress mechanism models

In **Physics of Failure → Mechanism models**, choose Arrhenius, Hallberg–Peck,
Black’s equation or Generalized Eyring, then **Coefficient source → Fit from data**.
Enter/import `Time, Status, Temperature, Stress, Count` (omit Stress for temperature-only
models; Count defaults to 1). CSV inputs use the displayed units. Failed and Censored
(runout) observations are supported. Data are stored in hours, K and canonical stress
units; changing display units preserves the fit. A year is 365.25 days. The existing
manual exposure/reference inputs remain labelled values rather than converted times.

The fit uses censored Weibull MLE with a common shape and the selected physical life
law. It reports coefficients, characteristic life, B10 and median with pointwise
asymptotic confidence intervals. Acceleration-factor/exposure curves include fitted
bands; observed-versus-predicted plots show failures and runouts. Each design/model/form
has its own data and fit. Editing data, confidence, Eyring interaction or normalization
requires an explicit refit; temperature/stress query changes predict from the saved fit.

Generalized Eyring supports temperature only, power stress and exponential stress,
with optional temperature–stress interaction. Alpha and activation energy are both
estimated; at least three distinct temperatures and an identifiable test design are
required. Full rank alone does not imply precise coefficients: review their intervals.
Fitted coefficients are signed and may disagree with the assumed acceleration direction.
The formulation follows [NIST’s Eyring model](https://www.itl.nist.gov/div898/handbook/apr/section1/apr152.htm).

Fitted characteristic life supplies the scale for the Mission Profiles workspace. Legacy mission damage
remains a point estimate, not a failure probability, and does not propagate fitted
uncertainty. Autosave, immutable snapshots, project archives, CSV/ZIP and PDF/HTML
reports include the observations and fitted results; reopening does not rerun MLE.
Linked ALT fitting remains available for the other supported lifetime distributions.


### Maintenance planning

Choose **Repairable systems → Analysis type → Maintenance planning**. The failure-history
and maintenance modes keep independent data, settings and completed results within the
same analysis. Enter Weibull 2P scale/shape or select a pinned saved Life Data Weibull fit,
then enter the total preventive and corrective replacement costs and a current interval.
The source selector shows the full analysis name and saved date. Saved fits retain their
original time unit; manual units are labels, not conversions.

The planner compares the current interval, the continuous optimal age, and run-to-failure.
It shows cost per operating time, savings, the cost curve, expected cycle lengths, and
preventive/failure replacement fractions. Costs can include parts, labor and monetized
downtime/consequences; the denominator excludes replacement downtime. Currency is a label.

Every replacement resets age: replace at failure or at age T, whichever comes first.
The renewal cost is `[Cp S(T) + Cf (1-S(T))] / integral_0^T S(t) dt`;
run-to-failure costs `Cf / E[L]`. For beta <= 1 or Cp >= Cf, no finite age reduces cost.
Otherwise the stationary equation is solved in normalized log-age, rather than a truncated
search grid. A negligible-saving notice accompanies optima indistinguishable at display
precision. This matches the [library's q=0 cost equation](https://reliability.readthedocs.io/en/latest/Optimal%20replacement%20time.html).

Inputs are point values, including fitted parameters. No CI, calendar availability,
general imperfect repair, block replacement, fleet constraints or discounting is inferred.
Crow–AMSAA growth beta is deliberately excluded as a lifetime source. Cost optimization
does not replace engineering safety or maintenance requirements. Plans autosave with
pinned source provenance, immutable snapshots, project ZIPs, CSV/offline chart export,
and shared PDF/HTML reports; reopening uses the saved result.


### Additional repairable-system methods

The growth selector also offers **Duane regression** (choose one system),
**bias-corrected Crow–AMSAA** (common independently fixed observation end), and
**MCF least squares** (the upstream nonlinear power-law regression objective).
Duane and the bias correction do not claim joint curve intervals. The correction
has exact conditional shape bounds; MCF regression intervals are approximate because
empirical cumulative points are correlated. Ordinary MLE remains the default and
supports differing system ends.

Open **Estimates & trends** for Laplace statistics, approximate
two-sided p-values, HPP rates and exact central Poisson rate intervals. The pooled
Laplace test standardizes each history by its own observation end. A nonsignificant
trend does not establish a constant process, and differing system trends can cancel.
Zero-failure histories contribute exposure and have a positive HPP upper bound.
Failure-terminated sampling is not inferred from a final failure coinciding with End.

Charts include intensity, instantaneous MTBF `1 / intensity`, cumulative MTBF `t / M(t)`,
and observed interarrival times with incomplete final intervals marked as censored tails.
The reciprocal-intensity line is a local rate summary, not an exact expected next gap
for a changing NHPP. Optional HPP overlays and a projection range keep empirical data
limited to observed ages. MTBF target planning distinguishes the two MTBF definitions,
reports additional age from the latest end, and handles already-reached and unreachable
targets. Projections assume the fitted improvement continues; extra operation alone
is not a reliability improvement program. Settings, tables and targets travel with
saved results and reports.

### Periodic replacement with minimal repair

In Maintenance planning, choose **Periodic replacement with minimal repair**.
Failures receive as-good-as-old repairs; scheduled replacement resets age to zero.
Enter power-law characteristic age eta and exponent beta, or pin a saved repairable
power-law fit. A development-growth fit is only suitable if it describes repeatable
equipment aging that scheduled renewal actually resets. It is not a lifetime Weibull
fit. Each maintenance policy keeps independent parameters, costs, units and sources.

For scheduled replacement cost Cs and repair cost Cr, cost per operating time is
`[Cs + Cr (T/eta)^beta] / T`. When beta > 1, the optimum is
`eta [Cs/(Cr (beta-1))]^(1/beta)`. No scheduled renewal has an unbounded long-run rate.
For beta <= 1 there is no finite optimum; the limiting rate is Cr/eta for beta=1,
and zero for beta<1 under indefinite decline. A limiting zero is not a realizable
free schedule. Savings compare against the entered current schedule. No uncertainty
propagation or calendar downtime calculation is implied.

The installed library q=1 implementation multiplies its `cost_PM` by expected
failures and uses `cost_CM` as the constant. Here the labels explicitly follow the
actual event: Cr for each minimal repair, Cs for each scheduled replacement.


### Repairable-system fit diagnostics

In **Repairable systems → Failure histories & growth → Chart**, choose a
**Diagnostics** view. Use **Diagnostic system** to inspect all fitted histories
or one system without refitting the selected model:

- **Observed vs fitted counts:** each system's actual count against M(T) at its own
  observation end, including systems with no failures.
- **Count residuals:** N(t)-M(t) through each system's actual observation end.
- **Event-time P–P:** transformed ages (t/T)^beta against empirical midpoint ranks.
  This checks timing shape conditional on counts; it does not check count scale.
- **Rescaled gaps:** increments in M(t), with the incomplete final gap marked as a
  censored lower bound. Numbering restarts for every system.

The optional values table includes end-count Pearson residuals, tied-age counts,
transformed event positions and gaps. These are descriptive checks with fitted
parameters and fixed-end censoring; no naive KS p-value, residual cutoff or pass/fail
label is supplied. Sparse histories and tied ages are called out. The details expander
records the assumptions and references. Numerical overflow is reported explicitly.

The selected diagnostic chart and system scope are saved, restored and used in PDF/HTML
reports. Analysis ZIPs include diagnostic count/event CSVs for the full fitted scope,
plus interpretation notes. Diagnostics use the saved model and event history, without
refitting. Older snapshots without event-level history request a new analysis run.


### Life Data: probability plots, histograms, likelihood and tests

Under **Model comparison** in the **Estimates & models** tab, the collapsed
**What do these fit metrics mean?** expander defines BIC, AICc, likelihood,
Anderson–Darling and the bootstrap tests in plain language with source links. No rank is called a fit percentage,
and no large p-value is called a pass. Saved PDF/HTML reports include an interpretation
of ranking, current bootstrap evidence, censoring and estimates beyond observed follow-up. See the
[validation register](docs/VALIDATION.md#fit-interpretation-and-large-synthetic-regressions)
for the decision rules, metric research and two reproducible 10,000-unit regressions.

The Life Data **Plot view** selector includes **Distribution probability**,
**Censor-aware histogram**, and **Likelihood contours**. The probability view uses the
selected family's axes for all eight base families and standard shifted variants,
censor-adjusted failure ranks, and optional pointwise reliability bands where supported.
Gamma/Beta axes depend on fitted shape; shifted models subtract their threshold.
The existing Weibull scale remains available for Exponential and cross-family comparisons.

Histograms sum Kaplan-Meier failure-mass increments into equal-width bins and divide by
width. They preserve unresolved tail mass instead of normalizing observed failures to one.
Censored times appear only as a rug. Tied failures are counted before censor removals.
The bin count, tail mass and underlying table travel with saved views and exports.

Likelihood plots include failure log densities and censor log survivals with Count weights.
Two free parameters give a contour surface; one free parameter gives a likelihood curve.
Fixed thresholds and other parameters stay fixed in the displayed slice. These contours
show relative log-likelihood drops, not confidence regions or profiled nuisance parameters.
The range slider changes only the displayed parameter grid, without refitting.

Open the **Goodness of fit** tab to run KS and Pearson tests with parametric-bootstrap
calibration. A seeded simulation refits the family by diagnostic SciPy MLE each time;
those diagnostic estimates are recorded separately from the library fit. Supported fixed
Weibull shape and Normal/Lognormal spread are preserved. Pearson uses fitted equal-mass
bins, retains censor-tail counts, and requires adequate expected counts. p-values use
(B_exceed+1)/(B+1); resolution and Monte Carlo standard errors are shown. A large p-value
is not proof of fit. Failed simulations abort calibration instead of being silently dropped.

Tests support the eight unshifted standard continuous families with uncensored data or a
user-confirmed common independent fixed stopping time (Type I). Matching censor timestamps
do not establish the design. Mixed/unspecified censoring, estimated shifts, compound/adjusted
models and least-squares calibration are not supported. Never run an uncensored test on
only the failure subset. Test outputs are keyed to inputs/model/settings, saved in the
analysis view and snapshots, exported as JSON/CSV, and included in PDF/HTML reports without
rerunning simulations. Changing inputs or testing options makes old test results stale.

## License

[MIT](LICENSE).

# Reliability capability audit

Audited against the installed **reliability 0.9.0** package and the upstream documentation. This is a coverage checklist, not a claim that the missing features are implemented.

Sources: [official documentation and API index](https://reliability.readthedocs.io/en/latest/), [upstream repository](https://github.com/MatthewReid854/reliability). The installed package is the authoritative implementation target. The machine-readable [API inventory](library-api-inventory.json) records every top-level public definition, constructor, and public class method found in its 12 modules. It contains 168 top-level definitions: 132 outside Utils, including 17 datasets, and 36 utility definitions. Definition counts are not independent user-feature counts.

## Current app

- CSV import with time/status/count mapping, pasted times, and editable individual or counted observations. Count defaults to 1; original rows and counts persist in projects, snapshots, exports, and report appendices. The 10,000 limit applies to total units, not grouped rows.
- Right-censored and failed observations; explicit 1 = failed, 0 = censored convention.
- Thirteen standard MLE fits: Weibull 2P/3P, Lognormal 2P/3P, Exponential 1P/2P, Gamma 2P/3P, Normal 2P, Gumbel 2P, Loglogistic 2P/3P, Beta 2P. Shifted curve/quantile intervals condition on the fitted threshold; Beta has parameter intervals only. Exponential 2P threshold intervals are unavailable.
- Optional Weibull mixture and competing-risk MLE fits with component curves, parameter intervals, and numerical combined quantiles. Curve/quantile intervals unavailable.
- Weibull DS/ZI/DSZI models with zero-time failures and explicit unattainable quantiles. No curve or life-quantile intervals; boundary parameter intervals shown as unavailable.
- Parameter estimates and confidence limits; BIC, AICc, log likelihood, and Anderson–Darling scores. Candidate table sorted by BIC.
- Selected-model survival probability at an entered time; B10 and median point estimates; custom life-percentile time intervals in the details table (B10/B50/B90 by default).
- Survival curves, actual failure times at censor-adjusted rank positions, censored-time markers, and selected-model pointwise reliability confidence bands.
- Failure probability, Weibull probability, density, hazard, and cumulative hazard views; persisted in projects, snapshots, HTML/PDF reports, and interactive exports. Density/hazard display observation-time rugs and have no CI or Kaplan–Meier overlay.
- Independent Kaplan–Meier curve/interval toggles and fitted-curve comparison.
- CSV and ZIP export, including an offline interactive chart and analysis settings.

The example data are app-specific; the upstream dataset catalog is not exposed. Candidate comparison includes optional Weibull mixture and competing-risk models; also supports Weibull DS/ZI/DSZI; it does not call Fit_Everything. Beta candidates require all observations strictly inside (0, 1); no observations are dropped or automatically rescaled. Using rank-adjusted plotting positions is not the separate RankAdjustment estimator workspace.

## Complete workspace checklist

Unchecked items are not yet exposed in the app, even when a supporting library calculation is already used internally.

### 1. Life data and fitting

- [x] Four basic model fits listed above, MLE, right censoring, parameter intervals, fit scores.
- [x] Remaining standard fits: Weibull 3P; Exponential 2P; Normal 2P; Gumbel 2P; Lognormal 3P; Gamma 3P; Beta 2P; Loglogistic 2P/3P. Includes saved results, six chart views, and reports.
- [x] Grouped Weibull 2P MLE using observation counts, with weighted totals and empirical plots. All other standard models accept counted input through equivalent repeated observations. Exact-time counts only; no interval-binned failures.
- [x] Weibull mixture (5 parameters) and competing-risk (4 parameters) MLE fits, counted/censored observations, component curves, all eight plot views, project snapshots, and reports. Parameter intervals only; combined-curve and life-quantile intervals unavailable.
- [x] Weibull defective-subpopulation (DS), zero-inflated (ZI), and combined DSZI MLE fits. Zero-time failures retained; incompatible candidates excluded. Population quantiles show zero / finite / not reached; censored counts, all eight plot views, project snapshots, and reports supported. Parameter intervals only where estimated.
- [ ] Fit_Everything, candidate exclusions, and supported ranking criteria. Upstream excludes ZI and DSZI from Fit_Everything; those require explicit fitting.
- [x] Least-squares fitting and rank regression on X/Y where supported; actual RRX/RRY/NLLS method recorded in saved results and reports.
- [x] Optimizer choice, including trying all optimizers; fixed Weibull 2P shape and Normal/Lognormal 2P sigma. Native grouped Weibull uses expanded counts for try-all.
- [x] User-selected life percentiles (up to 20), custom confidence levels (0.01%–99.99%), and fitted time-versus-reliability confidence orientation where supported. Persisted settings, quantile tables, and matching horizontal/vertical bands in interactive exports and reports; old results reopen without refitting.

### 2. Plots and diagnostics

- [x] Survival curves, observed points, fitted reliability CI, optional Kaplan–Meier overlays.
- [x] Density (PDF), cumulative failure probability (CDF), hazard (HF), and cumulative hazard (CHF) views.
- [x] Weibull probability scale with censor-adjusted failure ranks, fitted bands, and optional model comparison (custom Plotly implementation).
- [x] Distribution-specific probability plots for all eight base families and standard shifted variants; selected-family censor-adjusted ranks, optional reliability CI, Gamma/Beta shape-dependent scales, threshold-adjusted time. Exponential supports both native and existing Weibull scales.
- [x] Q–Q and P–P comparisons between models and between a fitted model and empirical data (censor-adjusted ranks); autosaved references and matching report plots. Alternate empirical estimators remain under nonparametric analysis.
- [x] Censor-aware KM failure-mass histograms with configurable bins, unresolved-tail annotation, separate censor rug, fitted PDF comparisons, CSV/export/report support.
- [x] Right-censored likelihood surfaces for standard two-parameter families; fixed-threshold slices for shifted models; one-dimensional Exponential/fixed-shape curves. Relative log-likelihood drops, not profile confidence regions.
- [x] Refitted parametric-bootstrap KS and Pearson goodness-of-fit tests for eight unshifted standard families: uncensored or explicitly confirmed common-fixed-end censoring; fixed shape/spread honored; seeded simulations, p-value resolution/Monte Carlo SE, persisted results. Mixed censoring, shifted/compound/adjusted families and non-MLE calibration remain unavailable.
- [x] Fitted confidence orientation: time or reliability, where supported. Kaplan–Meier bounds remain on reliability.
- [ ] Additional plot scales and fitted-curve visibility controls where meaningful.

Plotly hover/zoom currently provides an interaction equivalent to part of the library's Matplotlib crosshairs tool; the native crosshairs function itself is not used.

### 3. Nonparametric analysis

- [x] Kaplan–Meier survival, CDF, and CHF estimates and intervals as chart overlays.
- [ ] Dedicated Kaplan–Meier results table and standalone views.
- [ ] Nelson–Aalen estimator, results, confidence bounds, and supported views.
- [ ] RankAdjustment estimator, results, confidence bounds, and supported views.

### 4. Accelerated life testing

- [x] Unified ALT workspace, one-stress mode: all 12 Weibull/Lognormal/Normal/Exponential lifetime combinations with Exponential/Eyring/Power stress relationships. MLE, candidate selection, try-all/default or individual optimizer, BIC/AICc/log likelihood, excluded-fit messages.
- [x] Failure/right-censored time–stress pairs, exact counts, CSV mapping, pasted table, editor, and reproducible temperature example. Stress type/unit selectors for temperature, humidity, voltage, current, power, pressure, force/load, mechanical stress, and custom labels; unit changes convert the data and use condition. Celsius/Fahrenheit calculations use Kelvin; other fits retain their selected stress units. Censored-only stress levels rejected explicitly due to upstream group alignment limitations.
- [x] Use-condition survival, B10, median, mean life, custom life percentiles, and characteristic-life acceleration factors. Use condition and target changes predict without refitting.
- [x] Parameter intervals and app-calculated pointwise prediction intervals using the full observed-information covariance and delta method. Unavailable intervals for singular/non-positive-definite information; mean life currently a point estimate.
- [x] Median-life-versus-stress, survival-by-stress, and shared Weibull probability-scale plots, actual observations, optional group-specific Kaplan–Meier/CI, per-stress parameter-change diagnostics, saved snapshots, portable projects, interactive exports, and mixed Life data/ALT reports.
- [x] All 12 dual-stress combinations with Dual Exponential, Power Exponential, and Dual Power relationships. Separate stress units/names, paired data import/editor/counts, full-covariance use-condition intervals, model-specific identifiability checks, convex-hull extrapolation detection, median-life heatmap, per-pair curves/observations/KM, portable snapshots, and reports.
- [ ] Distribution-specific ALT probability scales beyond the shared Weibull scale.
- [ ] Fit_Everything_ALT and additional ranking criteria. Current candidate selector runs individual fitters directly, preserving each complete result and covariance.

### 5. Test planning and statistical comparison

- [x] One-sided exact binomial reliability lower bounds for completed fixed-sample pass/fail tests; target demonstration decision, all-pass/all-fail endpoints.
- [ ] Two-sided one-sample success-proportion intervals.
- [ ] Two-proportion hypothesis testing.
- [x] Fixed-sample reliability demonstration planning with zero or nonzero allowed failures, sample-size alternatives, operating-characteristic curve, mission/acceptance specification, saved plans and mixed reports.
- [x] Zero-failure Weibull duration/sample-size planning using assumed shape or pinned saved Weibull/Weibull ALT fits, including dual stress, units-versus-duration comparison, extrapolation notices, portable source provenance, and reports. Confidence is conditional on fixed shape and acceleration; estimation uncertainty is excluded.
- [x] Bernoulli sequential sampling (Wald SPRT): good/bad reliability and nominal error-risk inputs, ordered outcomes, accept/continue/reject boundaries, first-crossing decisions, locked plan settings, audit history, saved results, and reports. No truncated, group-sequential, or sequential MTBF design.
- [x] Constant-rate MTBF/MTTF test planner: solve for mean-life lower bound, total operating exposure, failures, or confidence; one-sided bounds/two-sided intervals and exposure-/failure-terminated tests. Includes failure-count search guards, zero-failure limits, point estimates, snapshots, and mixed reports.
- [ ] Test duration planning with producer/consumer risk inputs.
- [ ] Link to goodness-of-fit tests and likelihood plots in the diagnostics workspace.

### 6. Repairable systems and maintenance

- [x] Crow–AMSAA common-process NHPP MLE with differing system observation ends, trend β intervals, mean cumulative failures, failure intensity, and latest instantaneous MTBF. Saved snapshots, exports, and reports.
- [x] Single-history Duane regression, common-fixed-end bias-corrected Crow–AMSAA with conditional shape bounds, and instantaneous/cumulative MTBF target projections. No joint fitted curve CI for Duane or the bias correction.
- [x] Fixed-end Laplace trend tests per system and pooled, HPP rates with exact central Poisson bounds, selected NHPP intensity, observed interarrival gaps/censored tails, and instantaneous/cumulative MTBF charts. Explicit observation ends; failure-terminated estimation remains outside this workflow.
- [x] Nonparametric MCF with optional approximate two-sided pointwise intervals, observed failure-age points, system IDs, and explicit observation ends. Zero-failure systems retained; single-system empirical intervals unavailable.
- [x] Power-law mean cumulative failures and intervals via full-history NHPP MLE, including trend interpretation.
- [x] Power-law nonlinear least squares to empirical MCF, matching upstream `MCF_parametric` objective; approximate regression covariance intervals explicitly acknowledge correlated MCF points.
- [x] Weibull 2P age-replacement optimization with perfect restoration: manual/pinned Life Data parameters, preventive/corrective costs, current/optimal/run-to-failure comparison, stable continuous optimum, no-finite-optimum cases, cost curves, cycle probabilities, autosave, separate history/maintenance drafts, portable snapshots and PDF/HTML reports. Fixed parameters; no cost/fit uncertainty.
- [x] Periodic scheduled renewal with intervening minimal repairs: manual/pinned NHPP parameters, independent policy inputs, explicit per-repair/scheduled costs, analytic optimum, unbounded/no-finite-optimum cases, savings vs current schedule, snapshots and reports. Cost labels follow the event paid for (the library q=1 parameter names reverse these roles).
- [ ] General imperfect restoration, block replacement with perfect corrective repairs, calendar availability, and constrained fleet schedules.

- [x] Repairable fit diagnostics: per-system observed/fitted counts and Pearson residuals, count-residual curves, conditional event-time P–P, and rescaled gaps with separate censored tails. All/single-system scope, tied-age and sparse-history notices, saved chart settings, diagnostic CSVs and PDF/HTML reports; descriptive only, no uncalibrated p-values.

### 7. Distribution explorer and simulation

- [x] Distribution Explorer: direct parameter entry for all eight standard families and supported shifted variants (13 models); two-scenario comparison and pinned parameter copies from saved standard Life Data fits. Autosave, snapshots, portable projects, exports, and reports.
- [ ] General mixture and competing-risk distribution construction, beyond Weibull-only fitting.
- [ ] General DSZI distribution construction for supported component distributions.
- [x] PDF/CDF/SF/HF/CHF plots and two-scenario overlays for standard distributions. No fitted confidence bands in this parameter-driven workspace.
- [x] User-specified failure percentiles, survival at a target, conditional mean remaining life, mean, standard deviation, and median. Infinite and numerically unavailable estimates identified.
- [ ] Dedicated inverse-survival input and further distribution statistics.
- [x] Independent random samples with local seed control, CSV export, immutable saved samples, and transfer into a new Life Data analysis with synthetic provenance.
- [ ] Similar-distribution search and comparison.
- [x] Fixed-time right censoring of simulated lifetimes; explicit failure/censor labels and counts.
- [ ] Synthetic ALT data.

Directly specified parameters do not automatically have fitted-parameter uncertainty. Do not show fitted confidence bands unless that uncertainty is available.

### 8. Stress–strength

- [x] Independent stress–strength interference for arbitrary pairs of the 13 standard distributions, using adaptive probability-scale integration with cross-checks and explicit rare-event numerical resolution.
- [ ] Stress–strength inputs using compound mixture/competing-risk or DSZI distributions.
- [x] Exact independent Normal/Normal failure probability, with stable separate failure/survival tails.
- [x] Density-overlap and failure-contribution plots; failure probability, reliability, failures per million; two-design comparison; shared unit validation; pinned sources from standard Life Data fits and Explorer scenarios; autosave, snapshots, exports, and reports.

### 9. Physics of failure

- [x] S–N fatigue diagrams: editable/imported failures and visible runouts, fitted semi-log (library convention) or Basquin curves, specified material curves, optional pointwise mean CI, explicit endurance limit, inverse life/stress queries, and two-design/load-factor comparisons. Runouts are excluded from OLS; censored regression and automatic endurance estimation are not implemented.
- [ ] Stress–strain/life parameter estimation from data.
- [x] Strain–life diagrams from specified properties: Coffin–Manson–Basquin, Morrow, modified Morrow and SWT; strain/stress amplitude inputs, cyclic Ramberg–Osgood conversion and amplitude diagram, elastic/plastic contributions, two-material comparisons, independent S–N/strain-life saved modes, snapshots and reports. Fixed properties only; no fitted CI.
- [ ] Full stress–strain hysteresis diagrams (the cyclic amplitude relationship is implemented).
- [x] Palmgren–Miner cumulative damage: repeating stress-amplitude/cycle spectrum, per-block n/N, total damage, repetitions/cycles to D = 1, design comparison, autosaved JSON snapshots, CSV/ZIP and PDF/HTML reports. Sequence effects and rainflow counting are not implemented.
- [x] Crack growth for unnotched thin plates with through-thickness edge/centre cracks: updated-geometry Paris integration, optional simplified comparison, target/fracture/geometry-limit endpoints, A/B designs, three charts, history CSV, autosave, snapshots and reports. R = 0 only; bounds a/W ≤ 0.5. Matches library equations with bounded quadrature rather than its one-cycle Euler loop.
- [ ] Fracture-mechanics crack initiation, notched crack growth, nonzero load ratios and other crack geometries.
- [ ] Creep rupture curves and creep failure-time estimation.
- [x] Mechanism models: named Arrhenius, Hallberg–Peck and Black equations with specified coefficients, AF, equivalent use exposure, required test exposure and optional reference-life projection; physical units, A/B comparisons, saved results and reports. Linked fitting uses existing ALT likelihoods and exposes physical coefficients with transformed confidence bounds.
- [x] Thermal Coffin–Manson and Norris–Landzberg specified-coefficient acceleration: min/max temperatures, frequency, explicit cycle-vs-time AF, cycle exposure/reference-life projection, A/B range/frequency charts, saved state, exports and reports. Thermal coefficient fitting is available below.
- [x] Generalized Eyring specified-coefficient forms: temperature only, temperature plus power/exponential stress, optional temperature–stress interaction, signed coefficients and explicit stress normalization. Physical unit conversion, independent stress/form input banks, A/B charts, exposure/reference-life projections, autosave, snapshots, exports and reports.
- [x] In-workspace Arrhenius, Hallberg–Peck, Black and generalized Eyring coefficient fitting: censored/count Weibull MLE, all Eyring forms and optional interaction, physical coefficient/life/AF intervals, observed failures/runouts, canonical unit storage, independent A/B/model/form banks, stale-fit checks, mission integration, autosave, snapshots, archives and reports.
- [ ] Multiple additional non-thermal stresses in generalized Eyring.
- [x] Thermal Coffin–Manson and Norris–Landzberg Weibull MLE from failures/runouts/counts: identifiable design validation, observed-information coefficient/life/AF intervals, A/B actual-observation diagnostics, explicit stale/refit controls, fitted characteristic-life mission integration, canonical temperature data, snapshots, archives, CSV/ZIP and PDF/HTML reports. Common Weibull shape; the Mission Profiles workspace propagates fitted parameter uncertainty through cumulative exposure.
- [x] Separate Mission Profiles workspace: reusable versioned project assets; pinned Life Data, one/two-stress ALT, repairable and mechanism model sources; ordered duration/duty/stress blocks, physical unit conversion and partial final repetitions; time-varying survival with pointwise fitted CI, expected cumulative failures, or deterministic damage/exposure according to source; original fitted views retained; full-protocol binomial test-plan handoff; autosave, snapshots, profile CSV, offline chart ZIP, project archives and PDF/HTML reports. See [calculation contract](MISSION_PROFILES.md).
- [x] Legacy mechanism mission profiles (saved snapshots retained; selected design profiles copy into Mission Profiles): ordered per-design blocks for all six mechanisms, canonical temperature/stress storage, unit-safe editing, equivalent exposure, optional linear damage/reference-life estimates, exact partial-block threshold crossing, thermal elapsed hours, contribution charts, CSV/ZIP, autosave, immutable snapshots, archive restoration and PDF/HTML reports. One mechanism per profile; no mixed time/cycle damage, recovery or rainflow counting.

### 10. Data tools and examples

- [x] App CSV import/export, paste, editing, and custom example.
- [ ] Excel import/export.
- [ ] All six conversions between FR, FNRN, and XCN formats, plus their three Excel importers. FR = failure/right-censored lists; FNRN = those lists with counts; XCN = time, censor code, count.
- [ ] Explicit input/output status-code mapping and grouped-count handling.
- [ ] All 17 upstream datasets: six general lifetime/growth datasets, two MCF datasets, and nine ALT datasets.

## Implementation constraints uncovered

1. **Numeric status codes differ.** This app uses 1 = failure and 0 = censored. The upstream XCN Excel converter defaults to 0 = failure and 1 = censored. Future importers must explicitly map codes; never infer that the conventions match. Existing CSV behavior should remain stable.
2. **Validation must depend on the analysis.** Life-data validation accepts zero-time failures and requires two distinct positive failure times; its three-failure rule cannot be reused universally. Zero-inflated fits need zero-time failures; zero-failure test planning needs no observed failures; Beta has bounded support; direct Normal/Gumbel distributions have different domains.
3. **Data structures differ.** ALT has separate validated single- and dual-stress observation contracts; MCF needs system IDs and observation end times; growth models use cumulative times rather than automatically treating them as interarrival times. PoF requires material/stress inputs. Each needs its own input contract.
4. **Uncertainty support differs by function.** Do not assume all distributions, composite models, or all five curve types support the same confidence intervals. Pointwise and simultaneous bands must not be conflated.
5. **Scores and hypothesis tests differ.** Showing AD, BIC, and AICc does not implement a formal goodness-of-fit test or establish engineering suitability.
6. **Some library helpers are implementation infrastructure.** Numerical optimizers, CI extraction, plotting transforms, array handling, and formatting are inventoried under Utils, but do not each need a user-facing page.
7. **Scope boundary:** this audit does not establish support for arbitrary left/interval censoring, recurrent-event regression, arbitrary repair models, or arbitrary stress histories. Do not promise them simply because the package covers reliability analysis.

## App-level additions, distinct from upstream coverage

Project save/reopen, multiple datasets, named analyses, committed-edit autosave, recoverable history, portable ZIP import/export, and saved PDF/HTML reports are now implemented. These are application features distinct from upstream coverage. Batch runs and custom report templates remain future work. Dataset settings support explicit, previewed unit correction or conversion for the supported Life Data/ALT time and stress quantities; other workspace unit conventions are documented separately in the README.

## Interface organization

Use a workspace selector and concise controls. Keep analysis-specific inputs within each workspace. Put optional fitting controls in an advanced panel and explanations in tooltips. Preserve the requested defaults: data points and fitted CI on, Kaplan–Meier and its CI independently off. Do not add a narrative dashboard or a page for each low-level function.

## API-by-API coverage

The following inventory maps every top-level definition in the installed package to a coverage status. **Partial** means only the subset described above is available. **Equivalent** means the app provides a related Plotly interaction without calling that native plotting function. **Infrastructure** means the helper is covered by the implementation inventory, not a proposed standalone workspace.

### ALT_fitters (25)

| API | Current coverage |
|---|---|
| `Fit_Everything_ALT` | Missing |
| `Fit_Weibull_Exponential` | Implemented: ALT workspace, one-stress mode, censored/count inputs, MLE, prediction uncertainty, saved results and reports |
| `Fit_Weibull_Eyring` | Implemented: ALT workspace, one-stress mode, censored/count inputs, MLE, prediction uncertainty, saved results and reports |
| `Fit_Weibull_Power` | Implemented: ALT workspace, one-stress mode, censored/count inputs, MLE, prediction uncertainty, saved results and reports |
| `Fit_Weibull_Dual_Exponential` | Implemented: ALT workspace, two-stress mode, censored/count inputs, MLE, heatmap, prediction uncertainty, saved results and reports |
| `Fit_Weibull_Power_Exponential` | Implemented: ALT workspace, two-stress mode, censored/count inputs, MLE, heatmap, prediction uncertainty, saved results and reports |
| `Fit_Weibull_Dual_Power` | Implemented: ALT workspace, two-stress mode, censored/count inputs, MLE, heatmap, prediction uncertainty, saved results and reports |
| `Fit_Lognormal_Exponential` | Implemented: ALT workspace, one-stress mode, censored/count inputs, MLE, prediction uncertainty, saved results and reports |
| `Fit_Lognormal_Eyring` | Implemented: ALT workspace, one-stress mode, censored/count inputs, MLE, prediction uncertainty, saved results and reports |
| `Fit_Lognormal_Power` | Implemented: ALT workspace, one-stress mode, censored/count inputs, MLE, prediction uncertainty, saved results and reports |
| `Fit_Lognormal_Dual_Exponential` | Implemented: ALT workspace, two-stress mode, censored/count inputs, MLE, heatmap, prediction uncertainty, saved results and reports |
| `Fit_Lognormal_Power_Exponential` | Implemented: ALT workspace, two-stress mode, censored/count inputs, MLE, heatmap, prediction uncertainty, saved results and reports |
| `Fit_Lognormal_Dual_Power` | Implemented: ALT workspace, two-stress mode, censored/count inputs, MLE, heatmap, prediction uncertainty, saved results and reports |
| `Fit_Normal_Exponential` | Implemented: ALT workspace, one-stress mode, censored/count inputs, MLE, prediction uncertainty, saved results and reports |
| `Fit_Normal_Eyring` | Implemented: ALT workspace, one-stress mode, censored/count inputs, MLE, prediction uncertainty, saved results and reports |
| `Fit_Normal_Power` | Implemented: ALT workspace, one-stress mode, censored/count inputs, MLE, prediction uncertainty, saved results and reports |
| `Fit_Normal_Dual_Exponential` | Implemented: ALT workspace, two-stress mode, censored/count inputs, MLE, heatmap, prediction uncertainty, saved results and reports |
| `Fit_Normal_Power_Exponential` | Implemented: ALT workspace, two-stress mode, censored/count inputs, MLE, heatmap, prediction uncertainty, saved results and reports |
| `Fit_Normal_Dual_Power` | Implemented: ALT workspace, two-stress mode, censored/count inputs, MLE, heatmap, prediction uncertainty, saved results and reports |
| `Fit_Exponential_Exponential` | Implemented: ALT workspace, one-stress mode, censored/count inputs, MLE, prediction uncertainty, saved results and reports |
| `Fit_Exponential_Eyring` | Implemented: ALT workspace, one-stress mode, censored/count inputs, MLE, prediction uncertainty, saved results and reports |
| `Fit_Exponential_Power` | Implemented: ALT workspace, one-stress mode, censored/count inputs, MLE, prediction uncertainty, saved results and reports |
| `Fit_Exponential_Dual_Exponential` | Implemented: ALT workspace, two-stress mode, censored/count inputs, MLE, heatmap, prediction uncertainty, saved results and reports |
| `Fit_Exponential_Power_Exponential` | Implemented: ALT workspace, two-stress mode, censored/count inputs, MLE, heatmap, prediction uncertainty, saved results and reports |
| `Fit_Exponential_Dual_Power` | Implemented: ALT workspace, two-stress mode, censored/count inputs, MLE, heatmap, prediction uncertainty, saved results and reports |

### Convert_data (9)

| API | Current coverage |
|---|---|
| `xlsx_to_XCN` | Missing |
| `xlsx_to_FR` | Missing |
| `xlsx_to_FNRN` | Missing |
| `XCN_to_FNRN` | Missing |
| `XCN_to_FR` | Missing |
| `FR_to_XCN` | Missing |
| `FNRN_to_XCN` | Missing |
| `FR_to_FNRN` | Missing |
| `FNRN_to_FR` | Missing |

### Datasets (17)

| API | Current coverage |
|---|---|
| `automotive` | Missing |
| `mileage` | Missing |
| `system_growth` | Missing |
| `defective_sample` | Missing |
| `mixture` | Missing |
| `electronics` | Missing |
| `MCF_1` | Missing |
| `MCF_2` | Missing |
| `ALT_temperature` | Missing |
| `ALT_temperature2` | Missing |
| `ALT_temperature3` | Missing |
| `ALT_temperature4` | Missing |
| `ALT_load` | Missing |
| `ALT_load2` | Missing |
| `ALT_temperature_voltage` | Missing |
| `ALT_temperature_voltage2` | Missing |
| `ALT_temperature_humidity` | Missing |

### Distributions (11)

| API | Current coverage |
|---|---|
| `Weibull_Distribution` | Partial |
| `Normal_Distribution` | Missing |
| `Lognormal_Distribution` | Partial |
| `Exponential_Distribution` | Partial |
| `Gamma_Distribution` | Partial |
| `Beta_Distribution` | Missing |
| `Loglogistic_Distribution` | Missing |
| `Gumbel_Distribution` | Missing |
| `Competing_Risks_Model` | Partial: fitted two-Weibull competing risks; arbitrary component builder remains |
| `Mixture_Model` | Partial: fitted two-Weibull mixtures; arbitrary component builder remains |
| `DSZI_Model` | Partial: fitted Weibull DS/ZI/DSZI, exact population probabilities and quantiles; general distribution builder remains |

### Fitters (20)

| API | Current coverage |
|---|---|
| `Fit_Everything` | Missing |
| `Fit_Weibull_2P` | Partial |
| `Fit_Weibull_2P_grouped` | Partial (MLE, default TNC, count validation, saved results and reports; no fitting-option controls) |
| `Fit_Weibull_3P` | Partial (MLE, default optimizer, saved results and reports) |
| `Fit_Weibull_Mixture` | Implemented: MLE, optimizer selection, parameter intervals, counted/censored inputs |
| `Fit_Weibull_CR` | Implemented: MLE, optimizer selection, parameter intervals, counted/censored inputs |
| `Fit_Weibull_DSZI` | Implemented: MLE, optimizer, censored/count data, parameter intervals where estimated |
| `Fit_Weibull_DS` | Implemented: MLE, optimizer, censored/count data, parameter intervals where estimated |
| `Fit_Weibull_ZI` | Implemented: MLE, optimizer, censored/count data, parameter intervals where estimated |
| `Fit_Exponential_1P` | Partial |
| `Fit_Exponential_2P` | Partial (MLE, default optimizer, saved results and reports) |
| `Fit_Normal_2P` | Partial (MLE, default optimizer, saved results and reports) |
| `Fit_Gumbel_2P` | Partial (MLE, default optimizer, saved results and reports) |
| `Fit_Lognormal_2P` | Partial |
| `Fit_Lognormal_3P` | Partial (MLE, default optimizer, saved results and reports) |
| `Fit_Gamma_2P` | Partial |
| `Fit_Gamma_3P` | Partial (MLE, default optimizer, saved results and reports) |
| `Fit_Beta_2P` | Partial (MLE, default optimizer, saved results and reports) |
| `Fit_Loglogistic_2P` | Partial (MLE, default optimizer, saved results and reports) |
| `Fit_Loglogistic_3P` | Partial (MLE, default optimizer, saved results and reports) |

### Nonparametric (3)

| API | Current coverage |
|---|---|
| `KaplanMeier` | Partial |
| `NelsonAalen` | Missing |
| `RankAdjustment` | Missing |

### Other_functions (8)

| API | Current coverage |
|---|---|
| `stress_strength` | Equivalent standard-distribution workflow implemented with adaptive probability-domain integration rather than the upstream fixed-grid trapezoid calculation. Compound distributions not exposed. |
| `stress_strength_normal` | Exact independent-Normal formula implemented and verified against this API. |
| `similar_distributions` | Missing |
| `histogram` | Censor-aware equivalent using KM mass, tail retained |
| `make_right_censored_data` | Missing |
| `make_ALT_data` | Missing |
| `crosshairs` | Equivalent (custom Plotly implementation) |
| `distribution_explorer` | Missing |

### PoF (10)

| API | Current coverage |
|---|---|
| `SN_diagram` | Implemented: fitted/specified S–N curves and reports |
| `stress_strain_life_parameters_from_data` | Missing |
| `stress_strain_diagram` | Missing |
| `strain_life_diagram` | Implemented: specified properties, correction methods, comparison and reports |
| `palmgren_miner_linear_damage` | Implemented: S–N load spectra and deterministic Miner damage |
| `fracture_mechanics_crack_initiation` | Missing |
| `fracture_mechanics_crack_growth` | Partial: unnotched edge/centre equations, bounded integration, comparisons and reports; notches excluded |
| `creep_rupture_curves` | Missing |
| `creep_failure_time` | Missing |
| `acceleration_factor` | Partial: forward Arrhenius AF in Mechanism models; inverse Ea/test-temperature solves not yet included |

### Probability_plotting (15)

| API | Current coverage |
|---|---|
| `plotting_positions` | Used for observed points; no plotting-position settings |
| `Weibull_probability_plot` | Equivalent (custom Plotly Weibull axes, fitted curves and pointwise time/reliability bands) |
| `Loglogistic_probability_plot` | Equivalent selected-family Plotly probability scale |
| `Exponential_probability_plot_Weibull_Scale` | Equivalent (Exponential fitted curve on shared Weibull axes) |
| `Gumbel_probability_plot` | Equivalent selected-family Plotly probability scale |
| `Normal_probability_plot` | Equivalent selected-family Plotly probability scale |
| `Lognormal_probability_plot` | Equivalent selected-family Plotly probability scale |
| `Beta_probability_plot` | Equivalent selected-family Plotly probability scale |
| `Gamma_probability_plot` | Equivalent selected-family Plotly probability scale |
| `Exponential_probability_plot` | Equivalent selected-family Plotly probability scale |
| `PP_plot_parametric` | Equivalent (custom Plotly, central 0.001–0.999 quantiles) |
| `QQ_plot_parametric` | Equivalent (custom Plotly, central 0.001–0.999 quantiles) |
| `PP_plot_semiparametric` | Partial: censor-adjusted ranks; KM/NA estimator selection remains |
| `QQ_plot_semiparametric` | Partial: censor-adjusted ranks; KM/NA estimator selection remains |
| `plot_points` | Equivalent (custom Plotly implementation) |

### Reliability_testing (9)

| API | Current coverage |
|---|---|
| `one_sample_proportion` | Partial equivalent: exact one-sided lower bound and target demonstration in Test planning; two-sided intervals remain |
| `two_proportion_test` | Missing |
| `sample_size_no_failures` | Covered: one full mission and Weibull lifetime/shape exposure adjustment; also solves duration, links saved Weibull/ALT models, and adds exact binomial integer search for nonzero allowed failures at one full mission |
| `sequential_sampling_chart` | Covered: Wald pass/fail boundaries and integer tables, ordered trajectory, first-crossing decision, full export and reporting; nominal risks explicitly distinguished from confidence intervals |
| `reliability_test_planner` | Covered: chi-square MTBF/MTTF solver for all four variables, stopping rules, and interval conventions; bounded integer search also supports failure-terminated plans without starting at zero degrees of freedom |
| `reliability_test_duration` | Missing |
| `chi2test` | Refitted-bootstrap Pearson counterpart with supported censoring designs |
| `KStest` | Refitted-bootstrap KS counterpart with supported censoring designs |
| `likelihood_plot` | Relative-likelihood slices/curves; no confidence-region claim |

### Repairable_systems (5)

| API | Current coverage |
|---|---|
| `reliability_growth` | Crow–AMSAA workflow implemented with custom ordinary MLE supporting multiple observation ends. Native fitter, Duane, and target-time solver not exposed. |
| `optimal_replacement_time` | Partial: q=0 age replacement via continuous renewal-cost optimization, saved Weibull fits, no-finite-optimum handling, cost comparison and reports. q=1 not exposed. |
| `ROCOF` | Missing |
| `MCF_nonparametric` | Implemented; central confidence converted to the API’s one-sided CI argument. |
| `MCF_parametric` | Not exposed; the app fits a power-law MCF using full-history NHPP MLE instead of this least-squares API. |

### Utils (36)

| API | Current coverage |
|---|---|
| `round_and_string` | Infrastructure |
| `transform_spaced` | Infrastructure |
| `axes_transforms` | Infrastructure |
| `get_axes_limits` | Infrastructure |
| `restore_axes_limits` | Infrastructure |
| `generate_X_array` | Infrastructure |
| `no_reverse` | Infrastructure |
| `zeroise_below_gamma` | Infrastructure |
| `xy_transform` | Infrastructure |
| `probability_plot_xylims` | Infrastructure |
| `probability_plot_xyticks` | Infrastructure |
| `anderson_darling` | Infrastructure |
| `colorprint` | Infrastructure |
| `fitters_input_checking` | Infrastructure |
| `ALT_fitters_input_checking` | Infrastructure |
| `validate_CI_params` | Infrastructure |
| `clean_CI_arrays` | Infrastructure |
| `fill_no_autoscale` | Infrastructure |
| `line_no_autoscale` | Infrastructure |
| `distribution_confidence_intervals` | Infrastructure |
| `linear_regression` | Infrastructure |
| `least_squares` | Infrastructure |
| `ALT_least_squares` | Infrastructure |
| `LS_optimization` | Infrastructure |
| `MLE_optimization` | Infrastructure |
| `ALT_MLE_optimization` | Infrastructure |
| `write_df_to_xlsx` | Infrastructure |
| `removeNaNs` | Infrastructure |
| `make_fitted_dist_params_for_ALT_probplots` | Infrastructure |
| `ALT_prob_plot` | Infrastructure |
| `life_stress_plot` | Infrastructure |
| `xy_downsample` | Infrastructure |
| `distributions_input_checking` | Infrastructure |
| `extract_CI` | Infrastructure |
| `unpack_single_arrays` | Infrastructure |
| `reshow_figure` | Infrastructure |

Custom uncertainty controls use the upstream [confidence-bound definitions and calculations](https://reliability.readthedocs.io/en/latest/How%20are%20the%20confidence%20intervals%20calculated.html). Life table percentiles are failed fractions; UI entries use percentages. Chart orientation does not change parameter intervals, life-table time intervals, or Kaplan–Meier reliability intervals.

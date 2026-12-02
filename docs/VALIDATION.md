# Engineering validation register

This register describes independent numerical evidence, its precision and its limits. It is not engineering approval of a method for a particular product. Engineering review by the deploying organization remains pending for every entry. Run the numerical cases with `uv run --locked pytest -m validation`; the full quality test command also runs them.

## Independent cases

| ID | Calculation and evidence | Inputs and expected behavior | Numerical tolerance | Automated test |
| --- | --- | --- | --- | --- |
| BIN-01 | Fixed-sample binomial demonstration; [NIST binomial mass and cumulative formulas](https://www.itl.nist.gov/div898/handbook/eda/section3/eda366i.htm) | Zero failures and 1–5 allowed failures; enumerate the smallest acceptable sample using exact rational probabilities. Include an exact boundary: R=0.5, confidence=247/256, one failure gives n=8. | Sample counts must agree exactly. Reliability-bound tail residual: relative 2e-10, absolute 1e-15. | `test_numerical_validation.py`, `test_planning_references.py` |
| MEAN-01 | Constant-rate mean-life bounds; [NIST HPP/exponential inference](https://www.itl.nist.gov/div898/handbook/apr/section4/apr451.htm) | 10,000 operating hours, 1/4/10 failures, 90% confidence; fixed exposure and fixed failure count, one- and two-sided bounds. Independently invert finite Poisson sums. Check required exposure at a 1,000-hour lower-bound target. | Relative 2e-12 against the independent sum. Published 95% factors: absolute 1e-4 in the dimensionless factor, reflecting the source's displayed precision. | `test_planning_references.py` |
| SEQ-01 | Bernoulli sequential testing; [NIST sequential sampling](https://www.itl.nist.gov/div898/handbook/pmc/section2/pmc26.htm) | Good/bad reliability 0.99/0.90, false-reject/false-accept targets 0.05/0.10. Enumerate every possible failure count through 109 units with exact likelihood ratios. Check accept, reject, continue, and exclusion of outcomes after the first crossing. | Integer decisions and stopping positions agree exactly. No rounded boundary-line coefficients are used by the oracle. | `test_planning_references.py` |
| ALT-01 | Censored exponential ALT MLE; independently derived from [NIST's exponential likelihood](https://www.itl.nist.gov/div898/handbook/apr/section4/apr412.htm) and [joint stress-cell likelihood](https://www.itl.nist.gov/div898/handbook/apr/section4/apr422.htm) | Two stress levels, 300/400 K; exact group mean-life MLEs of 100/50 hours. Fit both exponential and power stress relationships, predict at 350 K, and check B1/B10/B50/B99 point estimates and delta-method intervals. Repeat with grouped/expanded counts and time scaling 1e-6/1/1e6. | Relative 1e-5 for fitted coefficients and rates; 2e-5 for quantile points/bounds, allowing optimizer and Hessian precision. | `test_alt_references.py` |
| LIFE-01 | Right-censored Weibull and Lognormal fits; [NIST life-data example](https://www.itl.nist.gov/div898/handbook/apr/section4/apr413.htm) and independently solved Lognormal score equations | Ten failures and ten censored units. Source rounding, grouping, time scaling, fixed sigma and uncertainty propagation are checked. The HTML and linked R inputs differ; the test explicitly uses the HTML data. | Per-value tolerances documented in the test; source rounding is distinguished from optimizer precision. | `test_published_life_references.py` |
| SYS-01 | Independent component-state enumeration | Generated K-of-N systems with 1–6 components. Sum probabilities over all functioning states and compare system survival; density must be nonnegative. | Relative/absolute 1e-12 for probability. | `test_numerical_validation.py` |
| UNIT-01 | Defined physical-unit conversions | Celsius/Kelvin/Fahrenheit, force and current-density reference values; generated round-trip properties in the core tests. | Relative/absolute 1e-12 for reference values. | `test_numerical_validation.py`, `tests/core` |

These tolerances describe numerical agreement, not measurement uncertainty or the adequacy of a statistical model. Expected values are not calculated by the implementation under test or by another call to its upstream fitter.

## Oracle derivations and source discrepancies

For BIN-01, the chance of passing with at most c failures in n independent units is `sum(comb(n,k) * (1-R)^k * R^(n-k), k=0..c)`. The test uses exact fractions and linear enumeration, independently of the application's SciPy functions and binary search. The reliability lower bound must invert that sum at `1-confidence`. The all-failed lower bound is zero.

For MEAN-01, let `Q_c(x) = exp(-x) * sum(x^k/k!, k=0..c)`. At fixed exposure T, the lower mean solves `Q_r(T/mean)=tail`. Stopping at the rth failure instead uses `Q_(r-1)`, the survival probability of its waiting time. A two-sided upper mean solves `Q_(r-1)(T/mean)=1-tail`; its lower tail is half the total error probability. The oracle uses elementary arithmetic and bisection, not chi-square/gamma distribution routines. Published factors use four decimals, and the one-failure upper factor is truncated (39.4978 versus approximately 39.4978902); allowing one displayed decimal unit does not relax the independent 2e-12 checks. Model applicability, censoring and the predeclared stopping rule still require engineering review.

For SEQ-01, multiply the bad-versus-good likelihood ratio by 10 for a failure and 10/11 for a pass. Accept at or below 2/19 and reject at or above 18. Exact fractions avoid the application's logarithms and integer rounding. NIST's extended table lists rejection counts 3/4/5 at n=49/74/100; the unrounded likelihood ratios require 4/5/6. The tests retain matching published entries and independently verify every count, including those three discrepancies. They do not change the app to match inconsistent table entries. Wald risk targets remain nominal because discrete boundary overshoot affects achieved error rates.

For ALT-01, the synthetic observations at 300 K are failures at 30 and 70 hours and censoring at 100 hours, each with Count=2. At 400 K the times are halved. Exposure divided by failures gives 400/4=100 and 200/4=50 hours. With two coefficients and two stress cells, the joint likelihood reaches both group maxima exactly. For `life=b*exp(a/S)`, `a=1200*ln(2)` and `b=6.25 hours`. The power model coefficients follow from interpolating log life against log stress. At each maximum, observed information for log mean equals four failures. The variance of interpolated log life is therefore `(w^2+(1-w)^2)/4`, where w is the interpolation weight in inverse temperature or log stress. Exponential quantiles and log-scale delta bounds then have an independent closed-form reference. This is an algebraic benchmark, not experimental evidence that either stress law describes a real product.

## Workflow evidence

### Fit interpretation and large synthetic regressions

`test_stress_fitting.py` recreates both 10,000-observation demo datasets from fixed seeds
in `stress_samples.py`. The clean case uses Weibull scale 5,000 hours, shape 1.8 and a
7,000-hour common stopping time (seed 20261004). Both recovered parameters must be
within 3% of the generating values, Weibull must lead the four standard candidates,
and the seeded bootstrap check must not flag a mismatch. The mixed case starts with
3,500 Weibull(900 hours, 3) and 6,500 Weibull(6,000 hours, 4) units, replaces 50 random
lifetimes with uniform 2–25-hour failures, then censors at 4,000 hours (seed 20261006).
The mixture must lead by more than 100 BIC units, recover the early scale within 10%
and early proportion within 0.03, and both single-Weibull bootstrap p-values must be
0.005 with 199 replicates and seed 20261006. These are deterministic regression cases,
not a power study, proof of general calibration, or a runtime guarantee. The late
population is incompletely observed; these tests do not assert its tail is validated.

`test_fit_quality.py` checks that a top-ranked model can still be flagged for mismatch,
Count weights are respected, extrapolated estimates are identified, unsupported or
stale tests cannot imply acceptance, and ambiguous Monte Carlo results are described
as near the review threshold in report summaries. The interactive page keeps metric
explanations in a collapsed expander rather than a generated summary block. KS is the primary diagnostic at a fixed 0.05 review
level; Pearson is a secondary check. Disagreement is reported rather than treating
either small p-value as a multiplicity-adjusted joint test. An approximate two-standard-
error neighbourhood identifies simulation uncertainty near 0.05; it is not a confidence
interval or an adaptive testing procedure. Existing report tests check the shared
interpretation in PDF and HTML without refitting or resimulating saved results.

### Metric selection rationale

Ranking and adequacy answer different questions. [R's AIC/BIC documentation](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/AIC.html)
requires comparable maximum-likelihood fits to the same data. The app retains BIC for
ordering, explains the complexity penalty, and reports when AICc favours another
candidate. Least-squares scores are not presented as a justified selection rule.

[NIST's Anderson–Darling guidance](https://www.itl.nist.gov/div898/handbook/eda/section3/eda35e.htm)
explains its greater tail sensitivity and distribution-specific calibration. A calibrated
AD or Cramér–von Mises extension is a useful future candidate, but the library's existing
corrected AD number is only a descriptive comparison here; no universal cutoff or
p-value is inferred from it. [SciPy's goodness-of-fit procedure](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.goodness_of_fit.html)
refits unknown parameters in every simulation and its built-in interface requires
uncensored observations. Our existing censored KS/Pearson path reproduces a confirmed
common fixed stopping time; it does not infer a censoring design from equal timestamps.
Mixtures and other censoring designs have no calibrated test in this interface.

For future prediction validation, [scikit-survival's evaluation guide](https://scikit-survival.readthedocs.io/en/stable/user_guide/evaluating-survival-models.html)
distinguishes concordance (risk ordering) from time-dependent Brier scores (probability
prediction). Held-out censored log likelihood and Brier scores are candidates for a
separate predictive-validation workflow, not additional in-sample pass marks. The
current single-population Life Data fit assigns the same survival curve to every unit,
so individual risk discrimination is not its purpose. Probability plots and engineering
judgment remain necessary; statistical discrepancy need not imply a practically
important prediction error, and an unflagged result is not proof of model truth.

`tests/browser/test_csv_report.py` uses an isolated project and a real browser to create a Life Data analysis, upload a CSV with nonstandard headers, map failure/censoring/count columns, reject an invalid replacement without changing stored observations, edit a cell in AgGrid, fit an exponential model, and download its analysis bundle. It verifies counts, all input rows and the independent `total exposure / failures` result. After a page reload, reopening the result must preserve both its values and its stored run rather than silently creating a new one. The workflow then generates PDF/HTML reports with source data, checks their contents, and reopens the saved report with byte-identical downloads.

The existing real-browser tests additionally cover Part edit persistence and escaped HTML, System row selection, diagram zoom and SVG download. Parts and Systems must not retain a loading announcement once rows are present. Browser tests do not use the user's real project directory.

## Remaining engineering review and coverage

`tests/test_system_uncertainty.py` checks system covariance propagation against closed-form
exponential series survival and life intervals for shared versus independent fits, and
independent finite differences through nested series/parallel/K-of-N logic. The exponential
variance reference uses `R² t² Var(sum of rates)` (including shared-fit covariance), with
relative tolerance 1e-12. Nested gradient comparisons use relative 1e-7 plus absolute 1e-18
variance tolerance for near-certain survival subtraction. Single/dual-stress ALT tests use
full, non-diagonal reference covariance at different pinned conditions and independently
perturb the coefficients (relative tolerance 1e-6). Source derivatives are compared with
SciPy survival functions, including Gamma shape. Tests also cover confidence-level
ordering, hours/days invariance, constrained parameters, missing/invalid covariance,
overlapping evidence, old snapshots, saved intervals and PDF/HTML output. These establish
formula and persistence correctness for the cases tested, not nominal coverage in all
sample sizes or censoring designs. See the [system uncertainty contract](PARTS_AND_SYSTEMS.md#parameter-uncertainty).

The independent cases above cover selected methods, not every exposed calculation. Next review areas include overdetermined and dual-stress ALT, non-exponential ALT families, unusual censoring and extreme tails, repairable-system growth, maintenance optimization, mission-profile integration, stress–strength and physics-of-failure methods. System dependence/common cause/standby behavior is outside the current independent active-redundancy model.

Unit correction/conversion and saved software/evidence records are covered by `test_dataset_units.py` and `test_result_records.py`: affine stress conversion, shared/inactive analysis controls, atomic rejection, historical restore isolation, no-refit annotations, archive round trips and pinned mission/report records. Software provenance is captured at first serialization; old snapshots remain explicitly unspecified. Life Data and ALT fits use bounded background processes. Worker and Chromium acceptance tests cover cancellation, changed inputs, reconnects, completed-result recovery and application death. Broader browser engines, load measurements at team scale and other computational workspaces remain separate work. Before approving a method for use, a named engineering reviewer should record the accepted case IDs, assumptions, intended input ranges, application revision and any unresolved deviations. CI evidence alone does not supply that approval.

## System design comparisons

`tests/test_system_comparison.py` checks a single exponential part against two
parallel instances using closed-form survival `2p − p²`, improvement `p(1−p)`, and
shared-fit standard error `|−t p(1−2p)| SE(lambda)`. It independently checks identical
shared-evidence cancellation and the sqrt(2) variance factor for separately estimated
identical rates. Unit conversion, baseline reversal, confidence width, overlapping
source rejection, unsupported intervals and selection limits are covered. Snapshot,
report, archive and UI tests verify no refit/recalculation on reopening, retained
baseline results and stale-design notices. Chromium exercises copy, compare, download
and reopening. Numerical assertions use floating-point tolerances; they do not
establish small-sample or multiple-comparison coverage.

## Reliability allocation and part demonstrations

`tests/test_system_allocation.py` checks equal series allocation against
`R_part = R_system^(1/n)` and parallel allocation against
`R_part = 1-(1-R_system)^(1/n)`. Weighted series with repeated Parts and fixed targets
uses the closed-form cumulative-risk solution; unequal K-of-N targets are checked by
independent enumeration of all success states. Nested logic, Part/revision/ALT-condition
grouping, unit invariance, confidence budgets, infeasible constraints, invalid trees,
unmodeled Parts and numerical endpoints are covered. Saved allocation JSON and reports
are restored with the allocation function disabled.

`tests/test_allocation_workflow.py` checks that handoffs preserve ownership, conditions,
revision and target, create no invented observations, and fail atomically. For zero
failures the planned sample size is independently checked against
`ceil(log(1-C_part)/log(R_part))`, including minimality. Completed-test lower bounds
are checked against `(1-C_part)^(1/n)`. The approximate exponential-model one-sided
lower bound is checked against
`exp(-lambda*t*exp(z_C*SE(lambda)/lambda))`. Changing requirement inputs, incompatible
units, unsupported covariance, stale results and unavailable source records are
tested. Reports retain requirement provenance and distinguish planned from observed
results.

`tests/test_allocation_ui.py` covers creation, fixed/weighted edits, empty-Part
allocation, batch plans, completed-test evaluation, navigation, immutable reopening,
portable archives and reports. Attaching an existing fit runs with fitting disabled
and asserts unchanged data and fit parameters. A Chromium workflow covers allocation,
JSON download, the generated part plan and reopening. These checks validate the
implemented formulas and workflow; they do not establish finite-sample coverage of
approximate fitted-model bounds or validate a real engineering design.


`tests/test_allocation_methods.py` checks the ECSS handbook's ARINC example
(Table 1.5.11) using the exact reliability exponents, and its FOO example
(Table 1.5.12) using independent grade products [750, 1008, 750, 2240, 640, 588]
and denominator 5976. It checks proportional-input scale invariance, multiplicity,
fixed-target residuals, per-instance normalized weights, and separately labeled
parallel extensions against independent probability calculations. Missing/zero
history and invalid or incomplete grades are rejected. Round trips and reports
preserve method inputs and provenance; legacy custom-weight snapshots remain
readable. UI checks cover method switching, source notes, required inputs, linked
test plans and explicit migration of old custom-weight drafts. The browser checks
all three choices, missing-input guidance, method scope and saved-target retention.

# Mission Profiles

Mission Profiles is a project workspace. A profile contains ordered blocks with
duration, operating duty (0–1), and named physical channels with units. The profile
does not contain a fitted model. A mission analysis combines a pinned profile
version with a pinned saved model and a number of repetitions.

Use **Apply a mission profile** from a saved Life Data, ALT, Repairable Systems,
or Physics of Failure mechanism result. Alternatively open **Mission profiles**
and select a model and an existing profile. The Model tab shows saved parameters;
**Open source analysis** returns to the full fit, observations and diagnostics.

On the Profile tab, use **Columns → Add column** to add temperature, humidity,
voltage, current, power, pressure, force/load, mechanical stress, current density,
frequency or a custom positive stress. Choose its name and units; new cells are
blank until entered. Temperature columns can represent operating temperature or
thermal-cycle minimum/maximum. **Remove column** preserves the remaining values
and creates a new profile version. Block, duration and duty remain required.
Profiles can have up to 12 stress columns, independently of the selected model;
only compatible channels required by that model enter its calculation.

Profile CSV exports use displayed names and units. Imports accept those headers,
plain channel names (such as Temperature and Humidity) or legacy Stress1/Stress2
keys. Add new channel definitions before import. Unrecognized extra columns are
reported instead of silently discarded.

## Storage and reuse

Project documents store reusable assets under `profiles`. Each profile has an ID
and revision. An analysis embeds its selected revision and immutable source-run
payload. Editing a profile updates the project asset and the current analysis;
other analyses retain their pinned revision and offer **Use latest profile**.
Duplicate a profile to make an independent scenario. Model selection is explicit;
new fits do not silently replace a model in a mission analysis.

Autosave, saved run restoration, project ZIP import/export, PDF/HTML reports, and
an analysis ZIP preserve the model and profile provenance. Invalid profile drafts
can be saved but do not generate results. Reopening a completed analysis or
generating its report does not refit the source model.

Old mechanism profiles remain in their original settings. Applying a mission
profile from that mechanism copies the selected design's compatible legacy
profile. Thermal cycle counts become elapsed hours using each block's frequency.
Legacy run snapshots continue to render with their original calculation.

## Calculation contract

All predictions start at operating age zero. Within each block, duty gives a
constant operating fraction: operating exposure increases at that fraction of
elapsed time. Aging pauses during idle time. This is an explicit modeling
assumption, not a storage-degradation model. Fractional repetitions traverse the
next pass in chronological order and stop partway through it. For example, 1.5
repetitions of a 10-hour block followed by a 30-hour block runs 10, 30, 10, 10 hours.

| Source | Output | Treatment of changing conditions |
| --- | --- | --- |
| Positive-lifetime Life Data fit | Survival probability | Evaluates the saved distribution at accumulated operating age; environmental channels do not accelerate it. |
| Weibull, Lognormal or Exponential ALT, one or two stresses | Survival probability | Cumulative exposure using the saved stress/life relationship and common shape or spread. |
| Fitted Weibull physics mechanism or thermal model | Survival probability | Cumulative exposure using the saved fitted characteristic life at each block's conditions. Thermal exposure is operating time × frequency. |
| Repairable power-law model | Expected cumulative failures per system | Evaluates the saved mean cumulative function at accumulated operating age. No stress acceleration, repair downtime or availability is inferred. |
| Specified-coefficient physics mechanism | Cumulative damage or equivalent exposure | Integrates linear damage with a reference life, otherwise exposure equivalent to the source's use conditions. Neither is failure probability. |

For an accelerated scale-family model, define normalized exposure
`z(t) = sum(operating duration in block i / characteristic life at stress i)`.
The sum includes the elapsed portion of the current block. Weibull survival is
`exp(-z(t)^beta)`, Lognormal survival is `1-Phi(log(z(t))/sigma)`, and Exponential
survival is `exp(-z(t))`. Characteristic life is the Weibull scale, Lognormal
median or Exponential mean, respectively. Block boundaries preserve accumulated
exposure; they do not reset the unit's age. Multiplying fresh-unit Weibull
survivals for separate blocks would give a different and inappropriate model.

Pointwise parameter-confidence bands use the full fitted covariance through the
cumulative-exposure calculation, including shape/spread and correlations with
stress/life coefficients. The delta-method transformations are log cumulative
hazard for Weibull/Exponential and the normal quantile for Lognormal. These are
not individual-unit prediction intervals, simultaneous bands or validation of
the cumulative-exposure assumption. Missing/invalid covariance leaves bounds
unavailable. Life Data uses its existing distribution-specific confidence method;
compound Weibull curves currently have no fitted bands.

Unsupported sources are excluded from the selector: ALT Normal (its fitted
constant spread is not a common accelerated scale family), Life Data Normal,
Gumbel, Beta and zero-inflated/defective-subpopulation models, and repairable
results without an estimable power-law fit. Fatigue, strain-life and crack-growth
results are not yet mission-model adapters. No mixed-mechanism combination,
recovery, transition damage, rainflow counting, or stress-history-dependent
shape is inferred.

Profiles map channels by physical type and role, converting compatible units.
Ambiguous channels, missing required stresses and incompatible time units are
rejected. Humidity must be in (0,100%], absolute temperatures positive, and
modeled nonthermal stresses and frequencies positive. Hours/days/months/years
convert with 365.25 days/year; cycle and time units cannot be interchanged without
the thermal frequency model. Limits: 500 source rows, 1,000 repetitions,
10,000 expanded blocks and 1e15 elapsed units.

## Test planning

**Create test plan for this mission** pins the complete protocol and its source
run in a fixed-sample binomial plan. All units must complete the same ordered
profile. The plan locks elapsed duration and units until explicitly detached;
target reliability, confidence and allowed failures remain user inputs. Sample
size uses those targets, not predicted survival as prior test evidence. This
handoff does not optimize accelerated duration or calculate repairable test plans.

## References

- [ReliaSoft: time-varying stress models and cumulative exposure](https://help.reliasoft.com/reference/accelerated_life_testing_data_analysis/alt/time-varying_stress_models.html)
- [NIST: acceleration models and common shape](https://www.itl.nist.gov/div898/handbook/apr/section1/apr14.htm)

Validation includes independent finite-difference uncertainty propagation,
constant-condition reduction, split-block invariance, unit conversion, ordered
partial repetition, idle blocks, thermal cycle conversion, snapshot/report
roundtrips and UI handoffs, including preservation of the original fit.

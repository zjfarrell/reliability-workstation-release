# Systems of systems and phased missions (design)

Subsystems, phased missions with states and modes, missions as project items,
standby groups and deployment items, phased uncertainty and top-down allocation
are implemented. Importance measures and minimal cut sets are reported for every
design and mission. The shared library is proposed and not implemented.
This document records the design and its calculation contract. It extends
[Parts and systems](PARTS_AND_SYSTEMS.md) and [Mission profiles](MISSION_PROFILES.md).
Requirements are set per group and per mode. Designs saved with coupled
combinations (*System operating requirements*) open with those combinations removed.

## Goals

A program is usually a system of systems: one top-level System whose diagram
contains collapsed Subsystems, each with its own diagram, models and math. Elements
do not all run for the whole mission. Units are on, dormant (warm or cold), held as spares, switched off, or
stowed until a one-shot deployment, and the mission passes through a small number
of high-level phases (launch, transfer, deployment, operations), each with its own
environment. Mission reliability must account for each element's state in each
phase.

## Decisions

| Question | Decision |
| --- | --- |
| How does a subsystem block reference its subsystem? | It pins a **saved design run**, exactly as a Part instance pins a saved fit. Updating is explicit. |
| Is a non-latest pin visible? | Yes. Any analysis, block or report that uses a design older than the subsystem's latest saved design says so, and names both. |
| Can a subsystem use a system-level fitted model instead of its diagram? | Yes. This **black-box** state is expected to be the default early in a program, before a parts breakdown exists. |
| Can elements run for different times than the parent? | Yes, through **mission phases** and per-phase **element states**. |
| Which element states exist? | **On**, **Warm spare**, **Cold spare**, **Off**, **Un-deployed**, **Deployed**. On, warm, cold and off all degrade, at different rates. |
| How fine-grained are phases? | Few, high level. A phase fixes every element's state or mode and the mission profile each element sees. Fast alternation such as sunlit/eclipse orbits lives in that phase's **mission profile**, not in more phases. |
| How is degradation in warm, cold and storage defined? | Two ways per Part and state: an engineer's **estimate** (a multiplier on the operating rate, e.g. warm = 0.5), or a **state-specific analysis**, a fit to data taken in that state. |
| How are switchovers modeled? | One fixed success probability per standby group. Switches are assumed not to degrade; this is recorded to revisit. |
| Can Parts and Systems be shared across projects? | Not yet; a **shared library** is proposed. References and pinned evidence are self-contained so it can be added without migration. |

## Language

**Subsystem block**: an element of a System's diagram that stands for another System
in the same project. It is collapsed by default and opens into that System's own
design. Placing the same System twice creates two independent physical copies.

**Model source** (of a subsystem block): either **Design** (a pinned saved design run
of that System, inserted structurally) or **System-level model** (a pinned saved
Life Data or ALT fit owned by that System, treated like a part model).

**Top-level system**: the System the project's mission is evaluated for.
Generalizes `fmea.system_id`.

**Element**: a Part instance, a subsystem block or a standby group (below).

**Mission**: a project item, beside Systems and Parts: an ordered list of
**phases**. Any System can be evaluated for any mission, and a System can have
results for several.

**Phase**: a named interval with
- a duration,
- a **profile** from the project's profile library, repeated to fill the phase,
  giving duty and environment; a Part can run its own adjustment or replacement
  of it (see **Part profiles**),
- the **name of the mode** a design runs in, by default the phase's own name.

**Profile library**: shared, versioned profiles. A profile no longer belongs to
one item; any item can save its next version, and the item it was made for is kept
for reference.

**Part profiles**: a Part can run a library profile harder or easier than the
mission states it. For each profile it either **adjusts** it, scaling then
offsetting each column (duty, kept within 0 to 1, and each stress channel by name,
in that channel's units), or **replaces** it with another library profile. The
change applies wherever a phase uses that profile, for that Part only.

The success logic is constant within a phase and may change between phases.

**Element state**:

| State | Degrades? | Counted in success logic? |
| --- | --- | --- |
| **On** | Yes, at the operating rate, scaled by profile duty and stress. | Yes |
| **Warm** | Yes, at the part's warm (dormant) rate. | Yes, as dormant but not failed; inside a standby group, as a spare waiting warm |
| **Cold** | Yes, at the part's cold (dormant) rate, possibly zero. | Yes, as dormant but not failed; inside a standby group, as a spare waiting cold |
| **Off** | Yes, at the part's off rate, possibly zero. | No: it counts as not working until it is On, Warm or Cold again. It is not connected to a sparing switch. |
| **Un-deployed** | Optionally, at its storage rate. | Yes: it must still deploy. |
| **Deployed** | No longer tracked. | No |

Spares exist only in standby groups, where a switch brings them in and they age at
the operating rate once active. Warm and Cold elsewhere mean dormant: a whole group
in storage, or a member of a series group that waits. A parallel or K-of-N group
that mixes On and Warm/Cold members in one mode is refused ("… does not switch
spares in. Use a standby group."), because nothing would switch the dormant member
in and it would count as working while aging at its dormant rate. Designs saved
before this rule open with each such group that fits a standby group (2 to 4
single, non-deployment members needing one working) converted to one: the first
member On in Nominal is the active unit, the others are spares in order (On ones
hot), the switch is perfect, and K requirements on the group are dropped. A notice
names the converted groups. Saved results keep their original calculation. An element that is switched off and cannot take over, for
example a payload during launch, is **Off**: it ages by its off model and cannot
meet any requirement in that phase. Set the blocks that only matter later to
**Not required** in that mode, or the mission fails.

**State model**: how a Part degrades in a given state. Every Part has an
**operating model** (its selected Life Data or ALT fit). For Warm spare, Cold spare,
Off and Un-deployed (storage), the Part has either:
- an **estimate**: a multiplier on the operating degradation rate, in [0, 1], with
  a written basis (e.g. "warm = 0.5, engineering judgment, similar units"); or
- a **state-specific analysis**: a Life Data or ALT analysis owned by the Part and
  marked with that state (*Operating*, *Warm standby*, *Cold standby*, *Storage*),
  whose fit is selected as the state model.

A state with neither is rejected wherever that state is used, rather than assumed
to be zero or one.

**Mode**: a named assignment of states to a design's elements, defined in the
design (e.g. Power: *Launch*, *Sunlit operations*, *Safe mode*). Every design has a
Nominal mode. Phases find modes **by name** (ignoring case and repeated spaces):
a design runs in its mode of the phase's mode name, or, if it has none, in a copy
of its Nominal mode under that name. A subsystem follows the same way, running its
own mode of its parent mode's name, unless the parent's mode chooses one of its
modes (by ID) or a whole-design state. Mode names in a design are distinct.

**Standby group**: a diagram group with one active member and ordered spares,
replacing a failed active member through a switch. This is the sparing construct;
plain parallel and K-of-N groups remain active redundancy. In a mode, the first
member's state is the state of whichever unit is active (On, or Warm/Cold/Off for
a phase where the whole group is dormant or switched off), and each spare's state
is how it waits: On (hot), Warm, Cold or Off. A spare runs in the active state
once switched in, so it needs that state's model too. An Off active state takes
the group out for that phase. A standby group is required as designed or not
required; it takes no working-count requirement.

**Deployment item**: a one-shot element (release mechanism, pyro, hinge). It is
Un-deployed in the phases before and including its deployment, must succeed at
the end of its last Un-deployed phase, and is Deployed, and no longer considered,
afterwards.

## Data model

- `Project.systems` stays a flat list. The hierarchy is **derived from diagrams**:
  System A contains System B when A's design has a subsystem block for B. This keeps
  one source of truth and allows reuse (two identical cooling loops). The Systems
  table gains **Used in**.
- `Project.top_system_id` names the top-level system. Migration sets it from
  `fmea.system_id`.
- New diagram leaf:

  ```json
  {"id": "...", "kind": "subsystem", "project_id": "(optional)", "system_id": "...", "name": "...",
   "source": "design" | "model",
   "reference": {"run_id": "...", "model": "Weibull_2P"}}
  ```

  `model` is present only for `source: "model"`. A block with no reference is
  allowed while designing and in allocation, and blocks prediction exactly as an
  unmodeled Part does.
- New group kind `standby` with 2 to 4 ordered `children` (first is the initial
  active member), each a part or a subsystem used as a model, and a pinned
  `switch` demand-reliability source.
- The diagram holds structure: groups are series, parallel, K-of-N or standby, and
  the group type is the block's requirement as designed.
- **Modes** say how a design operates phase by phase, and are edited on the same
  diagram (see the UI below). Each design stores
  them on its root:
  `modes[] = {id, name, states: {element_id: state}, requirements: {block_id: requirement},
  modes: {subsystem_block_id: mode_id}}`.
  States are `on`, `warm`, `cold` and `off`.
  A requirement is `{"k": n}` (at least K members working), `{"required": false}`
  (the block cannot fail the system in this mode, though its elements still age) or
  `{"required": true}` (as designed).
  **Nominal** (ID `nominal`) always exists; nothing is stored for it until it
  changes something. Other modes take Nominal's requirement for any block they
  leave unset; states left unset are On; subsystems left unset use their own
  Nominal mode.
  When the design is inserted as a subsystem, element and block IDs in its modes
  are prefixed like the elements themselves; mode IDs are kept, since a parent
  selects them. A parent can also set the whole design On, Warm spare, Cold
  spare or Off (`all:on`, `all:warm`, `all:cold`, `all:off`): every element in that
  state, with the subsystem's Nominal requirements. These are listed before the
  design's own modes. A requirement the parent sets on a subsystem
  block takes precedence over the subsystem's own.
- Missions are stored on the project: `missions[] = {id, name, number, revision,
  description, archived, version, phases[] = {id, name, duration, unit,
  profile_id, mode?}}`. `version` increases whenever the phases change. A System
  Reliability analysis that uses a mission embeds it as
  `{id, version, name, phases[] = {id, name, duration, unit, profile: {id,
  revision, ...}, mode: mode_name}}`, so a result keeps the exact mission and
  profile versions it used; the editor offers **Update to latest** when either is
  newer. Analyses saved before missions keep their embedded phases, whose `mode` is
  a mode ID; the engine accepts an ID or a name. Without a mission the design is
  evaluated in Nominal.
- Parts keep `profiles[] = {profile_id, adjust: {column: {scale, offset}}} |
  {profile_id, replace: profile_id}`. A placed part block copies them, like its
  state models; **Use the Part's profiles** updates a block. Calculation embeds a
  replacement at its latest version in the resolved block, so a saved design and
  any parent that pins it keep the profile they were calculated with. Phase results
  name the profile each element ran when it differs from the phase's.
- Each Part (and System, for black-box use) keeps its `model` as the operating
  model and gains `state_models`:
  `{warm: {reference: fit_ref} | {estimate, basis}, cold: ...}`, plus `storage`
  for Un-deployed items. Instances pin the state models when the
  block is installed, exactly as they pin the operating fit; the designer shows
  when the Part's state models have changed and updates a block on request.
- Analyses gain an optional `condition` field (`operating`, `warm`, `cold`; unset
  means operating), kept across saves by editors that do not show it. Only fits
  from analyses marked with a state can be selected as that state's model, and
  calculation checks this again.
- Deployment items are parts with `deployment: {demand}`, a pinned **demand
  reliability** source. Their lifetime model is optional; with one, an Off state
  model is required, and the item ages by it in storage.

### Integrity rules

- Saving a design that would make a System contain itself, directly or
  transitively, is refused with the cycle named.
- A `design` reference must be a saved System Reliability run owned by that System; a
  `model` reference must be a positive-lifetime Life Data or ALT fit owned by it.
- Element IDs are unique within one design. On insertion, a subsystem's IDs are
  prefixed with the block ID (`block/child`), so two copies never collide and
  results map back to the source design.
- Size limits apply to the **expanded** tree. The current 80-node / 8-level limit is
  raised and checked after expansion, with the failing subsystem named.
- State sequences are checked: Deployed is final, a deployment item must be
  Un-deployed before it is Deployed, and Warm/Cold spare inside a standby group
  applies to spares only.

## Pinning and staleness

A subsystem block pins one run. The pinned run already pins every Part fit,
revision and mode inside it, so a top-level result is reproducible from saved
records only.

Wherever a pinned design is not the subsystem's latest saved design, the UI and
reports show **"Uses Cooling loop design of 12 Nov (not latest: 18 Nov)"**:
- on the block in the designer and calculated diagram,
- in the analysis header as a summary ("2 of 5 subsystems use older designs"),
- in saved results and PDF/HTML reports, as part of source provenance.

**Update to latest** is explicit per block or for all blocks, creates a new design
revision and invalidates the parent's results. The same treatment applies to
`model` references, mission profiles and, retroactively, to Part instance models.

## Calculation

### One phase, everything On

With no mission, or a single phase where every element is On, subsystem blocks are
**inserted structurally**: a `design` block is replaced by the pinned design's tree
as a group node; a `model` block becomes a leaf evaluated like a Part. The existing
evaluator then applies unchanged: exact series, parallel, K-of-N and
operating-requirement math, exact densities, and confidence propagation.
Uncertainty groups by fit, so one pump fit used in two subsystems correctly shares
its parameter uncertainty. Composing saved R(t) curves instead would treat those as
independent and is not used.

### Exposure

Every element accumulates **exposure**, its equivalent operating age, using the
cumulative-exposure method that mission profiles already use. Within a phase, the
exposure added depends on the element's state and its state model:

| State | Exposure added in the phase |
| --- | --- |
| On | Operating duration × duty, with stress acceleration from the profile (ALT sources) |
| Warm spare, Cold spare, Off, Un-deployed with an **estimate** | multiplier × elapsed duration, at the profile's environment |
| Warm spare, Cold spare, Off, Un-deployed with a **state-specific fit** | elapsed duration in that fit's own time scale, at the profile's environment |
| Deployed | Nothing; the element is no longer evaluated |

The probability an element is working is its current state model's survival at its
current equivalent age. State changes between phases preserve **accumulated
damage**, not clock time. When an element moves from state `a` to state `b`, its age
in `b` is the age with equal survival:
`t_b = R_b^{-1}(R_a(t_a))`.
This is Nelson's cumulative-exposure model, the same one used for step-stress ALT,
and it holds for any pair of distributions. With an estimate, `R_b` is the operating
model with time divided by the multiplier, so the transfer reduces to scaling
exposure. With fits of a common Weibull shape, the multiplier equivalent is the
ratio of scale parameters.

The model assumes the following, and results list it: the probability of failing
next depends only on survival accumulated so far, not on which states produced it.
State-specific fits from different datasets are treated as independent for
confidence intervals.

### Phased missions

The same physical element appears in several phases' success logic, so phases are
not independent and mission reliability is **not** the product of per-phase
reliabilities.

Each element fails in at most one phase or survives, and elements are
independent. Its state across the mission is therefore one discrete variable, with
`P(fails in phase j) = R_i(E_i(T_{j-1})) - R_i(E_i(T_j))`, where `T_j` is the end of
phase `j`. Mission success is
`S = AND over phases j of phi_j(X(T_j))`,
where `phi_j` is phase `j`'s success logic with Deployed elements removed. Because
nothing recovers and every `phi_j` is monotone, succeeding at the end of a phase is
the same as succeeding throughout it.

The evaluator compiles `S` into a multi-valued decision diagram over element
failure phases and sums path probabilities. This is exact and is the standard
treatment of nonrepairable phased-mission systems (Esary and Ziehms; Zang, Sun and
Trivedi). K-of-N groups compile as threshold functions, and an element that is Off is
false in that phase.
With the expected handful of phases this is small. Adjacent phases with identical
success logic can be merged exactly.

While every phase has the same success logic, all the `phi_j` are one function
`phi`, and because `phi` is monotone and nothing recovers, `S = phi(X(T_n))`: the
structural evaluator applied to each element's phased survival `R_i(E_i(T_n))` is
already exact, and `system_mission.py` uses it.

When requirements differ between phases (the phases' modes differ), the evaluator
(`reliability_core/decision_diagram.py`) builds a reduced ordered binary decision
diagram over variables "element e works at the end of phase j", ordered element by
element with phases ascending. Because nothing is repaired, an element's variables
are monotone, so on entering them the evaluator sums over the phase in which the
element fails and follows the consistent branch (Zang, Sun and Trivedi). A phase
followed by one with the same logic is dropped, since the later phase implies it.
The survival curve in phase `J` is the probability that earlier phases succeeded at
their ends and phase `J`'s requirement holds at `t`. Tests compare the diagram with
brute-force enumeration over random designs.

Within a phase the success logic is fixed. If a function is needed only in parts of
a phase, such as a battery in eclipse, it is required for the whole phase, and its
duty and environment come from that phase's profile. This differs from an exact
per-orbit treatment only for failures after the last needed interval of the phase.

### Standby groups (sparing)

A standby group is evaluated internally and enters the phased calculation as one
element, because its members appear nowhere else. For one active unit A and spare B
with switch success probability `p_s`:

`R_G(t) = R_A(t) + integral_0^t f_A(tau) * p_s * R_B(t | switched on at tau) dtau`

Here `f_A` is the density of A's failure time. `R_B(t | switched on at tau)` is the
probability that B survives its standby state model until `tau` and then its
operating model from `tau` to `t`, carrying age across the switch by equal survival
as above. This includes B failing while it waits. Further spares
recurse in order. All exposure rates follow the phase states, so the same
expression covers phases where the whole group is cold (launch) and phases where it
is operating. The integral is evaluated by adaptive quadrature on a grid aligned to
phase boundaries, and the result reports its quadrature error estimate.

The group's failure-phase probabilities, `R_G(T_{j-1}) - R_G(T_j)`, then feed the
decision diagram like any other element. Validation checks include:
- cold standby of identical exponential units with perfect switching equals
  `exp(-lambda t)(1 + lambda t)`;
- a warm estimate of 1 with perfect switching equals active parallel;
- a warm estimate of 0 equals cold standby with no dormant degradation;
- a warm state-specific fit identical to the operating fit equals active parallel.

The switch is one fixed success probability `p_s` per group, applied at every
switchover. Switches are assumed not to degrade with time or state, and a failed
switch is not retried. Both are listed in results and recorded under
**To revisit**. A spare that failed while waiting is skipped, and the switch tries
the next one still working.

As implemented, activation times are discrete masses on a grid aligned to the
phase boundaries (300 intervals, plus geometric points near zero for early
failures), with exact survival differences for each failure mass and
interval-midpoint activation. The same calculation on a grid twice as fine gives
the reported error estimate; between grid points the group's survival is
interpolated. With constant operation the grid extends when the plot runs past
it.

The first version supports one active member with ordered spares. K active members
sharing a spare pool is a later extension.

### Deployment items

A deployment item is required, as part of its phase logic, in every phase where it
is Un-deployed. If it has a lifetime model, it degrades by its storage state model
(estimate or fit) while waiting. At the end of its last Un-deployed phase it must operate once:
`P(deploys) = p_deploy * R_storage(E(T_d))`. A deployment failure is attributed to
that phase. From then on it is Deployed and absent from the logic. Whatever
depends on the deployment, for example a solar array whose function needs the
release, sits in series with the item in that phase's logic and so inherits the
failure.

### Demand reliability sources

Switches and deployment items need a probability of success on demand, not a
lifetime distribution. A pinned **demand reliability** source is either a
specified value with its basis, or a pass/fail test result with an exact binomial
(Clopper-Pearson) confidence bound. A test result uses its one-sided lower bound
at the chosen confidence (`(1 - c)^(1/n)` with no failures) and reports the
point estimate beside it. Confidence intervals treat switch and deployment
probabilities as fixed inputs; see [Uncertainty](#phased-uncertainty).

### Results

Results report:
- mission reliability;
- reliability at the end of each phase (cumulative);
- conditional phase reliability `P(phase j succeeds | earlier phases succeeded)`;
- the survival curve through the mission;
- each element's state, exposure and failure probability per phase;
- each element's mission importance (Birnbaum, criticality, improvement potential)
  and the minimal cut sets of each run of phases with the same requirements, as in
  [Parts and systems](PARTS_AND_SYSTEMS.md#importance-and-minimal-cut-sets).

The calculation trail shows the phase table, element states and modes, exposure by
phase, phase success logic, standby integrals with error estimates, and summed
contributions.

Confidence propagation reuses the per-fit gradients. The success probability is
multilinear in element phase probabilities, so exact sensitivities follow by
conditioning, then combine by shared fit before covariance. State-specific fits
contribute their own covariance. Estimates and specified demand probabilities are
reported as fixed inputs with their basis, so intervals visibly exclude their
uncertainty.

### Phased uncertainty

Phased missions, standby groups and deployment items use the same first-order
delta method as other designs, with sensitivities found numerically. Each saved
fit (operating or state-specific) is moved a small step (0.01 standard deviation)
both ways along each principal axis of its covariance; only the elements that use
it are rebuilt, and the same mission calculation is repeated. The variance is the
sum over axes of the squared central differences, and the bounds use the usual
`log(-log(R))` transform. Instances sharing a fit move together. Warm, cold and off
estimates, switch probabilities and deployment probabilities are fixed inputs; the
intervals exclude their uncertainty. Where the failure probability is too small
for the step to resolve, the interval is unavailable rather than zero-width. A one
phase mission reproduces the analytic intervals.

## Allocation, comparison, FMEA, reports

- **Allocation** treats a subsystem block, and a standby group, as one allocatable
  element (Type **Subsystem** or **Standby group**); a deployment item is allocated
  like a part. Copies of the same System revision share one requirement. The
  subsystem's System picks the target under **Allocated System target**: its own
  allocation takes the target, operating life, confidence, conditions and
  criterion, and its prediction is assessed against it with a one-sided lower
  bound at the allocated confidence. The parent allocation lists **Subsystem
  targets** with a link to each System, so allocation flows top-down. Phased
  allocation is a later extension.
- **Design comparison** works unchanged; differing pinned subsystem designs are
  shown in the comparison provenance.
- **FMEA** stays scoped to the top-level system initially; per-subsystem FMEA
  scope is a later extension.
- **Reports** for a parent include a summary per subsystem with its pinned design
  and modes, and link to (or optionally embed) the subsystem's own report.

## UI

- **Designer palette** gains a **Subsystems** section listing the project's Systems,
  with *No saved design* / *System-level model* / *Design* chips, and a **Standby
  group** in Groups.
- **Subsystem block**: collapsed card with name, number, model source, reliability
  and staleness. Double-click or **Open** goes into that System's designer, with a
  breadcrumb (*Spacecraft › Power › Battery string*). The block menu holds
  **Model source**, **Update to latest** and **Unpin**.
- A System's design is shown on two tabs of the System: **Block diagram** (with
  its modes) and **System reliability**, sharing one draft. Other system
  analyses (allocation, comparison) keep these views as tabs inside their panel.
- **Missions** in the sidebar, with **New mission** and the **Profile library**.
  A mission's page has **Phases** (name, duration, unit, profile and mode: its own,
  another phase's, or Nominal; saved together) and **Results** (the System results
  for it, flagging those that used an older version).
- **Profile library**: every profile's latest version, the missions and Parts that
  use it, and an editor for its blocks, time unit and stress columns; saving makes a
  new version.
- A mission's **Overview**: its length, its optional **required reliability**
  (through the last phase; changing it does not change the mission's version), and
  the newest result for each System with whether it meets the requirement. A
  System's overview lists every mission with its newest result for that System.
- Missions are found by name, number or phase name in project search.
- **Test Planning** can cite a mission as the operating life: the server sets the
  length from the phases in the plan's unit (or 1 in missions), the target is the
  mission's requirement, and the plan records the mission version, refusing a
  stale one until it is updated.
- The **Mission Profiles** analysis can load a mission phase: the profile the
  item runs there (with its Part's adjustment or replacement) and the repetitions
  that fill the phase, within that analysis's limit of 1,000.
- A Part's **Profiles** tab: each library profile as in the library, adjusted or
  replaced, with the adjusted blocks shown beside the originals.
- **Modes** are edited on the **Block diagram**. A mode bar above the diagram
  lists one tab per mode (Nominal first, then the design's modes and every other
  mode name a mission uses), with **Add mode**, the mode's name and the phases
  using it. The diagram shows the selected mode: each block's state when it is not
  On (a spare shows how it waits, for example **Waits warm**), a subsystem's chosen
  mode, the block's requirement when the mode sets one, and blocks that are not
  required or Off dimmed. Selecting a block shows, under **In <mode>**, its state
  (or, for a subsystem design, its mode: by default its own mode of the same name)
  and its requirement: as in Nominal, as designed, at least K working, or not
  required. A mode name the design has not defined runs as
  Nominal until it is changed, which stores it. Requirements are set on groups and
  on elements directly in the system; an element inside a group counts toward that
  group's rule and has no requirement of its own. A mode warns when its Off states
  leave the system unable to succeed even with everything else working, and when
  its name duplicates another's. **Add mode** starts from the selected mode. Older
  drafts with states on each phase are converted into modes named after their
  phases, and coupled combinations in a draft are removed with a notice;
  calculation refuses any that remain.
- **System reliability** also holds the **Mission** choice (or constant
  operation).
- **System reliability** (the calculated diagram): subsystems can be expanded inline, read-only, or collapsed.
  A phase selector shows the success logic in that phase, with Deployed elements
  dimmed. The **fault tree** draws subsystems as transfer gates.
- **Results**: a phase timeline chart with mission reliability stepping through
  phases, and a per-phase table.
- **Sidebar**: Systems nest by containment; a System used in several places appears
  under each parent with a reuse marker.

## Out of scope (explicit)

Repair and replacement, K-active standby with shared spare pools, load sharing,
common-cause failures, stress from state transitions (power cycling), abort and
alternative mission paths, and degraded or partial mission success. These remain
listed assumptions in results.

### To revisit

- **Switch degradation**: switches currently have a fixed success probability and
  do not degrade. A later version should let a switch have its own lifetime and
  state models, distinct probabilities per switchover, and failure modes other
  than failing on demand (e.g. false switching).

## Shared library (later)

Parts and Systems will eventually be shared across projects through a shared
library, so a program can bring in a Part or Subsystem built and analyzed
elsewhere.

- The library holds **published releases**: immutable, versioned snapshots of a
  Part (identity, revision, state models and their fit evidence) or a System
  (design, modes, and the closed set of Parts and Subsystems it uses).
- A project brings a release in as **linked** (pinned to that release and
  read-only, with "newer release available" flags) or **copied** (an editable local
  copy that records its origin).
- Staleness indicators cover library releases the same way they cover local
  designs.
- On a shared server, publishing and importing follow project authorization; who
  may publish or approve a release is an open configuration-control question.

The current design leaves room for this:
- subsystem references carry an optional `project_id`, defaulting to the current
  project;
- saved results embed the resolved, pinned subsystem evidence (designs and fit
  payloads), as Part instances already embed fits, so a result never needs its
  source to stay available;
- imported records receive new local IDs and keep the source identity separately,
  so seeded or human-readable IDs cannot collide across projects.

## Implemented scope

1. **Subsystem engine and data**: subsystem leaf, structural insertion of
   pinned designs, black-box `model` source, cycle detection at calculation and
   drawing, ID prefixing, expanded-size limits (500 blocks, 24 levels; each
   editable design keeps 80 blocks and 8 levels). Tests in
   `tests/test_subsystems.py`: nested equals hand-flattened, including
   shared-fit confidence intervals; a lone subsystem reproduces its own saved
   result; black-box equals a Part with the same fit; cycles, wrong owners and
   cross-project references rejected.
2. **Subsystem UI**: Subsystems palette section, collapsed subsystem block
   with pinned source and **Not latest** badge, pinning inspector (saved designs,
   system-level models, or unpinned), **Update to latest** per block and for all
   blocks, **Open subsystem** / double-click with a breadcrumb trail, sidebar
   nesting by containment, `top_system_id` in project settings, a Subsystems
   section in reports stating whether each pin was the newest when calculated,
   and a subsystem counting as one member of its group. Results are
   only saved through calculation, which already refuses cycles; the editor also
   never offers a System, or a saved design, that would contain the System being
   designed. Tests: `tests/integration-web/subsystems.test.ts`, the subsystem
   browser workflow, and `tests/test_subsystems.py`.
   Not implemented: collapsing subsystems in the calculated diagram, and
   fault-tree transfer gates.
3. **Phases, states and modes**: phase timeline with per-phase profiles,
   modes with On/Warm/Cold states, block requirements and subsystem modes, Part
   state models (estimates and state-specific analyses with the analysis
   `condition` field), exposure accumulation with equal-survival transfer, the
   phased decision-diagram evaluator for requirements that change by phase, and
   phase results with each phase's mode.
   Tests (`tests/test_system_mission.py`, `tests/integration-web/mission.test.ts`,
   `tests/integration-web/state-models.test.ts` and two browser workflows): one
   phase reduces to the single-phase evaluator and splitting a phase changes nothing;
   estimates scale the operating age; equal-survival transfer against the
   Weibull/exponential closed form; profile repetition, duty and unit conversion;
   ALT profiles agree with the Mission Profiles workspace; state-model owner and
   condition checks; a parent mode selecting a subsystem mode; phase-dependent
   requirements against the closed form and brute-force enumeration; modes
   following Nominal's requirements.
   **Missions as project items**: missions with phases in the sidebar, the
   shared profile library, phases naming modes, designs running Nominal for mode
   names they have not defined, subsystems following by name, and results pinned to
   a mission version. Tests: `tests/integration-web/missions.test.ts`,
   `profiles.test.ts`, `mission.test.ts`, the name-matching test in
   `tests/test_system_mission.py` and two browser workflows.
   **Part profiles**: Part adjustments and replacements of library
   profiles, copied into placed blocks and applied per element. Tests: the part
   profile tests in `tests/test_system_mission.py`, `part-profiles.test.ts` and a
   browser workflow.
   **Mission requirements and hooks**: an optional required reliability
   per mission, compared with each System's newest result on the mission's
   Overview and the System's Missions panel; missions and profiles in project
   search; Test Planning citing a mission as its operating life and target; the
   Mission Profiles analysis loading a mission phase. Tests: the requirement and
   result tests in `missions.test.ts`, the citation test in
   `tests/test_integration_planning.py` and a browser workflow.
4. **Sparing and deployment**: standby groups with a fixed switch
   probability, demand reliability sources (stated, or a pass/fail test's lower
   bound), and Un-deployed/Deployed items, in the designer (Standby group palette
   item, Group as standby, Active/Spare roles, a Deployment item checkbox), modes
   (spare waiting states, deployment states) and results (one element for
   phases, importance and cut sets; members have no reliability of their own).
   Tests in `tests/test_system_standby.py`: cold standby of two and three
   exponential units, warm spare with an imperfect switch against its closed
   form, hot/warm-1/identical-warm-fit spares equal active parallel, warm 0
   equals cold, two warm spares against simulation, a dormant launch phase, an
   Off active unit, the test lower bound, and deploy-once with and without
   storage aging. Also `mission.test.ts`, `system-tree.test.ts` and a browser
   workflow.
5. **Phased uncertainty and top-down allocation**: numerical delta-method
   intervals for phased missions, standby groups and deployment items; subsystem
   blocks and standby groups as allocatable elements, deployment items as parts,
   and a subsystem's target linked to its System's own allocation and prediction.
   Tests: a one-phase mission and a hot spare match the analytic intervals,
   requirements that change by phase against a hand delta-method calculation, a
   deployment probability as a fixed input (`tests/test_system_mission.py`,
   `tests/test_system_standby.py`), allocation of a subsystem and of a standby
   group (`tests/test_subsystems.py`, `tests/test_system_allocation.py`) and a
   browser workflow.
6. **One sparing construct, modes on the diagram**: Warm and Cold are
   dormant states and spares exist only in standby groups; a parallel or K-of-N
   group mixing On and dormant members is refused by the calculation and reported
   by the mode, and saved designs with parallel spares are converted to standby
   groups when they open. Modes are edited on the Block diagram with a mode bar,
   block tags and **In <mode>** controls. Tests: the mixed-group rule in
   `tests/test_system_mission.py`, conversion and the rule in
   `tests/integration-web/mission.test.ts`, and the browser workflows.
   Not implemented: K active units sharing spares, and series chains of parts as
   spares.

The shared library (published releases, linked and copied imports) is proposed
and not implemented.

## Open questions

- **Library governance**: who may publish a release to the shared library, and does
  a release need review or approval first?

## References

- J. D. Esary and H. Ziehms, "Reliability analysis of phased missions", in
  *Reliability and Fault Tree Analysis*, SIAM, 1975.
- X. Zang, H. Sun and K. S. Trivedi, "A BDD-based algorithm for reliability
  analysis of phased-mission systems", *IEEE Transactions on Reliability*, 1999.

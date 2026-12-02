# Reliability Workstation

Reliability evidence and models for parts and systems, with an inspectable calculation trail from observations to results.

## Language

**Project**:
A collection of Parts and Systems and their associated analyses, test plans, mission profiles, and reports.

**Part**:
An identified item whose reliability is characterized by observations, analyses, and models. It owns its analyses, test plans, and mission profiles and can be used in more than one System.

**Installed instance**:
A distinct physical use of a Part in a system. It pins the Part revision and saved model selected when added or explicitly updated. Multiple instances of one Part share a model but are assumed to fail independently in the initial system evaluator.

**System**:
A named configuration of installed Part instances with an explicit rule for successful operation and system failure, defined through a System Reliability analysis. It owns its associated analyses, test plans, and mission profiles and retains its identity across saved calculations.

**Owner**:
The Part or System that an analysis, test plan, or mission profile describes and belongs to. Using a record as an input elsewhere does not change its owner.

**Reliability block diagram (RBD)**:
A representation of the combinations of functioning parts needed for a system to operate, including series, parallel, and K-of-N relationships.

**Fault tree**:
A representation of the combinations of failure events that cause a specified system failure. For the supported static system logic, it expresses the failure conditions corresponding to the RBD's success conditions.

**K-of-N**:
A success requirement that at least K of N members must function. The corresponding failure threshold is N−K+1 failed members.

**Analysis**:
An evaluation of specified observations, model assumptions, and operating conditions for a particular Part or System that produces reliability results.

**Test plan**:
A specification of the test conditions, exposure, sample size, and acceptance criteria used to evaluate a particular Part or System.

**Mission profile**:
A description of how a Part or System is operated over time, including durations, duty, and environmental or loading conditions. Other analyses can explicitly reference it without changing its owner.

**Saved model**:
A particular completed analysis's model, including its parameters, available uncertainty, applicable conditions, and source evidence.

**Calculation trail**:
The equations, input values, units, assumptions, intermediate quantities, and results that explain how a reported value was obtained.

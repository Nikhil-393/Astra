# ASTRA-X Project Specification

**Full title:** AI-Powered Spacecraft Intelligence, Fault Prediction and Autonomous Recovery System  
**Document status:** Baseline specification for a B.Tech CSE final-year research simulation  
**Specification version:** 1.0  
**System boundary:** Virtual spacecraft and recorded/research datasets only; no flight hardware, command links, or real spacecraft control

## 1. Purpose

ASTRA-X is a full-stack research simulation for monitoring four virtual spacecraft subsystems—electrical power, thermal management, communication, and propulsion—over simulated time. It combines telemetry visualization, configurable anomaly detection, predictive-model experiments, fault diagnosis, and constrained recovery within a simulation.

The project is intended to demonstrate an auditable end-to-end software and ML workflow. It is not flight software, a certified safety system, or a source of operational guidance.

## 2. Goals and non-goals

### Goals

1. Generate, ingest, validate, persist, and display time-stamped subsystem telemetry with explicit provenance and units.
2. Detect configured rule-based and model-based anomalies and retain their evidence.
3. Estimate candidate fault classes and future risk with model/version and confidence metadata.
4. Propose recovery plans from a finite, reviewed simulation-only action catalog.
5. Execute eligible plans against a virtual spacecraft state, record each transition, and verify simulated outcomes.
6. Make runs reproducible through scenario, configuration, model, and random-seed metadata.
7. Support a local SQLite deployment initially and PostgreSQL-compatible persistence through SQLAlchemy.

### Non-goals

- Connecting to, commanding, or controlling any real spacecraft, ground station, radio, or hardware-in-the-loop device.
- Defining flight limits, real operating thresholds, or universally valid physical ranges.
- Replacing a human operator, independent safety authority, or verified flight-dynamics/FDIR software.
- Claiming that synthetic-data performance predicts performance on real missions.
- Shipping an unrestricted command console, arbitrary actuator interface, or model-generated executable action.

## 3. Users and primary workflows

| User | Main responsibilities |
|---|---|
| Researcher/operator | Create a simulation, inspect telemetry and events, tune simulation profiles, review diagnosis and recovery evidence |
| Approver | Review and approve eligible simulated recovery plans when approval is required by the active profile |
| Administrator | Manage local users, model registrations, profile access, and retention/export settings |

Primary workflow:

1. Create a spacecraft and a simulation scenario with subsystem configuration profiles.
2. Start a simulation run; the simulator emits synthetic telemetry and state updates.
3. The monitoring pipeline validates and persists readings, evaluates configured rules/models, and publishes events.
4. An anomaly can lead to diagnosis candidates and a recovery plan, including evidence, preconditions, and expected simulated effects.
5. The safety gate validates the plan. Depending on policy, the plan is either held for approval or eligible for automatic simulation execution.
6. The simulator applies only allowlisted actions to a virtual state; the system verifies the result and logs the full audit trail.

## 4. Functional requirements

Priority: **M** = required for the initial project milestone; **S** = subsequent enhancement. Requirements are testable acceptance statements.

### Workspace and simulation

- **FR-01 (M):** The system shall create, retrieve, update, and archive virtual spacecraft records with stable identifiers and display names.
- **FR-02 (M):** Each spacecraft shall expose exactly the four supported subsystem categories: `POWER`, `THERMAL`, `COMMUNICATION`, and `PROPULSION`.
- **FR-03 (M):** A user shall be able to create a scenario with a versioned simulation profile, selected synthetic telemetry generators, a configured duration/step policy, and a recorded random seed.
- **FR-04 (M):** A simulation run shall have a lifecycle of `QUEUED`, `RUNNING`, `PAUSED`, `COMPLETED`, `STOPPED`, or `FAILED`, with timestamps and an explicit terminal reason where applicable.
- **FR-05 (M):** The user shall be able to start, pause, resume, and stop a run. Repeated lifecycle requests shall return a clear conflict or idempotent result; they shall not create duplicate runs.
- **FR-06 (M):** The simulator shall produce synthetic readings with source, scenario/run, timestamp, metric key, unit, quality, and generator/profile provenance.
- **FR-07 (M):** The user interface shall distinguish synthetic telemetry from any imported dataset at every relevant data view. Real telemetry shall never be implied by simulated values.

### Telemetry and monitoring

- **FR-08 (M):** The system shall validate required fields, supported subsystem identifiers, configured metric units, finite numeric values, timestamps, and source provenance before storing readings.
- **FR-09 (M):** The system shall retain telemetry history and support bounded queries filtered by spacecraft, subsystem, metric, time interval, and run.
- **FR-10 (M):** Users shall configure synthetic scenario limits/baselines per metric with units, provenance, revision, and effective scope. ASTRA-X shall not ship or infer real spacecraft operating thresholds.
- **FR-11 (M):** Rule-based monitoring shall identify configured limit violations and data-quality conditions, attach evidence and rule/profile revision, and avoid labeling an unconfigured metric as a threshold breach.
- **FR-12 (S):** A registered ML detector may add anomaly scores. Its output shall be separately identified from deterministic rule results and include model version and score semantics.
- **FR-13 (M):** The system shall identify stale, missing, invalid, or out-of-order data according to explicit software policy; those conditions shall inhibit recovery rather than be silently treated as healthy.

### Diagnosis and prediction

- **FR-14 (M):** The system shall associate an anomaly with zero or more fault hypotheses and evidence. A hypothesis shall include a class, confidence/score semantics, model or rule provenance, and an uncertainty/unknown outcome.
- **FR-15 (S):** The system shall produce a future-risk estimate only when a registered prediction model and required input window are available; it shall not describe that estimate as a guaranteed failure or time-to-failure.
- **FR-16 (M):** Diagnosis and prediction records shall preserve the telemetry window, feature-pipeline version, model version, and creation time used to produce them.
- **FR-17 (M):** The system shall permit a diagnosis of `UNKNOWN` or `INSUFFICIENT_DATA`; uncertainty shall not be coerced into a confident fault class.

### FDIR and simulation recovery

- **FR-18 (M):** The system shall use a deterministic FDIR state machine: monitor, detect, diagnose, plan, safety-gate, approve if needed, execute in simulation, verify, and close/escalate.
- **FR-19 (M):** Recovery plans shall reference only a versioned, allowlisted simulation action catalog and include target subsystem, preconditions, expected effects, timeout, rollback/abort behavior, and rationale.
- **FR-20 (M):** A safety gate shall reject or hold a plan if data quality, configuration, diagnosis confidence policy, interlocks, action bounds, rate limits, or run state do not satisfy the active simulation profile.
- **FR-21 (M):** Every recovery action shall be applied only by the virtual simulator adapter. The application shall have no live command transport or hardware actuation path.
- **FR-22 (M):** Autonomous execution, if enabled, shall be restricted to actions explicitly marked eligible by a reviewed simulation profile and shall remain subject to all safety gates and audit logging.
- **FR-23 (M):** Users shall be able to inspect, approve/reject where applicable, cancel eligible plans before execution, and see simulated verification outcomes.
- **FR-24 (M):** The system shall record who/what initiated, approved, executed, blocked, or cancelled each plan and why.

### User experience, API, and audit

- **FR-25 (M):** The dashboard shall display spacecraft/run status, subsystem telemetry, data provenance, anomaly/fault events, model metadata, and recovery state without conflating them.
- **FR-26 (M):** REST responses and WebSocket events shall use versioned, documented contracts and stable identifiers.
- **FR-27 (M):** Clients shall be able to resume event consumption using run-scoped monotonically increasing sequence numbers, with an explicit resynchronization path if events are missed.
- **FR-28 (M):** Configuration changes, model registrations, lifecycle transitions, approvals, and recovery decisions shall be auditable.
- **FR-29 (M):** API errors shall expose a stable error code and safe message; validation, authorization, conflict, and server failures shall be distinguishable.
- **FR-30 (S):** Users shall export selected simulation data with schema/version and provenance metadata suitable for reproducibility.

## 5. Data and safety principles

1. **Synthetic by default:** simulator-generated values carry `source_type=SIMULATED` and run/scenario identifiers. Units and metric semantics are profile-defined.
2. **Real-data distinction:** imported records, if supported for research, carry `source_type=IMPORTED_DATASET`, dataset provenance, and a non-operational banner. This initial project does not define a real-telemetry ingestion path or validate values against flight limits. Imported data cannot initiate recovery.
3. **No invented thresholds:** limits are user-authored simulation configuration. The project specification does not set numeric subsystem thresholds or claim real-world validity.
4. **Fail closed:** missing configuration, stale/invalid data, unknown actions, incompatible units, uncertain diagnosis, or unavailable verification blocks or holds recovery.
5. **Simulation-only actuation:** recovery dispatch is internal to the simulator. No generic command bus is included.
6. **Reproducibility:** preserve scenario/profile revisions, software/model versions, data windows, and random seeds.
7. **Separation of concerns:** AI produces evidence and hypotheses; deterministic safety policy decides whether a simulation action is eligible.

## 6. Quality attributes and acceptance targets

- **Safety boundary:** automated tests demonstrate that all recovery dispatches target the simulation adapter and that imported data cannot initiate execution.
- **Traceability:** each anomaly, diagnosis, prediction, plan, and action can be traced to source readings and configuration/model versions.
- **Reliability:** lifecycle transitions are validated and persisted atomically where practical; duplicate client requests are handled with idempotency or conflict responses.
- **Responsiveness:** establish measurable UI/API latency targets in the first implementation sprint using the intended local deployment; do not make real-time spacecraft claims.
- **Maintainability:** typed frontend contracts, Pydantic API schemas, SQLAlchemy migrations, and automated tests are required.
- **Portability:** SQLite is the initial local database; PostgreSQL compatibility must not rely on SQLite-only schema behavior.
- **Security:** validate input, enforce role checks for approval/configuration, protect WebSocket access, and keep secrets out of source control.

## 7. Scope boundary and assumptions

- One local research deployment, multiple virtual spacecraft and runs.
- REST for commands/queries; WebSockets for run-scoped live updates.
- A modular FastAPI backend and React/TypeScript frontend.
- Scikit-learn models are the first supported ML integration. PyTorch is a future extension, not a dependency of the first functioning system.
- Three.js is an optional visualization surface for a conceptual spacecraft representation; it does not simulate orbital mechanics or establish real system state.
- PostgreSQL is a compatible deployment option; SQLite is the initial developer default.

## 8. Definition of done for the specification phase

The seven documents in `docs/` agree on subsystem names, source labels, entity relationships, route/event identifiers, lifecycle states, and safety boundaries. No numeric real-spacecraft limits are prescribed. Application implementation is explicitly deferred.

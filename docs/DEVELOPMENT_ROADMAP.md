# ASTRA-X 16-Week Development Roadmap

**Planning basis:** One final-year student team or small team; adjust scope to academic calendar and available data.  
**Dependency rule:** Keep the simulation-only safety boundary in every increment. Do not add real spacecraft interfaces.

## Milestones

| Weeks | Milestone | Main deliverables | Exit criteria |
|---|---|---|---|
| 1–2 | Requirements and foundation | Confirm specification, repository structure, coding standards, Docker Compose skeleton, frontend/backend health checks, CI | Local stack starts reproducibly; API and UI health checks pass |
| 3–4 | Domain and persistence | SQLAlchemy entities, migrations, SQLite setup, profile/scenario/run lifecycle APIs, seed/demo account policy | Schema tests pass; immutable profile revisions and run transitions work |
| 5–6 | Synthetic simulator and telemetry | Four subsystem generator interfaces, configurable synthetic scenarios, deterministic seed, telemetry ingestion/history | Repeatable run produces provenance-rich telemetry; no real thresholds hard-coded |
| 7–8 | Monitoring and dashboard | Rule-based synthetic-profile monitoring, data-quality checks, Recharts views, WebSocket event stream/resync | Live dashboard updates; gaps recover through REST; anomaly evidence traceable |
| 9–10 | ML baseline and evaluation | Dataset schema/manifest, train/evaluate scripts, grouped scenario splits, baseline detector/classifier adapter, registry metadata | Reproducible metrics and model artifact; model failure is explicit and non-authoritative |
| 11–12 | Diagnosis and FDIR planning | Diagnosis records, action catalog, deterministic gates, plan/approval APIs, audit events | Gate tests cover missing/stale/uncertain/imported evidence and invalid actions |
| 13 | Simulation recovery and verification | Virtual action executor, postcondition checks, abort/rollback where supported | End-to-end approved/eligible plan changes only virtual state and records outcome |
| 14 | Integration hardening | Role checks, idempotency, errors, concurrency checks, PostgreSQL compatibility smoke test | Contract and safety regression suites pass; documentation updated |
| 15 | Evaluation and demo | Scenario suite, quantitative evaluation, reproducibility procedure, user testing, demo script | Results distinguish synthetic assumptions from model results and limitations |
| 16 | Final delivery | Bug fixes, final report, diagrams, installation guide, presentation/demo, tagged release | Clean setup and repeatable demonstration from documented steps |

## Detailed weekly outcomes

### Weeks 1–2: Foundation

- Review and sign off the seven design documents.
- Create frontend/backend directories and lint/type/test commands.
- Define API schema and initial CI checks.
- Add Docker Compose with API, UI, and SQLite volume.
- Establish authentication boundary and development-only access policy.
- Deliver a minimal health endpoint and UI shell; no subsystem business logic yet.

### Weeks 3–4: Domain and database

- Implement user/role, spacecraft, immutable profiles, scenarios, runs, and audit/event models.
- Add SQLAlchemy migrations and repository/service boundaries.
- Implement profile validation (metric units, configured synthetic limits, no silent defaults).
- Implement run state transitions, authorization, and error envelope.
- Smoke-test SQLite and PostgreSQL-compatible migrations/query patterns.

### Weeks 5–6: Simulation and telemetry

- Specify metric keys and units for the project's synthetic generator; label them as profile-defined simulation values.
- Implement deterministic seeded generators for POWER, THERMAL, COMMUNICATION, PROPULSION.
- Add configurable normal/fault-injection scenarios with separate ground-truth labels.
- Persist readings with source, generator, profile, scenario, and run references.
- Add tests for determinism, finite values, schema validation, and source provenance.

### Weeks 7–8: Monitoring and live UI

- Add configured rule evaluation and quality/staleness checks.
- Add anomaly records and evidence links.
- Build spacecraft/run selector, subsystem cards, telemetry charts, anomaly/event list, and provenance labels.
- Implement authenticated WebSocket subscription, per-run sequence handling, reconnect, and REST resync.
- Keep Three.js optional; do not let visualization block core dashboard functionality.

### Weeks 9–10: ML baseline

- Define dataset manifest and versioned window feature pipeline.
- Create train/validation/test splits grouped by run/scenario.
- Train baseline Scikit-learn detector/classifier only on generated/labeled data; report class imbalance.
- Register checksummed model artifacts with feature-pipeline version and metrics.
- Compare model results to rule-only/simple baselines; record synthetic-only validity.
- PyTorch is not required for this milestone.

### Weeks 11–12: Diagnosis and safety planning

- Implement diagnosis hypotheses, unknown/insufficient outcomes, and model provenance.
- Create versioned simulation action catalog with typed parameters and configured bounds references.
- Implement state machine, mandatory safety gates, approval policy, expiry/recheck, and plan persistence.
- Add audit events for proposal, gate, approval, rejection, and block.
- Prove imported data and model-only output cannot authorize recovery.

### Week 13: Bounded recovery

- Implement simulation-only action adapter and virtual state changes.
- Add action status tracking, timeouts, supported rollback/abort behavior, and postcondition verification.
- Test duplicate requests, run stop during action, action handler exception, and failed verification.
- Demonstrate autonomous mode only under an explicitly configured synthetic profile and eligible action.

### Week 14: Hardening

- Review API contracts and frontend types for drift.
- Add role/authorization and WebSocket access tests.
- Run safety regression and concurrency tests.
- Verify SQLite migration path and PostgreSQL compatibility smoke test.
- Review logs for provenance, correlation, and absence of secrets.
- Fix only scoped defects; defer optional features if they threaten safety or delivery.

### Weeks 15–16: Evaluation and presentation

- Run a documented scenario matrix covering nominal, each synthetic subsystem fault, data-quality fault, unknown diagnosis, blocked recovery, approved recovery, and verification failure.
- Report latency/throughput measurements as local simulation results, not mission performance.
- Report detection/classification metrics with split policy, dataset manifest, random seeds, and known generator limitations.
- Finalize user guide, architecture diagrams, test evidence, research limitations, demo, and presentation.

## Cross-cutting deliverables

- **Every sprint:** update tests and OpenAPI/event schemas; preserve source provenance and safety invariants.
- **Every release:** migration check, type/lint/test suite, Docker Compose clean start, scenario replay, audit review.
- **Research quality:** maintain a record of assumptions, generator revisions, labels, splits, model parameters, and evaluation results.
- **Scope control:** deliver rule-based monitoring and simulation-only recovery before advanced ML or 3D visualization.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Scope exceeds semester | Prioritize reproducible simulator, rule monitoring, dashboard, and safe FDIR; make PyTorch/3D optional |
| Synthetic data appears realistic without evidence | Prominent provenance labels; no real limits; document generator assumptions and synthetic-only metrics |
| ML leakage inflates results | Split by run/scenario/time; keep injection metadata out of features; preserve manifests |
| Recovery path expands toward hardware control | No command transport abstraction; enforce simulation-only adapter and imported-data denial |
| WebSocket gaps lose UI state | Durable run event sequence plus REST snapshot/resync |
| SQLite/PostgreSQL behavior diverges | Portable schema patterns and compatibility smoke tests |
| Academic demo hides failure modes | Include blocked, unknown, failed verification, and stopped-run demonstrations |

## Recommended first implementation task

Create the minimal repository skeleton and automated quality gates, then implement the domain enums and SQLAlchemy models/migrations for spacecraft, immutable simulation profiles, scenarios, and run lifecycle. Begin with a small end-to-end scenario contract test. Keep actual telemetry generation and UI work for the next increment, and do not add real spacecraft thresholds or interfaces.

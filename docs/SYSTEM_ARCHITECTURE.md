# ASTRA-X System Architecture

**Status:** Baseline architecture for the simulation-only research system  
**Related contracts:** [API_CONTRACT.md](./API_CONTRACT.md), [DATABASE_SCHEMA.md](./DATABASE_SCHEMA.md), [FDIR_DESIGN.md](./FDIR_DESIGN.md)

## 1. Architectural overview

ASTRA-X uses a modular monolith for the initial project: one FastAPI application owns REST APIs, simulation orchestration, telemetry processing, ML orchestration, FDIR policy, persistence, audit, and WebSocket publication. A separate React/TypeScript application is the operator/research console. Docker Compose runs the UI, API, and selected database locally.

```text
┌──────────────────────────────────────────────────────────────┐
│ React + TypeScript + Vite + Tailwind                         │
│ Dashboard / telemetry charts / events / scenario editor      │
│ Optional Three.js conceptual view; Recharts time-series      │
└───────────────────────┬──────────────────┬───────────────────┘
                        │ HTTPS/REST        │ WebSocket (WSS)
┌───────────────────────▼──────────────────▼───────────────────┐
│ FastAPI application                                          │
│ API/auth ─ application services ─ event publisher             │
│ Simulation engine ─ telemetry validation/monitoring           │
│ ML adapters ─ diagnosis ─ FDIR policy ─ audit                 │
│ Simulation-only recovery adapter (the only action executor)   │
└──────────────────────────────┬───────────────────────────────┘
                               │ SQLAlchemy + migrations
                   ┌───────────▼────────────┐
                   │ SQLite (initial) /     │
                   │ PostgreSQL (compatible)│
                   └────────────────────────┘
```

In-process background tasks and an in-memory WebSocket event fan-out are acceptable for the first single-instance research deployment. They are not a multi-replica message-broker guarantee. If horizontally scaling later, introduce a broker and worker boundary without changing public event contracts.

## 2. Logical components and responsibilities

| Component | Responsibility | Must not do |
|---|---|---|
| Web UI | Configure scenarios, inspect data/events, submit lifecycle and approval requests | Execute recovery locally or infer safety from chart appearance |
| API/auth layer | Validate requests, authenticate/authorize users, return versioned contracts | Bypass application-service safety checks |
| Scenario/run service | Create reproducible scenarios and enforce run lifecycle transitions | Mutate telemetry without provenance |
| Simulator | Advance virtual subsystem state and emit generated readings | Connect to real devices or external command endpoints |
| Telemetry ingestion | Validate schema, units, timestamps and provenance; persist readings | Treat missing/invalid data as nominal |
| Monitoring | Evaluate versioned synthetic profiles and registered detectors | Invent or silently default real operating limits |
| ML adapter | Load a registered model/pipeline, compute scores/hypotheses, retain provenance | Directly create executable commands |
| Diagnosis service | Correlate anomalies and evidence; allow unknown/insufficient results | Hide uncertainty or fabricate causality |
| FDIR policy | Apply deterministic gates, plan allowlisted actions, manage state transitions | Delegate authority to an ML score or free-form generated output |
| Simulation recovery adapter | Apply a bounded action to virtual state and verify simulated effects | Send commands outside the simulation |
| Persistence/audit | Store records, revisions, actors, outcomes and correlations | Store secrets or silently discard failed writes |
| WebSocket publisher | Publish authorized, ordered, run-scoped event envelopes | Become the source of truth; clients can resync via REST |

## 3. Request and data flow

### Scenario run

1. Client creates a scenario and run through REST.
2. Run service verifies the spacecraft, profile revisions, and synthetic-only source policy.
3. Simulator advances according to the stored step policy and seed; it emits normalized telemetry.
4. Ingestion validates source and metric definitions, stores readings, then invokes monitoring.
5. Monitoring persists anomalies and publishes `telemetry.batch` and `anomaly.detected` events.
6. Diagnosis and optional prediction services persist their results and publish corresponding events.
7. FDIR may create a plan; the safety gate either blocks, holds for approval, or permits simulation execution.
8. The recovery adapter mutates only virtual state, stores action transitions, verifies against the configured postcondition, and publishes status.

### Imported research dataset

An optional future dataset-import adapter may store records as `IMPORTED_DATASET`, preserving dataset identity, license/source metadata, and original timestamps. It is read-only for FDIR purposes. It does not convert values into simulated values or authorize recovery.

## 4. Deployment view

### Local development

- `web`: Vite development server; production build served as static assets.
- `api`: FastAPI/ASGI process.
- `db`: SQLite volume by default; optional PostgreSQL service/profile.
- Shared local network; API secrets supplied through environment variables or local secret files excluded from source control.

### Production-like demonstration

Use a reverse proxy for HTTPS/WSS, restrict origins, enable authentication, use PostgreSQL, apply schema migrations before startup, and persist database/model artifacts with controlled access. Even in this deployment, there is no real spacecraft command integration.

Docker Compose describes a reproducible research deployment, not a flight-qualified architecture. No message broker is required for the single-instance milestone.

## 5. Technology choices

- **Frontend:** React, TypeScript, Vite, Tailwind CSS; Recharts for time series. Three.js is optional and limited to a non-operational visualization.
- **Backend:** Python, FastAPI, Pydantic request/response/event schemas, SQLAlchemy.
- **Database:** SQLite first, PostgreSQL compatible. Use explicit migrations and avoid SQLite-only type/constraint assumptions.
- **ML:** Scikit-learn baseline behind a versioned adapter; PyTorch later behind the same interface.
- **Transport:** REST for durable queries/mutations; WebSocket for transient live notifications. REST remains the recovery path for missed events.
- **Packaging:** Docker Compose for local multi-service startup.

## 6. Backend module proposal

```text
astra-x/
  docs/
    PROJECT_SPECIFICATION.md
    SYSTEM_ARCHITECTURE.md
    API_CONTRACT.md
    DATABASE_SCHEMA.md
    ML_DESIGN.md
    FDIR_DESIGN.md
    DEVELOPMENT_ROADMAP.md
  backend/
    app/
      api/v1/               # routers and dependency injection
      core/                 # settings, auth, errors, logging
      domain/               # enums, entities, domain rules
      schemas/              # Pydantic REST and event DTOs
      services/             # scenario, telemetry, diagnosis, FDIR use cases
      simulation/           # generators, virtual state, run engine
      monitoring/           # configurable rules and detector interface
      ml/                   # feature pipelines, registry, sklearn adapters
      fdir/                 # state machine, safety gates, action catalog
      adapters/             # persistence, simulator executor, event transport
      db/                   # SQLAlchemy mappings and session
      main.py
    migrations/             # Alembic revisions
    tests/
      unit/
      integration/
      contract/
    pyproject.toml
    Dockerfile
  frontend/
    src/
      app/
      features/
        spacecraft/
        scenarios/
        telemetry/
        anomalies/
        diagnosis/
        recovery/
        models/
      components/
      api/
      realtime/
      types/
    tests/
    package.json
    vite.config.ts
    Dockerfile
  docker-compose.yml
  .env.example              # names/placeholders only; no secrets
  .gitignore
  README.md
```

Keep domain and safety policy independent of HTTP. API routes call application services; simulator and persistence are injected adapters. Model output is a typed domain result, not an action.

## 7. Frontend module proposal

```text
frontend/src/
  app/                      # routing, application shell
  features/
    spacecraft/
    scenarios/
    telemetry/
    anomalies/
    diagnosis/
    recovery/
    models/
  components/               # reusable UI and chart primitives
  api/                      # REST client and generated/typed contracts
  realtime/                 # WebSocket connection, ordering, resync
  types/
```

UI labels and legends must visibly identify synthetic versus imported research data. Recharts should use metric units provided by the API, not implicit unit conversions. The 3D view is decorative/contextual and must not be used to represent command authority or certify subsystem health.

## 8. Cross-cutting design

### Identity and authorization

Use authenticated users in a shared deployment. Enforce roles at the API/service boundary: `RESEARCHER`, `APPROVER`, `ADMIN`. Approvals require an authorized actor distinct from an automated process; deployment policy may require a separate approver identity. Local demo authentication must be explicitly development-only.

### Persistence and consistency

Use transactions for run lifecycle changes, plan transitions, approvals, and action outcomes. Persist durable event-source data before publishing; publish failure must be observable and recoverable by polling/resync. Never make WebSocket delivery the sole record of an event.

### Observability

Use structured logs with correlation IDs (`run_id`, `spacecraft_id`, `plan_id`, `event_id`), metrics for run progress and processing failures, and explicit error reporting for simulation, model, DB, and event-publisher failures. Avoid logging credentials or sensitive imported data.

### Configuration

Profiles are versioned records associated with simulation scenarios. No built-in values claim to be real operating limits. Each limit/baseline stores metric key, unit, value or rule parameters, source/author, and revision. Invalid or absent profile values do not fall back to guessed defaults.

## 9. Failure handling

- Database unavailable: reject state-changing requests; do not claim success.
- Simulator failure: mark the run `FAILED`, retain reason, stop emitting data, and publish status if possible.
- Model unavailable/incompatible: record an explicit ML result state (`UNAVAILABLE`/`FAILED`); deterministic monitoring remains independent. No recovery based on a missing result.
- WebSocket disconnect: reconnect with last sequence; use REST to refill gaps or obtain a fresh snapshot.
- Invalid/stale telemetry or failed postcondition: inhibit/abort recovery, preserve audit evidence, and leave the plan in a non-success terminal state.

## 10. Architecture decisions

| Decision | Rationale | Revisit when |
|---|---|---|
| Modular monolith | Simplifies final-year project deployment and transaction boundaries | Independent scaling/ownership becomes necessary |
| Simulation-only executor | Makes the safety boundary explicit and testable | Never relaxed into a live command path within ASTRA-X scope |
| REST source of truth + WebSocket notifications | Supports resync and robust clients | Event volume requires broker/streaming platform |
| SQLite first, PostgreSQL compatible | Low-friction research setup with deployment path | Concurrency/volume requirements are measured |
| Rules plus optional ML | Explainable baseline and comparative research | Dataset quality justifies more complex models |

# ASTRA-X Database Entity and Relationship Design

**Initial engine:** SQLite  
**Compatibility target:** PostgreSQL via SQLAlchemy and migrations  
**Schema strategy:** UUID primary keys, UTC timestamps, explicit foreign keys, immutable revision/snapshot records, indexed time-series queries

## 1. Conventions

- All entities use UUID primary keys unless noted. Timestamps are timezone-aware UTC in application code; DB representation must preserve UTC semantics.
- `created_at` is set by the server. `updated_at` applies only to mutable records.
- Store finite telemetry values as numeric/float with validation at ingestion; do not treat JSON as a substitute for core relational identity.
- Use explicit enum/string constraints and application validation. SQLite and PostgreSQL differ in enum support; use portable string columns plus constraints/migrations where practical.
- JSON fields are limited to versioned evidence, model metrics, profile parameters, and action parameters. Validate them with Pydantic schemas.
- Deletion is restricted. Prefer archive/status transitions so audit and provenance references survive.

## 2. Entity inventory

### `users`

| Field | Type/constraints | Notes |
|---|---|---|
| `id` | UUID PK | |
| `email` | string, unique, not null | Normalize for comparison |
| `display_name` | string, not null | |
| `role` | string enum: `RESEARCHER`, `APPROVER`, `ADMIN` | Authorization input, checked in service |
| `is_active` | boolean, not null | |
| `created_at`, `updated_at` | UTC timestamps | |

Credential storage/provider details are deployment-specific; never store plaintext passwords or API secrets here.

### `spacecraft`

`id`, `name`, `description?`, `status` (`ACTIVE|ARCHIVED`), `created_at`, `updated_at`, `archived_at?`. Name is indexed; uniqueness is not required unless product policy decides otherwise.

### `simulation_profiles`

Versioned configuration, editable only while a draft. Fields: `id`, `spacecraft_id` FK, `revision` integer, `status` (`DRAFT|ACTIVE|RETIRED`), `source_policy` (`SIMULATED_ONLY|SIMULATED_WITH_READ_ONLY_IMPORTS`), `metric_definitions` JSON, `synthetic_limits` JSON, `detector_policy` JSON, `fdir_policy` JSON, `created_by` FK users, `created_at`, `activated_at?`. On activation the record is immutable; later changes create a new revision.

Unique `(spacecraft_id, revision)`. Store authored provenance and units per configuration entry. Profile limits are explicitly synthetic and user-configured; no numeric real-operating thresholds are seeded by the application.

### `scenarios`

Fields: `id`, `spacecraft_id` FK, `name`, `description?`, `profile_revision_id` FK, `seed` integer/string, `step_policy` JSON, `operating_profile` JSON, `faults` JSON, `status` (`ACTIVE|ARCHIVED`), `created_by` FK users, `created_at`, `updated_at`.

The FK points to a specific immutable profile revision, not a moving "current profile". `faults` retain experiment identifiers, subsystem/metric, fault type/severity, zero-based injection step, typed parameters, expected-detection metadata, and ground-truth labels. `seed` is snapshotted again on each run. These simulator settings are synthetic and are not spacecraft operational values.

### `simulation_runs`

Fields: `id`, `scenario_id` FK, `spacecraft_id` FK (denormalized for efficient scoped queries; consistency enforced by service/constraint where supported), `profile_revision_id` FK, `status`, `seed_snapshot`, `started_at?`, `ended_at?`, `simulated_at?`, `step_index` integer, `terminal_reason?`, `created_by` FK users, `created_at`, `updated_at`.

Index `(spacecraft_id, created_at)`, `(scenario_id, created_at)`. Valid status transitions are enforced by domain service, not by arbitrary DB updates.

### `telemetry_readings`

Fields: `id`, `spacecraft_id` FK, `run_id?` FK, `scenario_id?` FK, `subsystem`, `metric_key`, `value` numeric, `unit`, `observed_at`, `received_at`, `quality`, `source_type` (`SIMULATED|IMPORTED_DATASET`), `source_ref`, `profile_revision_id?` FK, `generator_revision?`, `imported_dataset_id?` FK, `ingest_batch_id?`.

Constraints/invariants:

- Simulated readings require run, scenario, profile revision, and generator provenance.
- Imported records require dataset provenance and must not acquire actionable simulation run authority.
- Subsystem and unit/metric compatibility are validated against the profile.
- Unique deduplication can use `(run_id, source_ref, observed_at, subsystem, metric_key)` when source semantics permit; don't impose it where a generator can legitimately produce two same-time samples.

Indexes: `(spacecraft_id, observed_at)`, `(run_id, observed_at)`, `(run_id, subsystem, metric_key, observed_at)`, `(source_type, imported_dataset_id)`.

### `telemetry_gaps`

Missing samples have no numeric value, so they are not inserted into the numeric `telemetry_readings.value` column. This table records the absent observation: `id`, `spacecraft_id` FK, `run_id` FK (also the mission identifier), `scenario_id` FK, `subsystem`, `metric_key`, `unit`, `observed_at`, `received_at`, `profile_revision_id` FK, and `generator_revision`. A missing marker is exposed from `GET /runs/{run_id}/telemetry-gaps` and in the matching WebSocket batch with `value: null`, `quality: MISSING`, and `sensor_validity: false`.

### `imported_datasets` (optional research ingestion)

Fields: `id`, `name`, `source_description`, `source_uri_or_citation?`, `license?`, `checksum?`, `schema_version`, `imported_by` FK users, `imported_at`, `metadata` JSON, `status`. Imported provenance is required for all rows sourced from the dataset. This table does not imply a real telemetry ingestion capability.

### `anomaly_events`

Fields: `id`, `spacecraft_id` FK, `run_id?` FK, `subsystem`, `metric_key`, `detected_at`, `detector_kind` (`RULE|MODEL`), `detector_ref`, `severity` (`INFO|LOW|MEDIUM|HIGH`), `status` (`OPEN|ACKNOWLEDGED|RESOLVED|FALSE_POSITIVE`), `evidence` JSON, `source_type`, `profile_revision_id?` FK, `created_at`, `updated_at`.

`source_type` ensures imported-data anomalies remain non-actionable. Indexes `(run_id, detected_at)`, `(spacecraft_id, status, detected_at)`.

### `anomaly_readings`

Join table: `anomaly_id` FK, `reading_id` FK; composite PK `(anomaly_id, reading_id)`. Supports explicit many-to-many evidence windows.

### `model_versions`

Fields: `id`, `name`, `task` (`ANOMALY_DETECTION|FAULT_CLASSIFICATION|RISK_ESTIMATION`), `framework`, `artifact_ref`, `checksum`, `feature_pipeline_version`, `training_dataset_ref`, `training_data_source_type`, `metrics` JSON, `status` (`REGISTERED|VALIDATED|ACTIVE|RETIRED|REJECTED`), `created_by` FK users, `created_at`, `validated_at?`, `metadata` JSON. Training-stage states such as draft/trained are kept in the offline experiment workflow; only registered artifacts enter this table.

Artifact references are controlled identifiers/paths under deployment policy, not arbitrary client-readable URLs. Preserve model and feature-pipeline versions for every inference record.

### `model_evaluation_records` (implementation extension)

The model-registration endpoint stores a metrics snapshot in this table and also retains it in `model_versions.metrics`. Fields: `id`, `model_version_id` FK, `dataset_ref`, `split_manifest_ref?`, `metrics` JSON, `created_at`. This is registration/evaluation metadata only; it is not evidence that ASTRA-X trained or independently validated the model.

### `fault_diagnoses`

Fields: `id`, `anomaly_id` FK, `status` (`CANDIDATES|UNKNOWN|INSUFFICIENT_DATA`), `hypotheses` JSON, `feature_pipeline_version?`, `model_version_id?` FK, `evidence` JSON, `created_at`, `created_by` nullable/service principal.

A diagnosis can represent rules-based reasoning without a model FK. Scores and their semantics are retained per hypothesis.

### `predictions`

Fields: `id`, `spacecraft_id` FK, `run_id?` FK, `subsystem`, `target`, `horizon` JSON, `value?`, `unit?`, `risk_score?`, `score_semantics?`, `status` (`AVAILABLE|INSUFFICIENT_DATA|UNAVAILABLE`), `input_window` JSON, `feature_pipeline_version`, `model_version_id` FK, `created_at`.

Index `(run_id, subsystem, created_at)`. Prediction is advisory and not an action authorization.

### `recovery_plans`

Fields: `id`, `spacecraft_id` FK, `run_id` FK, `anomaly_id?` FK, `diagnosis_id?` FK, `status`, `action_catalog_revision`, `rationale`, `evidence` JSON, `safety_checks` JSON, `proposed_at`, `expires_at?`, `created_by` FK/service principal, `approved_by?` FK users, `approval_at?`, `rejection_reason?`, `created_at`, `updated_at`.

Plan state transitions must be recorded in audit events. A plan for a simulated run references only simulated evidence. The policy service rechecks preconditions at approval and execution time.

### `recovery_actions`

Fields: `id`, `plan_id` FK, `ordinal`, `action_id`, `target_subsystem`, `parameters` JSON, `status` (`PENDING|RUNNING|SUCCEEDED|FAILED|ABORTED`), `started_at?`, `completed_at?`, `simulated_effect` JSON, `verification_result` JSON, `error_code?`, `created_at`, `updated_at`.

Unique `(plan_id, ordinal)`. Action parameters are validated by the versioned allowlist catalog. The executor is simulation-only.

### `audit_events`

Append-only fields: `id`, `actor_type` (`USER|SERVICE`), `actor_user_id?` FK, `action`, `entity_type`, `entity_id`, `spacecraft_id?` FK, `run_id?` FK, `correlation_id`, `request_id?`, `outcome` (`SUCCESS|DENIED|FAILED`), `reason?`, `details` JSON, `occurred_at`.

Index `(run_id, occurred_at)`, `(entity_type, entity_id, occurred_at)`, `(actor_user_id, occurred_at)`. Do not store credentials, access tokens, or unrestricted raw payloads.

### `run_events`

Durable event log for WebSocket resumption: `id` UUID/event ID PK, `run_id` FK, `sequence` integer, `event_type`, `schema_version`, `occurred_at`, `correlation_id`, `payload` JSON. Unique `(run_id, sequence)`, index `(run_id, sequence)`. Persist before publication. Retention may be bounded only if the API can signal resync and provide current snapshots.

### `idempotency_records` (recommended)

Fields: `id`, `key`, `actor_scope`, `request_hash`, `response_status`, `response_body` JSON, `created_at`, `expires_at`. Unique `(actor_scope, key)`. Reusing a key with a different hash is a conflict.

## 3. Relationships

```text
users 1 ── * simulation_profiles
spacecraft 1 ── * simulation_profiles
spacecraft 1 ── * scenarios
simulation_profiles 1 ── * scenarios
scenarios 1 ── * simulation_runs
simulation_runs 1 ── * telemetry_readings
simulation_runs 1 ── * telemetry_gaps
spacecraft 1 ── * telemetry_readings
imported_datasets 1 ── * telemetry_readings (imported rows only)
telemetry_readings * ── * anomaly_events (via anomaly_readings)
anomaly_events 1 ── * fault_diagnoses
model_versions 1 ── * fault_diagnoses
model_versions 1 ── * predictions
simulation_runs 1 ── * recovery_plans
anomaly_events 0..1 ── * recovery_plans
fault_diagnoses 0..1 ── * recovery_plans
recovery_plans 1 ── * recovery_actions
simulation_runs 1 ── * run_events
users 0..1 ── * audit_events; simulation_runs 0..1 ── * audit_events
```

## 4. Data lifecycle and consistency

- Archive rather than cascade-delete spacecraft, profiles, runs, models, and records referenced by audit or inference history.
- A scenario snapshots a specific profile revision; each run snapshots scenario/profile/seed.
- Telemetry and run events are append-oriented. Corrections should be represented by quality/status or superseding records, not silent historical rewrites.
- Recovery state changes, action result, and corresponding audit event should be committed in one transaction where possible. If externalized later, use an outbox pattern.
- Store run event sequence allocation transactionally per run to avoid duplicates.
- Use SQLAlchemy migrations for schema changes. Test against SQLite and PostgreSQL for portability-sensitive constraints and JSON behavior.
- Alembic's `alembic_version` table is migration metadata, not a domain entity. Empty databases are initialized from the baseline revision. At startup, an unversioned non-empty database is stamped only after metadata comparison finds no schema differences; mismatches fail closed without applying DDL.
- Startup and `/health/ready` require the database revision to match the migration head. Back up existing data before starting a new application version. The baseline downgrade intentionally refuses to drop the schema.
- Define retention/export policies for large telemetry/event tables before production-like use; never remove evidence needed to explain a recovery decision.

## 5. Indexing and query patterns

Prioritize spacecraft/time-range dashboard reads, run/subsystem/metric chart reads, open anomaly lists, plan status, and event replay by run sequence. Validate query plans with representative synthetic data before adding complex partitioning. Initial project scale does not justify premature time-series database adoption.

## 6. Schema invariants to test

1. `SIMULATED` telemetry cannot be persisted without a valid run/scenario/profile association.
2. `IMPORTED_DATASET` telemetry cannot be associated with an executable recovery plan.
3. A recovery action always belongs to a plan and uses an allowlisted action ID/revision.
4. Event sequence is unique and ordered per run.
5. A profile revision referenced by a scenario/run is immutable.
6. Every executed/blocked/approved/rejected plan transition has an audit event.

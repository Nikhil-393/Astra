# ASTRA-X API Contract

**Base path:** `/api/v1`  
**Contract version:** 1.0  
**Transport:** JSON over HTTP; WebSocket at `/api/v1/ws`  
**Authority:** REST is the durable source of truth. WebSocket is an ordered notification stream.

## 1. Common conventions

- JSON uses `snake_case`; timestamps are RFC 3339 UTC strings.
- IDs are UUID strings unless otherwise stated.
- Enumerations are uppercase strings.
- `spacecraft_id`, `run_id`, `scenario_id`, profile revision, source provenance, and model version are included wherever relevant.
- Collection responses are paginated with `items`, `next_cursor` (nullable), and `limit`. Clients must use server-issued cursors.
- State-changing requests accept an optional `Idempotency-Key` header. The server stores its result for a documented retention window and rejects key reuse with a different request body.
- Successful mutations return an `X-Request-ID` response header; responses with a defined `request_id` body field also include it there. Authorization failures do not disclose inaccessible objects.
- API consumers must not infer safety approval from a successful HTTP response alone; inspect the returned plan/action state.
- REST routes are versioned under `/api/v1`. Local development may omit the bearer token and is treated as a researcher; configured deployments use role-specific tokens and return `401` if no valid token is supplied. The simulator ingestion credential is separate from user authentication.

### Error envelope

```json
{
  "error": {
    "code": "STATE_CONFLICT",
    "message": "The run cannot be paused from its current state.",
    "request_id": "uuid",
    "details": [{"field": "status", "reason": "expected RUNNING"}]
  }
}
```

Expected status classes: `400` malformed request, `401` unauthenticated, `403` unauthorized, `404` not found, `409` state/idempotency conflict, `413` configured request-body limit exceeded, `422` semantic validation or safety-gate rejection, `429` rate limit, `500` unexpected server failure. Server errors must not return success-shaped data.

## 2. Shared enums

```text
Subsystem: POWER | THERMAL | COMMUNICATION | PROPULSION
DataSourceType: SIMULATED | IMPORTED_DATASET
DataQuality: VALID | SUSPECT | INVALID | MISSING
RunStatus: QUEUED | RUNNING | PAUSED | COMPLETED | STOPPED | FAILED
PlanStatus: PROPOSED | BLOCKED | PENDING_APPROVAL | APPROVED | REJECTED |
            EXECUTING | VERIFIED | FAILED | ABORTED | CANCELLED | INCOMPLETE
DiagnosisStatus: CANDIDATES | UNKNOWN | INSUFFICIENT_DATA
ActionStatus: PENDING | RUNNING | SUCCEEDED | FAILED | ABORTED | INCOMPLETE
```

## 3. Resource contracts

### Spacecraft

`Spacecraft`: `{id, name, description, status, created_at, updated_at, archived_at}`  
Status is `ACTIVE` or `ARCHIVED`. Subsystems are the fixed supported enum; subsystem metric configuration belongs to a versioned simulation profile rather than hard-coded spacecraft telemetry assumptions.

### Scenario and profile

`Scenario`: `{id, spacecraft_id, name, description, profile_revision_id, seed, step_policy, operating_profile, faults, status, created_at}`  
`step_policy`: `{mode, interval_seconds, max_steps}`; values are validated positive finite integers/numbers and are simulation scheduling parameters, not hardware rates.
`operating_profile` contains synthetic-only configurable signal/noise controls. `faults[]` entries contain `{fault_id, subsystem, metric_key, fault_type, severity, injection_step, parameters, expected_detection, ground_truth_labels}`. Injection steps are zero-based. The scenario `seed` is reused by all generators/faults for reproducible values.
Simulator profiles must select at least one supported metric from each of the four subsystems, and each selected metric must use the simulator catalog unit. See `docs/TELEMETRY_SIMULATOR.md` for the synthetic metric catalog, equations, noise assumptions, and fault parameter rules.

`SimulationProfile`: `{id, spacecraft_id, revision, status, source_policy, metric_definitions, synthetic_limits, detector_policy, fdir_policy, created_at, created_by}`.

`source_policy`: `SIMULATED_ONLY` or `SIMULATED_WITH_READ_ONLY_IMPORTS`. Neither setting makes imported records actionable.

`metric_definitions[]`: `{subsystem, metric_key, unit, description}`.  
`synthetic_limits[]`: `{metric_key, unit, lower_bound?, upper_bound?, rule_id, provenance, enabled}`. Bounds are authored for the synthetic scenario; the API does not provide spacecraft defaults. The profile validator rejects incompatible units and invalid bound ordering. Missing bounds mean no corresponding bound rule.

`fdir_policy`: `{autonomous_simulation_enabled, approval_required, permitted_action_ids[], confidence_policy_ref, rate_limit_policy_ref, operating_mode?, minimum_diagnosis_confidence?, diagnosis_ambiguity_margin?, cooldown_steps?, max_evidence_age_steps?, execution_timeout_seconds?, verification_window_steps?, approval_timeout_seconds?}`. `operating_mode` is derived from the two flags: both false is `MONITOR_ONLY`, approval required only is `HUMAN_APPROVED`, and autonomous enabled only is `AUTONOMOUS_SIMULATED`; enabling both flags or supplying a conflicting mode is invalid. The policy defaults are software validation settings, not spacecraft operating thresholds. `permitted_action_ids` must be unique catalog IDs. Imported data cannot enable execution.

Profile creation request:

```json
{
  "source_policy": "SIMULATED_ONLY",
  "metric_definitions": [
    {"subsystem": "POWER", "metric_key": "profile-defined-key", "unit": "profile-defined-unit", "description": "Optional"}
  ],
  "synthetic_limits": [
    {"metric_key": "profile-defined-key", "unit": "profile-defined-unit", "lower_bound": null, "upper_bound": null, "rule_id": "profile-rule-id", "provenance": "authored synthetic scenario configuration", "enabled": true}
  ],
  "detector_policy": {},
  "fdir_policy": {
    "autonomous_simulation_enabled": false,
    "approval_required": true,
    "permitted_action_ids": [],
    "confidence_policy_ref": "versioned-policy-id",
    "rate_limit_policy_ref": "versioned-policy-id",
    "minimum_diagnosis_confidence": 0.8,
    "diagnosis_ambiguity_margin": 0.1,
    "cooldown_steps": 5,
    "max_evidence_age_steps": 5,
    "execution_timeout_seconds": 30,
    "verification_window_steps": 3,
    "approval_timeout_seconds": 300
  }
}
```

The profile policy values shown here are software defaults for the synthetic FDIR workflow; they are not recommended spacecraft limits. The null bounds and strings above are placeholders, not operational thresholds. Omitted optional bounds mean the corresponding rule is not configured. The server validates nested policy schemas and may return `422` for unknown fields or unsupported policies.

### Telemetry

`TelemetryReading`: `{id, spacecraft_id, run_id?, scenario_id?, subsystem, metric_key, value, unit, observed_at, received_at, quality, source_type, source_ref, profile_revision_id?, generator_revision?}`.

- `SIMULATED` requires `run_id`, `scenario_id`, and generator/profile provenance.
- `IMPORTED_DATASET` requires an import/dataset `source_ref`, has no actionable run authority, and is read-only for FDIR.
- `value` must be finite. `unit` must match the applicable metric definition.

### Anomaly, diagnosis, prediction

`AnomalyEvent`: `{id, spacecraft_id, run_id?, subsystem, metric_key, detected_at, detector_kind, detector_ref, severity, status, evidence, reading_ids[]}`. `detector_kind`: `RULE` or `MODEL`. Severity: `INFO | LOW | MEDIUM | HIGH`; severity is application prioritization, not spacecraft criticality.

`FaultDiagnosis`: `{id, anomaly_id, status, hypotheses[], evidence_reading_ids[], feature_pipeline_version?, model_version_id?, created_at}`. Each hypothesis is `{fault_class, score?, score_semantics?, confidence?, rationale}`. Scores are not interchangeable across models. Unknown and insufficient-data outcomes are valid.

`Prediction`: `{id, spacecraft_id, run_id?, subsystem, target, horizon, value?, unit?, risk_score?, score_semantics?, status, input_window, feature_pipeline_version, model_version_id, created_at}`. `status` may be `AVAILABLE`, `INSUFFICIENT_DATA`, or `UNAVAILABLE`. It is an estimate, not a guarantee or certified time-to-failure.

### Recovery plan and action

`RecoveryPlan`: `{id, spacecraft_id, run_id, anomaly_id?, diagnosis_id?, status, action_catalog_revision, rationale, evidence_reading_ids[], safety_checks[], proposed_at, expires_at?, created_by, approved_by?, approval_at?, rejection_reason?}`.

`RecoveryAction`: `{id, plan_id, action_id, target_subsystem, parameters, status, started_at?, completed_at?, simulated_effect?, verification_result?, error_code?}`. Current catalog actions have no caller-supplied parameters; action parameters are server-created and empty. `simulated_effect` records only the in-process synthetic profile overlay and observations.

Action state: `PENDING | RUNNING | SUCCEEDED | FAILED | ABORTED | INCOMPLETE`. Action IDs refer to a fixed server-side catalog revision. No API accepts arbitrary executable commands, scripts, URLs, or external device addresses.

## 4. REST endpoints

### Spacecraft and profiles

| Method and path | Request | Response |
|---|---|---|
| `GET /spacecraft` | Query: `cursor?`, `limit?`, `status?` | `Page<Spacecraft>` |
| `POST /spacecraft` | `{name, description?}` | `201 Spacecraft` |
| `GET /spacecraft/{spacecraft_id}` | — | `Spacecraft` |
| `PATCH /spacecraft/{spacecraft_id}` | `{name?, description?}` | `Spacecraft` |
| `POST /spacecraft/{spacecraft_id}/archive` | `{}` | `Spacecraft` |
| `GET /spacecraft/{spacecraft_id}/profiles` | Query: `cursor?`, `limit?` | `Page<SimulationProfile>` |
| `POST /spacecraft/{spacecraft_id}/profiles` | Profile creation request defined above | `201 SimulationProfile` with server-assigned revision and `DRAFT` status |
| `GET /profiles/{profile_revision_id}` | — | `SimulationProfile` |
| `PATCH /profiles/{profile_revision_id}` | Same profile fields, all optional; `DRAFT` only | Updated `SimulationProfile` |
| `POST /profiles/{profile_revision_id}/activate` | `{}` | `200 SimulationProfile` with `ACTIVE` status |

Profile revisions may be edited only while `DRAFT`; activation validates the full profile and makes that revision immutable. Creating a revised profile does not silently alter an existing run. A scenario may reference only an `ACTIVE` profile revision. Role: researcher may create/edit; administrator controls shared deployment policy.

### Scenarios and runs

| Method and path | Request | Response |
|---|---|---|
| `GET /spacecraft/{spacecraft_id}/scenarios` | Query: `cursor?`, `limit?` | `Page<Scenario>` |
| `POST /spacecraft/{spacecraft_id}/scenarios` | `{name, description?, profile_revision_id, seed, step_policy, operating_profile?, faults?}`; profile must be `ACTIVE` | `201 Scenario` |
| `GET /scenarios/{scenario_id}` | — | `Scenario` |
| `POST /scenarios/{scenario_id}/runs` | `{}` | `202 {run_id, status, request_id}` |
| `GET /runs/{run_id}` | — | `Run` including status, timestamps, seed, scenario/profile refs |
| `POST /runs/{run_id}/start` | `{}` | `202 Run` |
| `POST /runs/{run_id}/pause` | `{}` | `200 Run` |
| `POST /runs/{run_id}/resume` | `{}` | `202 Run` |
| `POST /runs/{run_id}/stop` | `{reason?}` | `200 Run` |
| `PATCH /runs/{run_id}/simulation-speed` | `{speed_multiplier}` (greater than 0 and at most 50) | `200 {run_id, status, speed_multiplier, step_index}` |
| `POST /runs/{run_id}/reset` | `{}`; original run must be terminal | `202 {run_id, status, request_id}` for a new queued run using the original scenario and seed |
| `GET /runs/{run_id}/telemetry-gaps` | `cursor?`, `limit?` | `Page<TelemetryGap>`; missing samples have no invented numeric value |
| `GET /simulator/presets` | — | `ScenarioPreset[]`; template seed and active profile are caller-supplied |

Creation of a run records the scenario/profile/seed snapshot. Run lifecycle transitions are validated server-side; invalid transitions return `409 STATE_CONFLICT`.
Starting a run starts the synthetic generator; each step is stored and emitted as a `telemetry.batch` event. Generation stops at `max_steps`. Speed affects wall-clock pacing, not simulated-time increments. Reset creates a new run instead of deleting prior telemetry or events.

### Telemetry and monitoring results

| Method and path | Request/query | Response |
|---|---|---|
| `GET /spacecraft/{spacecraft_id}/telemetry` | `run_id?`, `subsystem?`, `metric_key?`, `from?`, `to?`, `cursor?`, `limit?` | `Page<TelemetryReading>` |
| `POST /runs/{run_id}/telemetry:ingest` | `{readings: TelemetryInput[]}`; simulator/internal service credential only | `202 {accepted, rejected, request_id}`; invalid batch details are explicit |
| `GET /spacecraft/{spacecraft_id}/anomalies` | `run_id?`, `status?`, `from?`, `to?`, `cursor?`, `limit?` | `Page<AnomalyEvent>` |
| `GET /anomalies/{anomaly_id}` | — | `AnomalyEvent` with evidence references |
| `GET /anomalies/{anomaly_id}/diagnosis` | — | `FaultDiagnosis` or `404` if not available |
| `GET /spacecraft/{spacecraft_id}/predictions` | `run_id?`, `subsystem?`, `from?`, `to?`, `cursor?`, `limit?` | `Page<Prediction>` |

Telemetry input shape: `{subsystem, metric_key, value, unit, observed_at, quality, source_type, source_ref, profile_revision_id?, generator_revision}`. For this run-scoped ingestion endpoint `source_type` must be `SIMULATED`, `generator_revision` is required, and the simulator service must provide the separate `X-Simulator-Token` credential. The server verifies run/profile/metric/unit association; client-supplied source fields do not independently authorize actions. Ingestion response is `{accepted: integer, rejected: [{index, code, message}], request_id}`. Simulator-generated rows expose `mission_id` (same UUID as `run_id`) and `sensor_validity`; `quality` is retained independently. A missing sample has a `TelemetryGap` record and a null-valued WebSocket sample, not a fabricated numeric reading.

### Recovery and audit

| Method and path | Request | Response |
|---|---|---|
| `POST /runs/{run_id}/recovery-plans` | `{anomaly_id?, diagnosis_id?}` | `201 RecoveryPlan`; plan is proposed and safety-checked, not implicitly executed |
| `GET /recovery-plans/{plan_id}` | — | `RecoveryPlan` including checks and actions |
| `GET /recovery-policies` | — | `{catalog_revision, execution_scope: "VIRTUAL_SIMULATOR_ONLY", operating_modes[], actions[]}` |
| `POST /recovery-plans/{plan_id}/approve` | `{comment?}` | `200 RecoveryPlan`; approver role, plan expiry, and current safety conditions validated |
| `POST /recovery-plans/{plan_id}/reject` | `{reason}` | `200 RecoveryPlan` |
| `POST /recovery-plans/{plan_id}/execute` | `{}` | `202 RecoveryPlan`; only eligible simulation plan; fails closed otherwise |
| `POST /recovery-plans/{plan_id}/cancel` | `{reason?}` | `200 RecoveryPlan`; only before irreversible simulated transition/terminal state |
| `GET /recovery-plans/{plan_id}/actions` | `cursor?`, `limit?` | `Page<RecoveryAction>` |
| `GET /runs/{run_id}/recovery-plans` | `cursor?`, `limit?` | `Page<RecoveryPlan>` |
| `GET /recovery-history` | `spacecraft_id?`, `run_id?`, `subsystem?`, `status?`, `cursor?`, `limit?` | `Page<RecoveryPlan>` |
| `GET /audit-events` | `run_id?`, `entity_type?`, `entity_id?`, `from?`, `to?`, `cursor?`, `limit?` | `Page<AuditEvent>` |

Plan creation returns `BLOCKED` when any required check fails, `PENDING_APPROVAL` for human mode, or `APPROVED` when the configured simulated-autonomy policy and catalog eligibility permit it. `APPROVED` does not start the simulator action: an authorized researcher/admin must call `POST /recovery-plans/{plan_id}/execute`, which revalidates safety and queues the action for a subsequent run step. Human approval is a separate approver role and cannot be performed by the plan creator. Safety checks run at proposal and are refreshed at approval/execution. Approval or execution against imported data is always rejected.

The fixed catalog revision is `astra-x-simulation-recovery-v1`. Action IDs are `POWER_SAVE_MODE`, `POWER_SHED_NONCRITICAL_LOAD`, `THERMAL_SIMULATED_LOAD_REDUCTION`, `THERMAL_BACKUP_COOLING`, `COMMUNICATION_RETRY`, `COMM_REDUNDANT_LINK_SWITCH`, `PROPULSION_SIMULATED_SAFE_MODE`, and `PROPULSION_SIMULATED_ISOLATION`. Effects modify only that run's synthetic operating-profile overlay. Verification compares valid synthetic target-metric median absolute deltas over a configured step window; it is a simulation metric, not proof of physical stabilization. `INCOMPLETE` is used when the simulator lacks sufficient valid samples or ends before verification. Stopping an executing run aborts its pending/running recovery. If verification fails or is incomplete, actions marked rollback-supported restore their captured pre-action run overlay; non-reversible actions are not restored. Run-stop aborts do not currently invoke rollback.

### Models, intelligence, and health

| Method and path | Request | Response |
|---|---|---|
| `GET /models` | `task?`, `status?`, `cursor?`, `limit?` | `Page<ModelVersion>` |
| `GET /models/{model_version_id}` | — | `ModelVersion` metadata (not arbitrary artifact contents) |
| `POST /models` | `{name, task, artifact_ref, checksum, feature_pipeline_version, training_dataset_ref, metrics}` | `201 ModelVersion` with server-assigned `REGISTERED` status; researcher/admin |
| `POST /models/{model_version_id}/activate` | No body | `200 ModelVersion`; administrator only |
| `GET /intelligence/status` | — | `IntelligenceModelStatus` |
| `POST /intelligence/runs/{run_id}/anomaly-detection` | `{subsystem, model_version_id?}` | `IntelligenceInferenceResult` |
| `POST /intelligence/runs/{run_id}/failure-prediction` | `{subsystem, horizon_steps, model_version_id?}`; horizon 1–10000 steps | `IntelligenceInferenceResult` |
| `POST /intelligence/anomalies/{anomaly_id}/diagnosis` | `{model_version_id?}` | `IntelligenceInferenceResult` |
| `GET /health/live` | — | `{status: "ok"}` if process is responsive |
| `GET /health/ready` | — | dependency readiness; non-ready uses non-2xx |

Model registration accepts a relative `artifact_ref` inside the configured local model-artifact directory and verifies its SHA-256 checksum. Offline ASTRA-X training registers models with persisted evaluation metrics and a complete-run chronological split manifest. Activation requires a registered model, evaluation record, split manifest, simulated training provenance, and a passing checksum verification; activation is not a claim of flight validation. Model loading is restricted to that local artifact directory and verifies the checksum before deserialization.

`IntelligenceModelStatus` is `{pipeline_status, feature_pipeline_version, models[]}`. Each model item reports its identity, task, subsystem, algorithm, registry status, artifact availability, runtime availability, framework, and creation time. `pipeline_status` is `READY` only if at least one active model has an available artifact and runtime; otherwise it is `NO_ACTIVE_MODEL`.

`IntelligenceInferenceResult` is `{status, task, model_status, model_version_id, feature_pipeline_version, input_window, outputs, score_semantics, generated_at, warnings[]}`. `status` is `AVAILABLE`, `INSUFFICIENT_DATA`, `UNAVAILABLE`, or `FAILED`. When there is no active compatible model, outputs are empty and status is `UNAVAILABLE`; incompatible model horizons are also unavailable. Inference never substitutes a fabricated score. Anomaly outputs contain the score, `is_anomaly`, explanations, and an optional persisted anomaly-event ID; prediction outputs contain the configured step horizon, risk score, and explanations; diagnosis outputs contain ranked synthetic fault-class hypotheses. Risk scores and classifier scores are not calibrated flight probabilities.

Successful inference that persists a result also appends its matching `anomaly.detected`, `prediction.generated`, or `diagnosis.completed` event to the run stream. The WebSocket envelope and nested payload follow Section 6 below.

Training is an offline CLI operation, not a long-running REST request. Only completed `SIMULATED_ONLY` runs train ASTRA-X subsystem models. The NASA SMAP/MSL loader and benchmark evaluation are offline and generic: benchmark channels are not mapped to ASTRA-X subsystems and cannot activate ASTRA-X subsystem inference models. No route accepts model-produced action code; inference has no recovery authority.

## 5. WebSocket contract

Connect to `/api/v1/ws?run_id={uuid}&after_sequence={integer}` with an authenticated session. Browser clients should use the `astra-x-auth` WebSocket subprotocol followed by a role bearer token as the second subprotocol value; do not place the bearer token in the query string or URL. The server authorizes access to the run. `after_sequence` is inclusive cursor semantics: server sends events with `sequence > after_sequence`. If retention has expired or a gap cannot be filled, server emits `stream.resync_required` and client fetches the run snapshot and relevant REST collections.

The authoritative event envelope and payload schemas are defined in this document's section 6.

Envelope:

```json
{
  "event_id": "uuid",
  "schema_version": "1.0",
  "event_type": "telemetry.batch",
  "occurred_at": "RFC3339 UTC",
  "spacecraft_id": "uuid",
  "run_id": "uuid",
  "sequence": 12,
  "correlation_id": "uuid",
  "payload": {}
}
```

Sequences are monotonically increasing per run. `event_id` is globally unique. Clients deduplicate by `event_id`, detect gaps by sequence, and do not assume event delivery is exactly once.

On single-process API startup, a persisted `RUNNING` run is finalized as `FAILED` with reason `PROCESS_RESTART_INTERRUPTED`. Its replay stream receives a `simulation.status` event whose `previous_status` is `RUNNING`; an audit record is also persisted. A `PAUSED` run is not considered interrupted and can be resumed.

## 6. WebSocket event payloads

| Event type | `payload` |
|---|---|
| `simulation.status` | `{status, previous_status?, reason?, simulated_at?, step_index?}` |
| `telemetry.batch` | `{source_type: "SIMULATED", profile_revision_id, generator_revision, readings: [{id, mission_id, subsystem, metric_key, value: number|null, unit, observed_at, quality, sensor_validity}]}` |
| `anomaly.detected` | `{anomaly: AnomalyEvent}` |
| `diagnosis.completed` | `{diagnosis: FaultDiagnosis}` |
| `prediction.generated` | `{prediction: Prediction}` |
| `recovery.plan.updated` | `{plan_id, status, safety_checks, reason?}` |
| `recovery.action.updated` | `{action: RecoveryAction}` |
| `system.health` | `{component, status: "HEALTHY"|"DEGRADED"|"UNAVAILABLE", code?, message?}` |
| `stream.resync_required` | `{requested_after_sequence, earliest_available_sequence, snapshot_url}` |
| `stream.error` | `{code, message, retryable}` |

For server-originated connection errors that cannot use a run envelope, send `{event_type:"stream.error", schema_version:"1.0", payload:{...}}` and close with an appropriate WebSocket status. Do not send secrets or raw stack traces.

## 7. Security, limits, and compatibility

- Authenticate REST and WebSocket clients; authorize object access and role-sensitive actions on every request.
- Enforce maximum page/batch sizes, query time windows, payload size, and per-user request rates in deployment configuration. The starter API reads `MAX_QUERY_RANGE_DAYS`, `MAX_REQUEST_BODY_BYTES`, and `RATE_LIMIT_PER_MINUTE`; the default query range is a software resource limit, not a spacecraft operating threshold. The current rate limiter is process-local and must be replaced with a shared store when deploying multiple workers.
- Validate numbers as finite, IDs as UUIDs, timestamps as UTC-compatible, and metric-unit agreement against the selected profile.
- Do not allow arbitrary database queries, filesystem paths, remote artifact URLs without allowlisting, external command destinations, or user-supplied executable model code.
- Additive response fields are compatible within `1.x`; enum/meaning changes require a versioned migration and documented compatibility plan.
- API documentation generated from schemas must match these contracts; contract tests should cover representative success, invalid input, authorization, conflict, and safety-block paths.

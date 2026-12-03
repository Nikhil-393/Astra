export type SubsystemKey = "POWER" | "THERMAL" | "COMMUNICATION" | "PROPULSION";
export type RunStatus = "QUEUED" | "RUNNING" | "PAUSED" | "COMPLETED" | "STOPPED" | "FAILED";
export type PlanStatus =
  | "PROPOSED"
  | "BLOCKED"
  | "PENDING_APPROVAL"
  | "APPROVED"
  | "REJECTED"
  | "EXECUTING"
  | "VERIFIED"
  | "FAILED"
  | "ABORTED"
  | "CANCELLED"
  | "INCOMPLETE";

export interface TelemetryPoint {
  timestamp: string;
  value: number;
}

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
  limit: number;
}

export interface Spacecraft {
  id: string;
  name: string;
  description: string | null;
  status: string;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
}

export interface MetricDefinition {
  subsystem: SubsystemKey;
  metric_key: string;
  unit: string;
  description?: string | null;
}

export interface FdirPolicy {
  autonomous_simulation_enabled: boolean;
  approval_required: boolean;
  permitted_action_ids: string[];
  confidence_policy_ref: string;
  rate_limit_policy_ref: string;
  operating_mode?: "MONITOR_ONLY" | "HUMAN_APPROVED" | "AUTONOMOUS_SIMULATED";
  minimum_diagnosis_confidence?: number;
  diagnosis_ambiguity_margin?: number;
  cooldown_steps?: number;
  max_evidence_age_steps?: number;
  execution_timeout_seconds?: number;
  verification_window_steps?: number;
  approval_timeout_seconds?: number;
}

export interface SimulationProfile {
  id: string;
  spacecraft_id: string;
  revision: number;
  status: "DRAFT" | "ACTIVE" | "RETIRED";
  source_policy: "SIMULATED_ONLY" | "SIMULATED_WITH_READ_ONLY_IMPORTS";
  metric_definitions: MetricDefinition[];
  synthetic_limits: Array<Record<string, unknown>>;
  detector_policy: Record<string, unknown>;
  fdir_policy: FdirPolicy;
  created_at: string;
  created_by: string | null;
  activated_at: string | null;
}

export interface FaultInjection {
  fault_id: string;
  subsystem: SubsystemKey;
  metric_key: string;
  fault_type: string;
  severity: string;
  injection_step: number;
  parameters: Record<string, number>;
  expected_detection: {
    expected_detected: boolean;
    detection_window_steps?: number | null;
    expected_detector?: string | null;
    rationale?: string | null;
  };
  ground_truth_labels: string[];
}

export interface OperatingProfile {
  noise_scale: number;
  electrical_load: number;
  solar_scale: number;
  thermal_load: number;
  thermal_bias_c: number;
  communication_link_quality: number;
  propulsion_activity: number;
}

export interface ScenarioPreset {
  preset_id: string;
  name: string;
  description: string;
  faults: FaultInjection[];
  operating_profile: OperatingProfile;
}

export interface Scenario {
  id: string;
  spacecraft_id: string;
  name: string;
  description: string | null;
  profile_revision_id: string;
  seed: string | number;
  step_policy: { mode: string; interval_seconds: number; max_steps: number };
  operating_profile: OperatingProfile;
  faults: FaultInjection[];
  status: string;
  created_at: string;
}

export interface SimulationRun {
  id: string;
  scenario_id: string;
  spacecraft_id: string;
  profile_revision_id: string;
  status: RunStatus;
  seed: string | number;
  started_at: string | null;
  ended_at: string | null;
  simulated_at: string | null;
  step_index: number;
  terminal_reason: string | null;
  created_at: string;
  updated_at: string;
}

export interface TelemetryReading {
  id: string;
  spacecraft_id: string;
  run_id: string | null;
  scenario_id: string | null;
  subsystem: SubsystemKey;
  metric_key: string;
  value: number | null;
  unit: string;
  observed_at: string;
  received_at: string;
  quality: "VALID" | "SUSPECT" | "INVALID" | "MISSING";
  source_type: "SIMULATED" | "IMPORTED_DATASET";
  source_ref: string;
  profile_revision_id: string | null;
  generator_revision: string | null;
  sensor_validity: boolean;
  mission_id: string | null;
}

export interface AnomalyEvent {
  id: string;
  spacecraft_id: string;
  run_id: string | null;
  subsystem: SubsystemKey;
  metric_key: string;
  detected_at: string;
  detector_kind: "RULE" | "MODEL";
  detector_ref: string;
  severity: string;
  status: string;
  evidence: Record<string, unknown>;
  reading_ids: string[];
}

export interface FaultHypothesis {
  fault_class: string;
  score: number | null;
  score_semantics: string | null;
  confidence: number | null;
  rationale: string | null;
}

export interface FaultDiagnosis {
  id: string;
  anomaly_id: string;
  status: "CANDIDATES" | "UNKNOWN" | "INSUFFICIENT_DATA";
  hypotheses: FaultHypothesis[];
  evidence_reading_ids: string[];
  feature_pipeline_version: string | null;
  model_version_id: string | null;
  created_at: string;
}

export interface Prediction {
  id: string;
  spacecraft_id: string;
  run_id: string | null;
  subsystem: SubsystemKey;
  target: string;
  horizon: Record<string, unknown>;
  value: number | null;
  unit: string | null;
  risk_score: number | null;
  score_semantics: string | null;
  status: string;
  input_window: Record<string, unknown>;
  feature_pipeline_version: string;
  model_version_id: string;
  created_at: string;
}

export interface IntelligenceModel {
  id: string;
  task: string;
  subsystem?: string | null;
  algorithm?: string | null;
  status: string;
  artifact_available: boolean;
  runtime_available: boolean;
  framework?: string | null;
  created_at: string;
}

export interface IntelligenceStatus {
  pipeline_status: "READY" | "NO_ACTIVE_MODEL";
  feature_pipeline_version: string;
  models: IntelligenceModel[];
}

export interface InferenceResult {
  status: "AVAILABLE" | "INSUFFICIENT_DATA" | "UNAVAILABLE" | "FAILED";
  task: string;
  model_status: string;
  model_version_id: string | null;
  feature_pipeline_version: string;
  input_window: Record<string, unknown> | null;
  outputs: Record<string, unknown>;
  score_semantics: string | null;
  generated_at: string;
  warnings: string[];
}

export interface RecoveryAction {
  id: string;
  plan_id: string;
  action_id: string;
  target_subsystem: SubsystemKey;
  parameters: Record<string, unknown>;
  status: "PENDING" | "RUNNING" | "SUCCEEDED" | "FAILED" | "ABORTED" | "INCOMPLETE";
  started_at: string | null;
  completed_at: string | null;
  simulated_effect: Record<string, unknown> | null;
  verification_result: Record<string, unknown> | null;
  error_code: string | null;
}

export interface SafetyCheck {
  check_id: string;
  result: "PASS" | "BLOCK" | "NOT_APPLICABLE";
  reason: string;
  evaluated_at: string;
}

export interface RecoveryPlan {
  id: string;
  spacecraft_id: string;
  run_id: string;
  anomaly_id: string | null;
  diagnosis_id: string | null;
  status: PlanStatus;
  action_catalog_revision: string;
  rationale: string;
  evidence_reading_ids: string[];
  safety_checks: SafetyCheck[];
  proposed_at: string;
  expires_at: string | null;
  created_by: string | null;
  approved_by: string | null;
  approval_at: string | null;
  rejection_reason: string | null;
  fault_assessment: Record<string, unknown>;
  recommendations: Array<Record<string, unknown>>;
  operating_mode: string;
  actions: RecoveryAction[];
}

export interface RecoveryCatalog {
  catalog_revision: string;
  execution_scope: "VIRTUAL_SIMULATOR_ONLY";
  operating_modes: string[];
  actions: Array<{
    action_id: string;
    subsystem: SubsystemKey;
    description: string;
    risk: string;
    requires_human_approval: boolean;
    autonomous_eligible: boolean;
    rollback_supported: boolean;
    timeout_seconds: number;
    cooldown_steps: number;
    max_executions_per_run: number;
    supported_fault_classes: string[];
  }>;
}

export interface AuditEvent {
  id: string;
  actor_type: string;
  actor_user_id: string | null;
  action: string;
  entity_type: string;
  entity_id: string;
  spacecraft_id: string | null;
  run_id: string | null;
  correlation_id: string;
  request_id: string | null;
  outcome: string;
  reason: string | null;
  details: Record<string, unknown>;
  occurred_at: string;
}

export interface ApiEventEnvelope<TPayload = unknown> {
  event_id: string;
  schema_version: string;
  event_type:
    | "simulation.status"
    | "telemetry.batch"
    | "anomaly.detected"
    | "diagnosis.completed"
    | "prediction.generated"
    | "recovery.plan.updated"
    | "recovery.action.updated"
    | "system.health"
    | "stream.resync_required"
    | "stream.error";
  occurred_at: string;
  spacecraft_id: string;
  run_id: string;
  sequence: number;
  correlation_id: string;
  payload: TPayload;
}

import { apiBaseUrl } from "./config";
import type {
  AnomalyEvent,
  AuditEvent,
  FaultDiagnosis,
  InferenceResult,
  IntelligenceStatus,
  OperatingProfile,
  Page,
  Prediction,
  RecoveryCatalog,
  RecoveryPlan,
  Scenario,
  ScenarioPreset,
  SimulationProfile,
  SimulationRun,
  Spacecraft,
  SubsystemKey,
  TelemetryReading,
} from "../types/mission";

export type AuthRole = "researcher" | "approver" | "admin";

const sessionTokens: Partial<Record<AuthRole, string>> = {};

export function setSessionApiToken(role: AuthRole, token: string): void {
  const normalized = token.trim();
  if (normalized) sessionTokens[role] = normalized;
  else delete sessionTokens[role];
}

export interface ApiErrorEnvelope {
  error?: {
    code?: string;
    message?: string;
    request_id?: string;
    details?: Array<{ field: string; reason: string }>;
  };
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code?: string,
    readonly details?: Array<{ field: string; reason: string }>,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function getToken(role: AuthRole): string | undefined {
  return sessionTokens[role];
}

export function apiTokenFor(role: AuthRole): string | undefined {
  return getToken(role);
}

export async function apiRequest<T>(
  path: string,
  options: {
    method?: string;
    body?: unknown;
    role?: AuthRole;
    idempotencyKey?: string;
    signal?: AbortSignal;
  } = {},
): Promise<T> {
  const headers = new Headers({ Accept: "application/json" });
  if (options.body !== undefined) headers.set("Content-Type", "application/json");
  if (options.idempotencyKey) headers.set("Idempotency-Key", options.idempotencyKey);
  const token = getToken(options.role ?? "researcher");
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(`${apiBaseUrl}${path}`, {
    method: options.method ?? "GET",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    signal: options.signal,
  });
  if (!response.ok) {
    let payload: ApiErrorEnvelope & { detail?: unknown } = {};
    try {
      payload = (await response.json()) as typeof payload;
    } catch {
      // Some proxies return an empty or non-JSON error body.
    }
    const detailMessage =
      typeof payload.detail === "string" ? payload.detail : undefined;
    const message = payload.error?.message ?? detailMessage ?? `Request failed with HTTP ${response.status}.`;
    throw new ApiError(message, response.status, payload.error?.code, payload.error?.details);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

function queryString(values: Record<string, string | number | undefined>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  const search = params.toString();
  return search ? `?${search}` : "";
}

export interface HealthResponse {
  status: "ok";
}

export function getHealth(): Promise<HealthResponse> {
  return apiRequest("/health/live");
}

export function listSpacecraft(): Promise<Page<Spacecraft>> {
  return apiRequest("/spacecraft?limit=100&status=ACTIVE");
}

export function listProfiles(spacecraftId: string): Promise<Page<SimulationProfile>> {
  return apiRequest(`/spacecraft/${spacecraftId}/profiles?limit=100`);
}

export function listScenarios(spacecraftId: string): Promise<Page<Scenario>> {
  return apiRequest(`/spacecraft/${spacecraftId}/scenarios?limit=100`);
}

export function createSpacecraft(name: string, description: string): Promise<Spacecraft> {
  return apiRequest("/spacecraft", {
    method: "POST",
    body: { name, description },
    idempotencyKey: crypto.randomUUID(),
  });
}

export function createProfile(
  spacecraftId: string,
  body: {
    source_policy: "SIMULATED_ONLY";
    metric_definitions: SimulationProfile["metric_definitions"];
    synthetic_limits: [];
    detector_policy: Record<string, unknown>;
    fdir_policy: SimulationProfile["fdir_policy"];
  },
): Promise<SimulationProfile> {
  return apiRequest(`/spacecraft/${spacecraftId}/profiles`, {
    method: "POST",
    body,
    idempotencyKey: crypto.randomUUID(),
  });
}

export function activateProfile(profileId: string): Promise<SimulationProfile> {
  return apiRequest(`/profiles/${profileId}/activate`, {
    method: "POST",
    body: {},
    idempotencyKey: crypto.randomUUID(),
  });
}

export function listPresets(): Promise<ScenarioPreset[]> {
  return apiRequest("/simulator/presets");
}

export function createScenario(
  spacecraftId: string,
  body: {
    name: string;
    description?: string;
    profile_revision_id: string;
    seed: number;
    step_policy: { mode: string; interval_seconds: number; max_steps: number };
    operating_profile: OperatingProfile;
    faults: ScenarioPreset["faults"];
  },
): Promise<Scenario> {
  return apiRequest(`/spacecraft/${spacecraftId}/scenarios`, {
    method: "POST",
    body,
    idempotencyKey: crypto.randomUUID(),
  });
}

export async function createRun(scenarioId: string): Promise<SimulationRun> {
  const created = await apiRequest<{ run_id: string }>("/scenarios/" + scenarioId + "/runs", {
    method: "POST",
    body: {},
    idempotencyKey: crypto.randomUUID(),
  });
  return getRun(created.run_id);
}

export function getRun(runId: string): Promise<SimulationRun> {
  return apiRequest(`/runs/${runId}`);
}

export function startRun(runId: string): Promise<SimulationRun> {
  return apiRequest(`/runs/${runId}/start`, {
    method: "POST",
    body: {},
    idempotencyKey: crypto.randomUUID(),
  });
}

export function pauseRun(runId: string): Promise<SimulationRun> {
  return apiRequest(`/runs/${runId}/pause`, {
    method: "POST",
    body: {},
    idempotencyKey: crypto.randomUUID(),
  });
}

export function resumeRun(runId: string): Promise<SimulationRun> {
  return apiRequest(`/runs/${runId}/resume`, {
    method: "POST",
    body: {},
    idempotencyKey: crypto.randomUUID(),
  });
}

export function stopRun(runId: string): Promise<SimulationRun> {
  return apiRequest(`/runs/${runId}/stop`, {
    method: "POST",
    body: {},
    idempotencyKey: crypto.randomUUID(),
  });
}

export async function resetRun(runId: string): Promise<SimulationRun> {
  const created = await apiRequest<{ run_id: string }>(`/runs/${runId}/reset`, {
    method: "POST",
    body: {},
    idempotencyKey: crypto.randomUUID(),
  });
  return getRun(created.run_id);
}

export interface NASAChannelSummary {
  dataset: "SMAP" | "MSL";
  channel_id: string;
  train_samples: number;
  test_samples: number;
  anomaly_sequences: number[][];
}

export interface NASAChannelData {
  dataset: "SMAP" | "MSL";
  channel_id: string;
  source: string;
  unit: null;
  train_samples: number;
  test_samples: number;
  timestamp_method: string;
  subsystem_mapping: null;
  warning: string;
  readings: Array<{ index: number; timestamp: null; source: string; dataset: string; channel_id: string; value: number; unit: null; is_real_telemetry: boolean; anomaly_label: number | null }>;
}

export function getNASAStatus(): Promise<{ status: string; reason?: string; channel_count?: number; datasets?: string[]; warning?: string }> {
  return apiRequest("/nasa/status");
}

export function listNASAChannels(dataset?: "SMAP" | "MSL"): Promise<{ items: NASAChannelSummary[]; count: number; subsystem_mapping: null }> {
  return apiRequest(`/nasa/channels${dataset ? `?dataset=${dataset}` : ""}`);
}

export function getNASAChannel(channelId: string): Promise<NASAChannelData> {
  return apiRequest(`/nasa/channels/${encodeURIComponent(channelId)}`);
}

export function evaluateNASABenchmark(dataset?: "SMAP" | "MSL"): Promise<Record<string, unknown>> {
  return apiRequest(`/nasa/evaluate${dataset ? `?dataset=${dataset}` : ""}`, {
    method: "POST",
  });
}

export function getTelemetry(
  spacecraftId: string,
  runId: string,
  filters: { subsystem?: SubsystemKey; metric_key?: string; limit?: number } = {},
): Promise<Page<TelemetryReading>> {
  return apiRequest(
    `/spacecraft/${spacecraftId}/telemetry${queryString({ run_id: runId, subsystem: filters.subsystem, metric_key: filters.metric_key, limit: filters.limit ?? 500 })}`,
  );
}

export function getAnomalies(spacecraftId: string, runId?: string): Promise<Page<AnomalyEvent>> {
  return apiRequest(`/spacecraft/${spacecraftId}/anomalies${queryString({ run_id: runId, limit: 100 })}`);
}

export function getPredictions(spacecraftId: string, runId?: string): Promise<Page<Prediction>> {
  return apiRequest(`/spacecraft/${spacecraftId}/predictions${queryString({ run_id: runId, limit: 100 })}`);
}

export function getIntelligenceStatus(): Promise<IntelligenceStatus> {
  return apiRequest("/intelligence/status");
}

export function requestAnomalyDetection(runId: string, subsystem: SubsystemKey): Promise<InferenceResult> {
  return apiRequest(`/intelligence/runs/${runId}/anomaly-detection`, {
    method: "POST",
    body: { subsystem },
    idempotencyKey: crypto.randomUUID(),
  });
}

export function requestFailurePrediction(
  runId: string,
  subsystem: SubsystemKey,
  horizonSteps: number,
): Promise<InferenceResult> {
  return apiRequest(`/intelligence/runs/${runId}/failure-prediction`, {
    method: "POST",
    body: { subsystem, horizon_steps: horizonSteps },
    idempotencyKey: crypto.randomUUID(),
  });
}

export function requestDiagnosis(anomalyId: string): Promise<InferenceResult> {
  return apiRequest(`/intelligence/anomalies/${anomalyId}/diagnosis`, {
    method: "POST",
    body: {},
    idempotencyKey: crypto.randomUUID(),
  });
}

export function getDiagnosis(anomalyId: string): Promise<FaultDiagnosis> {
  return apiRequest(`/anomalies/${anomalyId}/diagnosis`);
}

export function getRecoveryCatalog(): Promise<RecoveryCatalog> {
  return apiRequest("/recovery-policies");
}

export function getRecoveryHistory(runId?: string): Promise<Page<RecoveryPlan>> {
  return apiRequest(`/recovery-history${queryString({ run_id: runId, limit: 100 })}`);
}

export function createRecoveryPlan(runId: string, anomalyId: string): Promise<RecoveryPlan> {
  return apiRequest(`/runs/${runId}/recovery-plans`, {
    method: "POST",
    body: { anomaly_id: anomalyId },
    idempotencyKey: crypto.randomUUID(),
  });
}

export function approveRecoveryPlan(planId: string): Promise<RecoveryPlan> {
  return apiRequest(`/recovery-plans/${planId}/approve`, {
    method: "POST",
    role: "approver",
    body: { comment: "Operator approval via ASTRA-X Mission Control." },
    idempotencyKey: crypto.randomUUID(),
  });
}

export function executeRecoveryPlan(planId: string): Promise<RecoveryPlan> {
  return apiRequest(`/recovery-plans/${planId}/execute`, {
    method: "POST",
    body: {},
    idempotencyKey: crypto.randomUUID(),
  });
}

export function getAuditEvents(runId?: string): Promise<Page<AuditEvent>> {
  return apiRequest(`/audit-events${queryString({ run_id: runId, limit: 100 })}`);
}

export interface ModelVersion {
  id: string;
  name: string;
  task: string;
  framework: string | null;
  feature_pipeline_version: string;
  training_dataset_ref: string;
  training_data_source_type: string | null;
  metrics: Record<string, unknown>;
  status: string;
  created_at: string;
  validated_at: string | null;
  metadata: Record<string, unknown>;
}

export function listModels(): Promise<Page<ModelVersion>> {
  return apiRequest("/models?limit=100");
}

export function setSimulationSpeed(runId: string, speedMultiplier: number): Promise<{ run_id: string; status: string; speed_multiplier: number; step_index: number }> {
  return apiRequest(`/runs/${runId}/simulation-speed`, {
    method: "PATCH",
    body: { speed_multiplier: speedMultiplier },
    idempotencyKey: crypto.randomUUID(),
  });
}

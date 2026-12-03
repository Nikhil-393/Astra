import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ApiError, apiTokenFor } from "../api/client";
import {
  getAnomalies,
  getAuditEvents,
  getIntelligenceStatus,
  getPredictions,
  getRecoveryCatalog,
  getRecoveryHistory,
  getRun,
  getTelemetry,
  listModels,
  listPresets,
  listProfiles,
  listScenarios,
  listSpacecraft,
} from "../api/client";
import { connectToRun } from "../api/websocket";
import type {
  AnomalyEvent,
  ApiEventEnvelope,
  AuditEvent,
  FaultDiagnosis,
  IntelligenceStatus,
  InferenceResult,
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
import type { ModelVersion } from "../api/client";

type SocketStatus = "idle" | "connecting" | "connected" | "reconnecting" | "resyncing" | "disconnected";

interface MissionContextValue {
  spacecraft: Spacecraft[];
  profiles: SimulationProfile[];
  scenarios: Scenario[];
  presets: ScenarioPreset[];
  models: ModelVersion[];
  intelligenceStatus: IntelligenceStatus | null;
  recoveryCatalog: RecoveryCatalog | null;
  selectedSpacecraftId: string;
  selectedScenarioId: string;
  selectedSubsystem: SubsystemKey | "ALL";
  currentRun: SimulationRun | null;
  telemetry: TelemetryReading[];
  anomalies: AnomalyEvent[];
  diagnoses: FaultDiagnosis[];
  predictions: Prediction[];
  recoveryPlans: RecoveryPlan[];
  auditEvents: AuditEvent[];
  streamEvents: ApiEventEnvelope[];
  socketStatus: SocketStatus;
  loading: boolean;
  dataLoading: boolean;
  error: string | null;
  setSelectedSpacecraftId: (id: string) => void;
  setSelectedScenarioId: (id: string) => void;
  setSelectedSubsystem: (subsystem: SubsystemKey | "ALL") => void;
  setCurrentRun: (run: SimulationRun | null) => void;
  refreshConfiguration: (spacecraftId?: string) => Promise<void>;
  refreshMission: () => Promise<void>;
  refreshRun: () => Promise<void>;
  refreshRecovery: () => Promise<void>;
  reportError: (message: string | null) => void;
  dismissError: () => void;
}

const MissionContext = createContext<MissionContextValue | null>(null);

function stored(key: string): string {
  try {
    return window.localStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}

function persist(key: string, value: string | null): void {
  try {
    if (value) window.localStorage.setItem(key, value);
    else window.localStorage.removeItem(key);
  } catch {
    // The mission remains usable for the current page session when storage is disabled.
  }
}

function uniqueById<T extends { id: string }>(items: T[]): T[] {
  const seen = new Set<string>();
  return items.filter((item) => {
    if (seen.has(item.id)) return false;
    seen.add(item.id);
    return true;
  });
}

function pages<T>(value: Page<T>): T[] {
  return value.items;
}

export function MissionProvider({ children }: { children: ReactNode }) {
  const [spacecraft, setSpacecraft] = useState<Spacecraft[]>([]);
  const [profiles, setProfiles] = useState<SimulationProfile[]>([]);
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [presets, setPresets] = useState<ScenarioPreset[]>([]);
  const [models, setModels] = useState<ModelVersion[]>([]);
  const [intelligenceStatus, setIntelligenceStatus] = useState<IntelligenceStatus | null>(null);
  const [recoveryCatalog, setRecoveryCatalog] = useState<RecoveryCatalog | null>(null);
  const [selectedSpacecraftId, setSpacecraftIdState] = useState(() => stored("astra-x.spacecraft"));
  const [selectedScenarioId, setScenarioIdState] = useState(() => stored("astra-x.scenario"));
  const [selectedSubsystem, setSelectedSubsystem] = useState<SubsystemKey | "ALL">("ALL");
  const [currentRun, setCurrentRunState] = useState<SimulationRun | null>(null);
  const [telemetry, setTelemetry] = useState<TelemetryReading[]>([]);
  const [anomalies, setAnomalies] = useState<AnomalyEvent[]>([]);
  const [diagnoses, setDiagnoses] = useState<FaultDiagnosis[]>([]);
  const [predictions, setPredictions] = useState<Prediction[]>([]);
  const [recoveryPlans, setRecoveryPlans] = useState<RecoveryPlan[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>([]);
  const [streamEvents, setStreamEvents] = useState<ApiEventEnvelope[]>([]);
  const [socketStatus, setSocketStatus] = useState<SocketStatus>("idle");
  const [loading, setLoading] = useState(true);
  const [dataLoading, setDataLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [credentialVersion, setCredentialVersion] = useState(0);
  const sequenceRef = useRef(0);
  const eventIdsRef = useRef(new Set<string>());
  const currentRunRef = useRef<SimulationRun | null>(null);

  const setCurrentRun = useCallback((run: SimulationRun | null) => {
    setCurrentRunState(run);
    currentRunRef.current = run;
    sequenceRef.current = 0;
    eventIdsRef.current.clear();
    persist("astra-x.run", run?.id ?? null);
    setStreamEvents([]);
  }, []);

  const setSelectedSpacecraftId = useCallback((id: string) => {
    setSpacecraftIdState(id);
    persist("astra-x.spacecraft", id);
    setCurrentRun(null);
  }, [setCurrentRun]);

  const setSelectedScenarioId = useCallback((id: string) => {
    setScenarioIdState(id);
    persist("astra-x.scenario", id);
  }, []);

  const refreshConfiguration = useCallback(async (requestedSpacecraftId?: string) => {
    setError(null);
    try {
      const [spacecraftResult, presetResult, modelResult, intelligenceResult, catalogResult] = await Promise.all([
        listSpacecraft(),
        listPresets(),
        listModels(),
        getIntelligenceStatus(),
        getRecoveryCatalog(),
      ]);
      const vehicles = pages(spacecraftResult);
      setSpacecraft(vehicles);
      setPresets(presetResult);
      setModels(pages(modelResult));
      setIntelligenceStatus(intelligenceResult);
      setRecoveryCatalog(catalogResult);
      const persistedId = requestedSpacecraftId ?? selectedSpacecraftId ?? stored("astra-x.spacecraft");
      const chosenId = vehicles.some((item) => item.id === persistedId) ? persistedId : (vehicles[0]?.id ?? "");
      if (chosenId !== selectedSpacecraftId) {
        setSpacecraftIdState(chosenId);
        persist("astra-x.spacecraft", chosenId || null);
        setCurrentRun(null);
      }
      if (!chosenId) {
        setProfiles([]);
        setScenarios([]);
        setScenarioIdState("");
        return;
      }
      const [profileResult, scenarioResult] = await Promise.all([
        listProfiles(chosenId),
        listScenarios(chosenId),
      ]);
      const profileItems = pages(profileResult);
      const scenarioItems = pages(scenarioResult);
      setProfiles(profileItems);
      setScenarios(scenarioItems);
      const savedScenario = stored("astra-x.scenario");
      const chosenScenario = scenarioItems.some((item) => item.id === savedScenario)
        ? savedScenario
        : (scenarioItems[0]?.id ?? "");
      setScenarioIdState(chosenScenario);
      persist("astra-x.scenario", chosenScenario || null);
      const savedRun = stored("astra-x.run");
      if (savedRun) {
        try {
          const run = await getRun(savedRun);
          if (run.spacecraft_id === chosenId) {
            setCurrentRunState(run);
            currentRunRef.current = run;
          } else {
            setCurrentRun(null);
          }
        } catch (reason) {
          if (reason instanceof ApiError && reason.status === 404) {
            setCurrentRun(null);
          } else {
            throw reason;
          }
        }
      } else {
        setCurrentRun(null);
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to load ASTRA-X resources.");
      throw reason;
    } finally {
      setLoading(false);
    }
  }, [selectedSpacecraftId, setCurrentRun]);

  useEffect(() => {
    void refreshConfiguration().catch(() => undefined);
  }, [refreshConfiguration]);

  const refreshRun = useCallback(async () => {
    const runId = currentRunRef.current?.id;
    if (!runId) return;
    const updated = await getRun(runId);
    setCurrentRunState(updated);
    currentRunRef.current = updated;
  }, []);

  const refreshRecovery = useCallback(async () => {
    const runId = currentRunRef.current?.id;
    const [plansResult, auditResult] = await Promise.all([getRecoveryHistory(runId), getAuditEvents(runId)]);
    setRecoveryPlans(pages(plansResult));
    setAuditEvents(pages(auditResult));
  }, []);

  const refreshMission = useCallback(async () => {
    const run = currentRunRef.current;
    if (!run) {
      setTelemetry([]);
      setAnomalies([]);
      setDiagnoses([]);
      setPredictions([]);
      setRecoveryPlans([]);
      setAuditEvents([]);
      return;
    }
    setDataLoading(true);
    setError(null);
    try {
      const [updatedRun, telemetryResult, anomalyResult, predictionResult, planResult, auditResult] = await Promise.all([
        getRun(run.id),
        getTelemetry(run.spacecraft_id, run.id),
        getAnomalies(run.spacecraft_id, run.id),
        getPredictions(run.spacecraft_id, run.id),
        getRecoveryHistory(run.id),
        getAuditEvents(run.id),
      ]);
      setCurrentRunState(updatedRun);
      currentRunRef.current = updatedRun;
      setTelemetry(pages(telemetryResult).sort((a, b) => Date.parse(a.observed_at) - Date.parse(b.observed_at)));
      setAnomalies(pages(anomalyResult));
      setPredictions(pages(predictionResult));
      setRecoveryPlans(pages(planResult));
      setAuditEvents(pages(auditResult));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to load mission telemetry and history.");
      throw reason;
    } finally {
      setDataLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshMission().catch(() => undefined);
  }, [currentRun?.id, refreshMission]);

  useEffect(() => {
    if (!currentRun) return undefined;
    const timer = window.setInterval(() => {
      void refreshRun().catch((reason: unknown) => {
        setError(reason instanceof Error ? reason.message : "Unable to refresh simulation status.");
      });
    }, 5000);
    return () => window.clearInterval(timer);
  }, [currentRun?.id, refreshRun]);

  useEffect(() => {
    if (!currentRun || socketStatus === "connected") return undefined;
    const timer = window.setInterval(() => {
      void refreshMission().catch(() => undefined);
    }, 15000);
    return () => window.clearInterval(timer);
  }, [currentRun?.id, socketStatus, refreshMission]);

  const dispatchEvent = useCallback((event: ApiEventEnvelope) => {
    if (eventIdsRef.current.has(event.event_id)) return;
    eventIdsRef.current.add(event.event_id);
    if (eventIdsRef.current.size > 2000) {
      eventIdsRef.current = new Set(Array.from(eventIdsRef.current).slice(-1000));
    }
    sequenceRef.current = Math.max(sequenceRef.current, event.sequence);
    setStreamEvents((items) => [...items, event].slice(-250));

    const payload = (event.payload ?? {}) as Record<string, unknown>;
    if (event.event_type === "simulation.status") {
      const status = payload.status;
      if (typeof status === "string") {
        setCurrentRunState((run) => {
          if (!run || run.id !== event.run_id) return run;
          const next = { ...run, status: status as SimulationRun["status"] };
          currentRunRef.current = next;
          return next;
        });
      }
    } else if (event.event_type === "telemetry.batch" && Array.isArray(payload.readings)) {
      const readings = payload.readings.map((item) => {
        const reading = item as Record<string, unknown>;
        return {
          ...reading,
          spacecraft_id: event.spacecraft_id,
          run_id: event.run_id,
          scenario_id: currentRunRef.current?.scenario_id ?? null,
          received_at: event.occurred_at,
          source_type: "SIMULATED" as const,
          source_ref: "websocket",
          profile_revision_id: currentRunRef.current?.profile_revision_id ?? null,
          generator_revision: typeof payload.generator_revision === "string" ? payload.generator_revision : null,
          value: typeof reading.value === "number" ? reading.value : null,
          sensor_validity: reading.sensor_validity === true,
          mission_id: typeof reading.mission_id === "string" ? reading.mission_id : event.run_id,
        } as TelemetryReading;
      });
      setTelemetry((items) => uniqueById([...items, ...readings]).slice(-2000));
    } else if (event.event_type === "anomaly.detected" && payload.anomaly) {
      setAnomalies((items) => uniqueById([payload.anomaly as AnomalyEvent, ...items]));
    } else if (event.event_type === "prediction.generated" && payload.prediction) {
      setPredictions((items) => uniqueById([payload.prediction as Prediction, ...items]));
    } else if (event.event_type === "diagnosis.completed" && payload.diagnosis) {
      setDiagnoses((items) => uniqueById([payload.diagnosis as FaultDiagnosis, ...items]));
    } else if (event.event_type === "recovery.plan.updated" || event.event_type === "recovery.action.updated") {
      void refreshRecovery().catch((reason: unknown) => {
        setError(reason instanceof Error ? reason.message : "Unable to refresh recovery history.");
      });
    } else if (event.event_type === "stream.resync_required") {
      setSocketStatus("resyncing");
      void refreshMission().catch(() => undefined);
    }
  }, [refreshMission, refreshRecovery]);

  useEffect(() => {
    const runId = currentRun?.id;
    if (!runId) {
      setSocketStatus("idle");
      return undefined;
    }

    let stopped = false;
    let socket: WebSocket | null = null;
    let retryTimer = 0;
    let retryDelay = 1000;

    const connect = () => {
      if (stopped) return;
      setSocketStatus(sequenceRef.current === 0 ? "connecting" : "reconnecting");
      socket = connectToRun(
        runId,
        sequenceRef.current,
        (event) => {
          if (stopped || event.run_id !== runId) return;
          if (event.event_type === "stream.resync_required") {
            dispatchEvent(event);
            socket?.close(1013, "Replay requires resynchronization.");
            return;
          }
          dispatchEvent(event);
        },
        () => {
          if (!stopped) setSocketStatus("disconnected");
        },
        (event) => {
          if (stopped) return;
          if (event.code === 4401 || event.code === 4404) {
            setSocketStatus("disconnected");
            setError(event.reason || "WebSocket authorization or run lookup failed.");
            return;
          }
          setSocketStatus("reconnecting");
          retryTimer = window.setTimeout(connect, retryDelay);
          retryDelay = Math.min(15_000, retryDelay * 2);
        },
        apiTokenFor("researcher"),
      );
      socket.addEventListener("open", () => {
        if (!stopped) {
          retryDelay = 1000;
          setSocketStatus("connected");
        }
      });
    };

    connect();
    return () => {
      stopped = true;
      window.clearTimeout(retryTimer);
      socket?.close(1000, "Mission selection changed.");
    };
  }, [currentRun?.id, dispatchEvent, credentialVersion]);

  useEffect(() => {
    const updateCredentials = () => {
      setCredentialVersion((version) => version + 1);
      void refreshConfiguration()
        .then(refreshMission)
        .catch((reason: unknown) => {
          setError(reason instanceof Error ? reason.message : "Unable to reload mission data after credentials changed.");
        });
    };
    window.addEventListener("astra-x-credentials-updated", updateCredentials);
    return () => window.removeEventListener("astra-x-credentials-updated", updateCredentials);
  }, [refreshConfiguration, refreshMission]);

  const value = useMemo<MissionContextValue>(() => ({
    spacecraft,
    profiles,
    scenarios,
    presets,
    models,
    intelligenceStatus,
    recoveryCatalog,
    selectedSpacecraftId,
    selectedScenarioId,
    selectedSubsystem,
    currentRun,
    telemetry,
    anomalies,
    diagnoses,
    predictions,
    recoveryPlans,
    auditEvents,
    streamEvents,
    socketStatus,
    loading,
    dataLoading,
    error,
    setSelectedSpacecraftId,
    setSelectedScenarioId,
    setSelectedSubsystem,
    setCurrentRun,
    refreshConfiguration,
    refreshMission,
    refreshRun,
    refreshRecovery,
    reportError: setError,
    dismissError: () => setError(null),
  }), [
    spacecraft, profiles, scenarios, presets, models, intelligenceStatus, recoveryCatalog,
    selectedSpacecraftId, selectedScenarioId, selectedSubsystem, currentRun, telemetry,
    anomalies, diagnoses, predictions, recoveryPlans, auditEvents, streamEvents, socketStatus,
    loading, dataLoading, error, setSelectedSpacecraftId, setSelectedScenarioId, setCurrentRun,
    refreshConfiguration, refreshMission, refreshRun, refreshRecovery,
  ]);

  return <MissionContext.Provider value={value}>{children}</MissionContext.Provider>;
}

export function useMission(): MissionContextValue {
  const context = useContext(MissionContext);
  if (!context) throw new Error("useMission must be used within MissionProvider.");
  return context;
}

export function inferenceOutput<T>(result: InferenceResult, key: string): T | undefined {
  return result.outputs[key] as T | undefined;
}

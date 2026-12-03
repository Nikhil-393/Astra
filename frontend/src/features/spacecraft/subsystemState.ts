import type {
  AnomalyEvent,
  FaultInjection,
  RecoveryPlan,
  SubsystemKey,
  TelemetryReading,
} from "../../types/mission";

export type VisualHealth =
  | "HEALTHY"
  | "WARNING"
  | "CRITICAL"
  | "UNDER_REVIEW"
  | "RECOVERY_PROPOSED"
  | "UNDER_RECOVERY"
  | "RECOVERED"
  | "OFFLINE"
  | "UNAVAILABLE";

export const statusColor: Record<VisualHealth, string> = {
  HEALTHY: "#72b7a3",
  WARNING: "#d4ae69",
  CRITICAL: "#d87979",
  UNDER_REVIEW: "#c5a96f",
  RECOVERY_PROPOSED: "#82a7c7",
  UNDER_RECOVERY: "#69bed0",
  RECOVERED: "#91b5a1",
  OFFLINE: "#657587",
  UNAVAILABLE: "#657587",
};

export const subsystemLabels: Record<SubsystemKey, string> = {
  POWER: "POWER ARRAY",
  THERMAL: "THERMAL RADIATOR",
  COMMUNICATION: "COMMUNICATION",
  PROPULSION: "PROPULSION",
};

export interface SubsystemSnapshot {
  subsystem: SubsystemKey;
  health: VisualHealth;
  latestReading: TelemetryReading | null;
  anomaly: AnomalyEvent | null;
  injectedFault: FaultInjection | null;
  recoveryPlan: RecoveryPlan | null;
  detail: string;
}

const activePlanStatuses = new Set(["EXECUTING"]);

function latest<T>(items: T[], timestamp: (item: T) => string): T | null {
  return [...items].sort((a, b) => Date.parse(timestamp(b)) - Date.parse(timestamp(a)))[0] ?? null;
}

function latestInjection(faults: FaultInjection[], subsystem: SubsystemKey, stepIndex: number): FaultInjection | null {
  return faults
    .filter((fault) =>
      fault.subsystem === subsystem
        && stepIndex >= fault.injection_step
        && (fault.fault_type !== "SENSOR_SPIKE" || stepIndex === fault.injection_step),
    )
    .sort((a, b) => b.injection_step - a.injection_step)[0] ?? null;
}

function injectedFaultHealth(fault: FaultInjection): VisualHealth {
  if (fault.fault_type === "MISSING_TELEMETRY") return "OFFLINE";
  return fault.severity === "HIGH" || fault.severity === "CRITICAL" ? "CRITICAL" : "WARNING";
}

export function deriveSubsystemSnapshot(
  subsystem: SubsystemKey,
  readings: TelemetryReading[],
  anomalies: AnomalyEvent[],
  recoveryPlans: RecoveryPlan[],
  faults: FaultInjection[] = [],
  stepIndex = -1,
): SubsystemSnapshot {
  const subsystemReadings = readings.filter((reading) => reading.subsystem === subsystem);
  const latestTimestamp = Math.max(...subsystemReadings.map((reading) => Date.parse(reading.observed_at)), -Infinity);
  const latestReadings = subsystemReadings.filter((reading) => Date.parse(reading.observed_at) === latestTimestamp);
  const latestReading = latest(
    latestReadings.filter((reading) => reading.quality !== "VALID" || !reading.sensor_validity),
    (reading) => reading.observed_at,
  ) ?? latest(latestReadings, (reading) => reading.observed_at);
  const injectedFault = latestInjection(faults, subsystem, stepIndex);
  const latestAnomaly = latest(
    anomalies.filter((anomaly) => anomaly.subsystem === subsystem && anomaly.status === "OPEN"),
    (anomaly) => anomaly.detected_at,
  );
  const relevantPlans = recoveryPlans.filter((plan) =>
    plan.actions.some((action) => action.target_subsystem === subsystem)
      || (plan.actions.length === 0 && plan.fault_assessment.subsystem === subsystem),
  );
  const recoveryPlan = latest(relevantPlans, (plan) => plan.proposed_at);

  const planIsRecovering = recoveryPlan
    && (activePlanStatuses.has(recoveryPlan.status)
      || recoveryPlan.actions.some((action) => action.status === "RUNNING"));
  if (planIsRecovering) {
    return {
      subsystem,
      health: "UNDER_RECOVERY",
      latestReading,
      anomaly: latestAnomaly,
      injectedFault,
      recoveryPlan,
      detail: `${recoveryPlan.actions.find((action) => action.status === "RUNNING")?.action_id
        ?? recoveryPlan.actions[0]?.action_id
        ?? "Approved action"} · ${recoveryPlan.status.replace(/_/g, " ")}`,
    };
  }

  if (!latestReading) {
    if (injectedFault) {
      return {
        subsystem,
        health: injectedFaultHealth(injectedFault),
        latestReading,
        anomaly: latestAnomaly,
        injectedFault,
        recoveryPlan,
        detail: `Injected ${injectedFault.fault_type.toLowerCase().replace(/_/g, " ")} · ${injectedFault.severity} · step ${injectedFault.injection_step}.`,
      };
    }
    return {
      subsystem,
      health: "UNAVAILABLE",
      latestReading: null,
      anomaly: latestAnomaly,
      injectedFault: null,
      recoveryPlan,
      detail: "No telemetry has been recorded for this subsystem.",
    };
  }

  if (latestReading.quality === "MISSING" || latestReading.quality === "INVALID"
    || (!latestReading.sensor_validity && latestReading.quality !== "SUSPECT")) {
    if (injectedFault) {
      return {
        subsystem,
        health: injectedFaultHealth(injectedFault),
        latestReading,
        anomaly: latestAnomaly,
        injectedFault,
        recoveryPlan,
        detail: `Injected ${injectedFault.fault_type.toLowerCase().replace(/_/g, " ")} · ${injectedFault.severity} · step ${injectedFault.injection_step}.`,
      };
    }
    return {
      subsystem,
      health: "OFFLINE",
      latestReading,
      anomaly: latestAnomaly,
      injectedFault: null,
      recoveryPlan,
      detail: `Latest reading quality is ${latestReading.quality}; sensor validity is ${latestReading.sensor_validity ? "valid" : "invalid"}.`,
    };
  }

  const latestFaultTime = latestAnomaly ? Date.parse(latestAnomaly.detected_at) : -Infinity;
  const latestRecoveryTime = recoveryPlan
    ? Date.parse(recoveryPlan.actions.find((action) => action.completed_at)?.completed_at
      ?? recoveryPlan.approval_at
      ?? recoveryPlan.proposed_at)
    : -Infinity;
  const recovered = latestReading.quality === "VALID"
    && latestReading.sensor_validity
    && recoveryPlan?.status === "VERIFIED"
    && recoveryPlan.actions.some((action) => action.status === "SUCCEEDED")
    && latestFaultTime <= latestRecoveryTime;
  if (recovered) {
    return {
      subsystem,
      health: "RECOVERED",
      latestReading,
      anomaly: latestAnomaly,
      injectedFault,
      recoveryPlan,
      detail: `${recoveryPlan.actions.find((action) => action.status === "SUCCEEDED")?.action_id ?? "Recovery action"} verified`,
    };
  }

  if (latestAnomaly) {
    const critical = latestAnomaly.severity === "HIGH"
      || latestAnomaly.severity === "CRITICAL"
      || injectedFault?.severity === "HIGH"
      || injectedFault?.severity === "CRITICAL";
    return {
      subsystem,
      health: critical ? "CRITICAL" : "WARNING",
      latestReading,
      anomaly: latestAnomaly,
      injectedFault,
      recoveryPlan,
      detail: `${latestAnomaly.severity} anomaly on ${latestAnomaly.metric_key}.`,
    };
  }

  if (injectedFault) {
    return {
      subsystem,
      health: injectedFaultHealth(injectedFault),
      latestReading,
      anomaly: null,
      injectedFault,
      recoveryPlan,
      detail: `Injected ${injectedFault.fault_type.toLowerCase().replace(/_/g, " ")} · ${injectedFault.severity} · step ${injectedFault.injection_step}.`,
    };
  }

  if (recoveryPlan?.status === "PENDING_APPROVAL") {
    return {
      subsystem,
      health: "UNDER_REVIEW",
      latestReading,
      anomaly: null,
      injectedFault: null,
      recoveryPlan,
      detail: "Recovery recommendation is awaiting operator review.",
    };
  }

  if (recoveryPlan?.status === "PROPOSED" || recoveryPlan?.status === "APPROVED") {
    return {
      subsystem,
      health: "RECOVERY_PROPOSED",
      latestReading,
      anomaly: null,
      injectedFault: null,
      recoveryPlan,
      detail: recoveryPlan.status === "APPROVED"
        ? "Recovery is approved and waiting for the next simulator action step."
        : "Recovery recommendation is ready for operator review.",
    };
  }

  if (latestReading.quality === "SUSPECT" || recoveryPlan?.status === "FAILED"
    || recoveryPlan?.status === "INCOMPLETE" || recoveryPlan?.status === "BLOCKED"
    || recoveryPlan?.status === "REJECTED") {
    return {
      subsystem,
      health: "WARNING",
      latestReading,
      anomaly: null,
      injectedFault: null,
      recoveryPlan,
      detail: recoveryPlan?.status === "FAILED" || recoveryPlan?.status === "INCOMPLETE"
          || recoveryPlan?.status === "BLOCKED" || recoveryPlan?.status === "REJECTED"
        ? `Latest recovery plan ${recoveryPlan.status.toLowerCase()}.`
        : `Latest reading quality is ${latestReading.quality}.`,
    };
  }

  return {
    subsystem,
    health: "HEALTHY",
    latestReading,
    anomaly: null,
    injectedFault: null,
    recoveryPlan,
    detail: `Latest telemetry is ${latestReading.quality}; no open anomaly is recorded.`,
  };
}

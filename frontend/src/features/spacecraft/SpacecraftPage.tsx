import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { useMission } from "../../app/MissionContext";
import { Panel } from "../../components/Panel";
import { SectionHeading } from "../../components/SectionHeading";
import { StatusBadge } from "../../components/StatusBadge";
import type { PlanStatus, RecoveryPlan, SubsystemKey } from "../../types/mission";
import { RunControls } from "../shared/RunControls";
import { SourceNote } from "../shared/ReadinessState";
import { deriveSubsystemSnapshot, statusColor, subsystemLabels, type SubsystemSnapshot, type VisualHealth } from "./subsystemState";

const SpacecraftDigitalTwin = lazy(() =>
  import("./SpacecraftDigitalTwin").then((module) => ({ default: module.SpacecraftDigitalTwin })),
);

const subsystems: SubsystemKey[] = ["POWER", "THERMAL", "COMMUNICATION", "PROPULSION"];
const healthLabel: Record<VisualHealth, string> = {
  HEALTHY: "Healthy",
  WARNING: "Warning",
  CRITICAL: "Critical",
  UNDER_REVIEW: "Under review",
  RECOVERY_PROPOSED: "Recovery proposed",
  UNDER_RECOVERY: "Under recovery",
  RECOVERED: "Recovered",
  OFFLINE: "Offline",
  UNAVAILABLE: "Unavailable",
};

function replayPlanAt(plan: RecoveryPlan, timestamp: number): RecoveryPlan | null {
  if (Date.parse(plan.proposed_at) > timestamp) return null;
  const actions = plan.actions.map((action) => {
    const started = action.started_at !== null && Date.parse(action.started_at) <= timestamp;
    const completed = action.completed_at !== null && Date.parse(action.completed_at) <= timestamp;
    return {
      ...action,
      status: completed ? action.status : started ? "RUNNING" as const : "PENDING" as const,
      started_at: started ? action.started_at : null,
      completed_at: completed ? action.completed_at : null,
      simulated_effect: completed ? action.simulated_effect : null,
      verification_result: completed ? action.verification_result : null,
    };
  });
  const lastActionCompletion = Math.max(
    ...plan.actions.map((action) => action.completed_at ? Date.parse(action.completed_at) : -Infinity),
  );
  const planTerminalTime = Number.isFinite(lastActionCompletion)
    ? lastActionCompletion
    : Date.parse(plan.expires_at ?? plan.proposed_at);
  const terminal = planTerminalTime <= timestamp
    && ["VERIFIED", "FAILED", "INCOMPLETE", "ABORTED", "CANCELLED"].includes(plan.status);
  const actionStarted = actions.some((action) => action.status === "RUNNING" || action.status === "SUCCEEDED" || action.status === "FAILED");
  const approved = plan.approval_at !== null && Date.parse(plan.approval_at) <= timestamp;
  let status: PlanStatus = plan.status;
  if (!terminal) {
    if (actionStarted) status = "EXECUTING";
    else if (approved) status = "APPROVED";
    else if (plan.status === "VERIFIED" || plan.status === "FAILED" || plan.status === "INCOMPLETE") status = "APPROVED";
  }
  return {
    ...plan,
    status,
    approval_at: approved ? plan.approval_at : null,
    actions,
  };
}

function ReadingValue({ snapshot }: { snapshot: SubsystemSnapshot }) {
  const reading = snapshot.latestReading;
  return (
    <div className="mt-4 rounded-md border border-line bg-[#091522] p-3">
      <p className="eyebrow">LATEST TELEMETRY</p>
      {reading ? (
        <div className="mt-2 flex items-baseline justify-between gap-3">
          <span className="truncate font-mono text-lg text-slate-100">{reading.value ?? "—"} <small className="text-[10px] text-slate-500">{reading.unit}</small></span>
          <StatusBadge tone={reading.quality === "VALID" ? "success" : reading.quality === "SUSPECT" ? "warning" : "danger"}>{reading.quality}</StatusBadge>
        </div>
      ) : <p className="mt-2 text-xs text-muted">No recorded reading</p>}
      {reading && <p className="mt-2 font-mono text-[9px] text-slate-600">{new Date(reading.observed_at).toISOString()} · sensor {reading.sensor_validity ? "valid" : "invalid"}</p>}
    </div>
  );
}

export function SpacecraftPage() {
  const {
    spacecraft,
    selectedSpacecraftId,
    profiles,
    scenarios,
    selectedScenarioId,
    currentRun,
    telemetry,
    anomalies,
    recoveryPlans,
    selectedSubsystem,
    setSelectedSubsystem,
  } = useMission();
  const vehicle = spacecraft.find((item) => item.id === selectedSpacecraftId);
  const profile = profiles.find((item) => item.id === currentRun?.profile_revision_id)
    ?? profiles.find((item) => item.status === "ACTIVE");
  const scenario = scenarios.find((item) => item.id === (currentRun?.scenario_id ?? selectedScenarioId));
  const runTelemetry = telemetry.filter((reading) => reading.run_id === currentRun?.id);
  const runAnomalies = anomalies.filter((anomaly) => anomaly.run_id === currentRun?.id);
  const runPlans = recoveryPlans.filter((plan) => plan.run_id === currentRun?.id);
  const frames = useMemo(() => Array.from(new Set(runTelemetry.map((reading) => reading.observed_at)))
    .sort((a, b) => Date.parse(a) - Date.parse(b)), [runTelemetry]);
  const [replayIndex, setReplayIndex] = useState(-1);
  const [replaying, setReplaying] = useState(false);
  const [historicalView, setHistoricalView] = useState(false);

  useEffect(() => {
    setReplayIndex(-1);
    setHistoricalView(false);
    setReplaying(false);
  }, [currentRun?.id]);

  useEffect(() => {
    if (!replaying || frames.length < 2) return undefined;
    const timer = window.setInterval(() => {
      setReplayIndex((index) => {
        const next = index >= frames.length - 1 ? 0 : index + 1;
        if (next === frames.length - 1) setReplaying(false);
        return next;
      });
      setHistoricalView(true);
    }, 650);
    return () => window.clearInterval(timer);
  }, [replaying, frames.length]);

  const safeIndex = replayIndex < 0
    ? Math.max(0, frames.length - 1)
    : Math.max(0, Math.min(replayIndex, frames.length - 1));
  const replayTimestamp = frames[safeIndex];
  const visibleReadings = historicalView && replayTimestamp
    ? runTelemetry.filter((reading) => Date.parse(reading.observed_at) <= Date.parse(replayTimestamp))
    : runTelemetry;
  const visibleAnomalies = historicalView && replayTimestamp
    ? runAnomalies.filter((anomaly) => Date.parse(anomaly.detected_at) <= Date.parse(replayTimestamp))
    : runAnomalies;
  const visiblePlans = historicalView && replayTimestamp
    ? runPlans.map((plan) => replayPlanAt(plan, Date.parse(replayTimestamp))).filter((plan): plan is RecoveryPlan => plan !== null)
    : runPlans;
  const activeStepIndex = historicalView ? safeIndex : currentRun ? currentRun.step_index - 1 : -1;
  const snapshots = useMemo(() => Object.fromEntries(subsystems.map((subsystem) => [
    subsystem,
    deriveSubsystemSnapshot(subsystem, visibleReadings, visibleAnomalies, visiblePlans, scenario?.faults ?? [], activeStepIndex),
  ])) as Record<SubsystemKey, SubsystemSnapshot>, [visibleReadings, visibleAnomalies, visiblePlans, scenario?.faults, activeStepIndex]);
  const selectedSnapshot = snapshots[selectedSubsystem === "ALL" ? "POWER" : selectedSubsystem];
  const anomalyCount = visibleAnomalies.filter((anomaly) => anomaly.status === "OPEN").length;
  const injectionCount = scenario?.faults.filter((fault) =>
    activeStepIndex >= fault.injection_step
      && (fault.fault_type !== "SENSOR_SPIKE" || activeStepIndex === fault.injection_step),
  ).length ?? 0;

  const startReplay = () => {
    if (frames.length < 2) return;
    if (safeIndex >= frames.length - 1) setReplayIndex(0);
    setHistoricalView(true);
    setReplaying(true);
  };
  const returnLive = () => {
    setReplaying(false);
    setHistoricalView(false);
    setReplayIndex(frames.length - 1);
  };
  const selectSubsystem = (subsystem: SubsystemKey) => setSelectedSubsystem(subsystem);

  return (
    <div>
      <SectionHeading
        kicker="VEHICLE CONFIGURATION"
        title={vehicle?.name ?? "Virtual spacecraft"}
        description="Interactive procedural spacecraft model linked to the selected simulation run's recorded telemetry, anomalies, and recovery actions."
        action={<StatusBadge tone={vehicle ? "info" : "neutral"}>{vehicle?.status ?? "NO SPACECRAFT"}</StatusBadge>}
      />
      <SourceNote>All geometry is generated in Three.js. Component status and highlights derive from backend telemetry quality, anomaly records, and recovery plan/action state; no spacecraft limits or synthetic visual fault effects are assumed.</SourceNote>

      <div className="mt-5 grid gap-4 xl:grid-cols-[minmax(0,1.55fr)_minmax(290px,0.65fr)]">
        <Panel title="Spacecraft digital twin" description="Select a component to inspect its latest persisted mission evidence.">
          <Suspense fallback={<div className="grid min-h-[360px] place-items-center rounded-lg border border-line bg-[#071321] text-xs text-muted">Loading interactive spacecraft model…</div>}>
            <SpacecraftDigitalTwin
              snapshots={snapshots}
              selected={selectedSubsystem === "ALL" ? "POWER" : selectedSubsystem}
              onSelect={selectSubsystem}
            />
          </Suspense>
          <div className="mt-3 flex flex-wrap gap-2">
            {subsystems.map((subsystem) => {
              const snapshot = snapshots[subsystem];
              return (
                <button
                  type="button"
                  key={subsystem}
                  className={`flex min-w-[145px] flex-1 items-center justify-between gap-2 rounded-md border px-2.5 py-2 text-left ${selectedSubsystem === subsystem ? "border-cyan-300/30 bg-cyan-300/[0.05]" : "border-line bg-[#091522]"}`}
                  onClick={() => selectSubsystem(subsystem)}
                >
                  <span className="min-w-0">
                    <span className="block truncate text-[9px] text-slate-400">{subsystem}</span>
                    <span className="mt-1 block truncate text-[10px] font-medium" style={{ color: statusColor[snapshot.health] }}>{healthLabel[snapshot.health]}</span>
                  </span>
                  <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: statusColor[snapshot.health] }} />
                </button>
              );
            })}
          </div>
        </Panel>

        <div className="space-y-4">
          <Panel title={subsystemLabels[selectedSnapshot.subsystem]} description="Status evidence from this selected run">
            <div className="flex items-center justify-between gap-3">
              <span className="text-xs text-slate-400">{selectedSnapshot.subsystem.replace(/_/g, " ")}</span>
              <StatusBadge tone={selectedSnapshot.health === "HEALTHY" || selectedSnapshot.health === "RECOVERED" ? "success" : selectedSnapshot.health === "WARNING" || selectedSnapshot.health === "UNDER_REVIEW" ? "warning" : selectedSnapshot.health === "RECOVERY_PROPOSED" || selectedSnapshot.health === "UNDER_RECOVERY" ? "info" : selectedSnapshot.health === "CRITICAL" ? "danger" : "neutral"}>
                {healthLabel[selectedSnapshot.health]}
              </StatusBadge>
            </div>
            <p className="mt-3 text-[10px] leading-5 text-muted">{selectedSnapshot.detail}</p>
            <ReadingValue snapshot={selectedSnapshot} />
            {selectedSnapshot.anomaly && <div className="mt-3 rounded-md border border-amber-300/15 bg-amber-300/[0.035] p-3"><p className="eyebrow">OPEN ANOMALY</p><p className="mt-1 text-[10px] text-amber-100/80">{selectedSnapshot.anomaly.metric_key} · {selectedSnapshot.anomaly.severity} · {new Date(selectedSnapshot.anomaly.detected_at).toISOString()}</p></div>}
            {selectedSnapshot.injectedFault && <div className="mt-3 rounded-md border border-amber-300/15 bg-amber-300/[0.035] p-3"><p className="eyebrow">SCENARIO GROUND-TRUTH FAULT</p><p className="mt-1 text-[10px] text-amber-100/80">{selectedSnapshot.injectedFault.fault_type.replace(/_/g, " ")} · {selectedSnapshot.injectedFault.severity} · injection step {selectedSnapshot.injectedFault.injection_step}</p></div>}
            {selectedSnapshot.recoveryPlan && <div className="mt-3 rounded-md border border-cyan-300/15 bg-cyan-300/[0.035] p-3"><p className="eyebrow">RECOVERY</p><p className="mt-1 text-[10px] text-cyan-100/80">{selectedSnapshot.recoveryPlan.actions.find((action) => action.target_subsystem === selectedSnapshot.subsystem)?.action_id ?? "No selected action"} · {selectedSnapshot.recoveryPlan.status}</p></div>}
          </Panel>
          <Panel title="Mission context" description="Selected backend configuration and run">
            <div className="space-y-2.5 text-[10px]">
              <Row label="SPACECRAFT" value={vehicle?.name ?? "Not selected"} />
              <Row label="PROFILE REVISION" value={profile ? `${profile.revision} · ${profile.status}` : "No active profile"} />
              <Row label="SCENARIO" value={scenario?.name ?? "Not selected"} />
              <Row label="RUN STATUS" value={currentRun?.status ?? "No simulation run"} />
              <Row label="OPEN ANOMALIES" value={String(anomalyCount)} />
              <Row label="ACTIVE INJECTIONS" value={String(injectionCount)} />
            </div>
            <div className="mt-4"><RunControls /></div>
          </Panel>
        </div>
      </div>

      <Panel title="Historical mission replay" description="Scrub or play the persisted telemetry sequence for the selected run. The model state is recalculated from evidence available at that point in the run." className="mt-4">
        {frames.length > 0 ? (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="font-mono text-[10px] text-slate-300">{historicalView && replayTimestamp ? new Date(replayTimestamp).toISOString() : "LIVE / LATEST RECORDED STATE"}</p>
                <p className="mt-1 text-[9px] text-slate-500">{safeIndex + 1} of {frames.length} recorded telemetry frames · {visibleReadings.length} readings in view</p>
              </div>
              <div className="flex items-center gap-2">
                <button type="button" className="button-secondary px-3 py-1.5 text-[10px]" onClick={replaying ? () => setReplaying(false) : startReplay} disabled={frames.length < 2}>
                  {replaying ? "Pause replay" : "Play replay"}
                </button>
                {historicalView && <button type="button" className="button-secondary px-3 py-1.5 text-[10px]" onClick={returnLive}>Return to latest</button>}
              </div>
            </div>
            <input
              aria-label="Historical mission replay frame"
              type="range"
              min={0}
              max={Math.max(0, frames.length - 1)}
              value={safeIndex}
              onChange={(event) => {
                setReplaying(false);
                setHistoricalView(true);
                setReplayIndex(Number(event.target.value));
              }}
              className="w-full accent-cyan-300"
            />
            <div className="flex justify-between font-mono text-[8px] text-slate-600">
              <span>{frames[0] ? new Date(frames[0]).toISOString().slice(11, 19) + " UTC" : "—"}</span>
              <span>{frames[frames.length - 1] ? new Date(frames[frames.length - 1]).toISOString().slice(11, 19) + " UTC" : "—"}</span>
            </div>
          </div>
        ) : <p className="text-xs text-muted">No persisted telemetry frames are available for replay. Start a simulation to record a mission history.</p>}
      </Panel>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return <div className="flex items-center justify-between gap-3 border-b border-line/60 pb-2 last:border-0 last:pb-0"><span className="eyebrow">{label}</span><span className="max-w-[65%] truncate font-mono text-right text-slate-400">{value}</span></div>;
}

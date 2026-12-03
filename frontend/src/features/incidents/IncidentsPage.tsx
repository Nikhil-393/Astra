import { useMemo, useState } from "react";
import { useMission } from "../../app/MissionContext";
import { Icon } from "../../components/Icon";
import { Panel } from "../../components/Panel";
import { SectionHeading } from "../../components/SectionHeading";
import { StatusBadge } from "../../components/StatusBadge";
import type { SubsystemKey } from "../../types/mission";
import { FaultProgressionChart, RecoveryActionTimeline } from "./MissionVisualizations";

type TimelineItem = {
  id: string;
  timestamp: string;
  category: string;
  title: string;
  detail: string;
  tone: "cyan" | "amber" | "slate";
  subsystem?: SubsystemKey;
  severity?: string;
};

const subsystems: Array<SubsystemKey | "ALL"> = ["ALL", "POWER", "THERMAL", "COMMUNICATION", "PROPULSION"];

export function IncidentsPage() {
  const { currentRun, telemetry, anomalies, recoveryPlans, auditEvents, streamEvents, scenarios, selectedScenarioId, refreshMission, dataLoading } = useMission();
  const [subsystem, setSubsystem] = useState<SubsystemKey | "ALL">("ALL");
  const [severity, setSeverity] = useState("ALL");
  const scenario = scenarios.find((item) => item.id === (currentRun?.scenario_id ?? selectedScenarioId));

  const timeline = useMemo(() => {
    const items: TimelineItem[] = [];
    const streamedAnomalyIds = new Set<string>();
    for (const event of streamEvents) {
      const payload = (event.payload ?? {}) as Record<string, unknown>;
      if (event.event_type === "anomaly.detected" && payload.anomaly) {
        const anomaly = payload.anomaly as Record<string, unknown>;
        if (typeof anomaly.id === "string") streamedAnomalyIds.add(anomaly.id);
        items.push({
          id: `stream-${event.event_id}`,
          timestamp: event.occurred_at,
          category: "ANOMALY",
          title: `${String(anomaly.subsystem)} · ${String(anomaly.metric_key)} detected`,
          detail: `${String(anomaly.detector_kind)} detector · ${String(anomaly.severity)} · event ${String(anomaly.id).slice(0, 8)}`,
          tone: "amber",
          subsystem: anomaly.subsystem as SubsystemKey,
          severity: String(anomaly.severity),
        });
      } else {
        items.push({
          id: `stream-${event.event_id}`,
          timestamp: event.occurred_at,
          category: event.event_type.toUpperCase(),
          title: event.event_type,
          detail: `Run ${event.run_id.slice(0, 8)} · sequence ${event.sequence}`,
          tone: event.event_type.startsWith("recovery.") ? "amber" : "cyan",
        });
      }
    }
    for (const anomaly of anomalies) {
      if (streamedAnomalyIds.has(anomaly.id)) continue;
      items.push({
        id: `anomaly-${anomaly.id}`,
        timestamp: anomaly.detected_at,
        category: "ANOMALY",
        title: `${anomaly.subsystem} · ${anomaly.metric_key} detected`,
        detail: `${anomaly.detector_kind} detector · ${anomaly.severity} · ${anomaly.status} · ${anomaly.reading_ids.length} evidence reading(s)`,
        tone: "amber",
        subsystem: anomaly.subsystem,
        severity: anomaly.severity,
      });
    }
    for (const plan of recoveryPlans) {
      items.push({
        id: `plan-${plan.id}`,
        timestamp: plan.proposed_at,
        category: "RECOVERY PLAN",
        title: `Recovery plan ${plan.status.toLowerCase()}`,
        detail: `${plan.actions[0]?.action_id ?? "No selected action"} · ${plan.operating_mode} · plan ${plan.id.slice(0, 8)}`,
        tone: plan.status === "VERIFIED" ? "cyan" : "amber",
        subsystem: plan.actions[0]?.target_subsystem,
        severity: plan.fault_assessment.estimated_severity as string | undefined,
      });
      for (const action of plan.actions) {
        const timestamp = action.completed_at ?? action.started_at;
        if (!timestamp) continue;
        items.push({
          id: `action-${action.id}`,
          timestamp,
          category: "RECOVERY ACTION",
          title: `${action.action_id} · ${action.status}`,
          detail: typeof action.verification_result?.reason === "string" ? action.verification_result.reason : action.error_code ?? "Simulation action state transition.",
          tone: action.status === "SUCCEEDED" ? "cyan" : action.status === "FAILED" ? "amber" : "slate",
          subsystem: action.target_subsystem,
        });
      }
    }
    for (const audit of auditEvents) {
      items.push({
        id: `audit-${audit.id}`,
        timestamp: audit.occurred_at,
        category: "AUDIT",
        title: audit.action,
        detail: `${audit.outcome} · ${audit.reason ?? audit.entity_type} · ${audit.entity_id.slice(0, 8)}`,
        tone: audit.outcome === "SUCCESS" ? "cyan" : "amber",
      });
    }
    return items
      .filter((item) => subsystem === "ALL" || item.subsystem === subsystem)
      .filter((item) => severity === "ALL" || item.severity === severity)
      .sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp));
  }, [streamEvents, anomalies, recoveryPlans, auditEvents, subsystem, severity]);

  return (
    <div>
      <SectionHeading kicker="AUDITABLE EVENT HISTORY" title="Incidents & events" description="Run replay events, persisted anomalies, recovery transitions, and backend audit records." action={<StatusBadge tone={currentRun ? "info" : "neutral"}>{currentRun ? "RUN HISTORY" : "NO RUN SELECTED"}</StatusBadge>} />
      <div className="source-note"><Icon name="info" size={14} /><span>Event times are rendered as UTC. WebSocket events are replayed by sequence and deduplicated by event ID; REST resources remain the durable record.</span></div>
      <div className="mt-5 grid gap-4 xl:grid-cols-[minmax(0,1.45fr)_minmax(270px,0.55fr)]">
        <Panel title="Event timeline" description={currentRun ? `Run ${currentRun.id} · ${timeline.length} filtered records` : "Select or create a run to view event stream history"} action={<button type="button" className="text-[10px] uppercase tracking-wider text-cyan-200/80" onClick={() => void refreshMission().catch(() => undefined)} disabled={!currentRun || dataLoading}>{dataLoading ? "Refreshing…" : "Refresh"}</button>}>
          {timeline.length ? <div className="relative ml-2 border-l border-line pl-6">{timeline.map((event) => <div key={event.id} className="relative pb-7 last:pb-0"><span className={`timeline-dot timeline-dot-${event.tone}`} /><div className="flex flex-wrap items-center gap-2"><time className="font-mono text-[10px] text-slate-500">{new Date(event.timestamp).toISOString().replace("T", " ").slice(0, 19)} UTC</time><span className="eyebrow text-[8px]">{event.category}</span>{event.severity && <StatusBadge tone={event.severity === "HIGH" || event.severity === "CRITICAL" ? "danger" : "warning"}>{event.severity}</StatusBadge>}</div><h3 className="mt-2 text-xs font-medium text-slate-200">{event.title}</h3><p className="mt-1 break-words text-[10px] leading-4 text-muted">{event.detail}</p></div>)}</div> : <div className="table-empty">{currentRun ? "No events have been recorded for this run." : "No mission is selected."}</div>}
        </Panel>
        <div className="space-y-4">
          <Panel title="Filters" description="Filter persisted and streamed records">
            <label className="mb-3 block"><span className="eyebrow mb-1.5 block">SUBSYSTEM</span><select className="field-input w-full" value={subsystem} onChange={(event) => setSubsystem(event.target.value as SubsystemKey | "ALL")}>{subsystems.map((item) => <option key={item} value={item}>{item === "ALL" ? "All subsystems" : item}</option>)}</select></label>
            <label className="block"><span className="eyebrow mb-1.5 block">SEVERITY</span><select className="field-input w-full" value={severity} onChange={(event) => setSeverity(event.target.value)}><option value="ALL">All severities</option>{["INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"].map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
          </Panel>
          <Panel title="Record integrity" description="Event provenance and audit evidence">
            <div className="space-y-2 text-[10px]"><Row label="Current run" value={currentRun?.id ?? "—"} /><Row label="WebSocket events" value={String(streamEvents.length)} /><Row label="Anomaly records" value={String(anomalies.length)} /><Row label="Recovery plans" value={String(recoveryPlans.length)} /><Row label="Audit records" value={String(auditEvents.length)} /></div>
            <p className="mt-3 border-t border-line pt-3 text-[10px] leading-4 text-slate-500">The API does not expose a standalone REST run-event collection; retained run events are replayed by the contracted WebSocket cursor.</p>
          </Panel>
        </div>
      </div>
      <div className="mt-4 grid gap-4 xl:grid-cols-2">
        <Panel title="Fault progression" description="Telemetry, scenario ground-truth injection steps, and persisted detector events for the selected run.">
          <FaultProgressionChart
            readings={telemetry.filter((reading) => reading.run_id === currentRun?.id)}
            anomalies={anomalies.filter((anomaly) => anomaly.run_id === currentRun?.id)}
            faults={scenario?.faults ?? []}
            selectedSubsystem={subsystem}
          />
        </Panel>
        <Panel title="Recovery action timeline" description="Recommendation, approval, execution, and verification milestones from backend records.">
          <RecoveryActionTimeline plans={recoveryPlans.filter((plan) => plan.run_id === currentRun?.id)} />
        </Panel>
      </div>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return <div className="flex items-center justify-between gap-3"><span className="text-slate-500">{label}</span><span className="truncate font-mono text-slate-300">{value}</span></div>;
}

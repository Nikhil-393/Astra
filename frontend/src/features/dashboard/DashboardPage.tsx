import { useMemo } from "react";
import { Link } from "react-router-dom";
import { useMission } from "../../app/MissionContext";
import { EmptyChart, LineChart, Sparkline } from "../../components/Chart";
import { Icon } from "../../components/Icon";
import { Panel } from "../../components/Panel";
import { SectionHeading } from "../../components/SectionHeading";
import { StatusBadge } from "../../components/StatusBadge";
import type { SubsystemKey, TelemetryReading } from "../../types/mission";
import { RunControls } from "../shared/RunControls";

const subsystemNames: Record<SubsystemKey, string> = {
  POWER: "Electrical power",
  THERMAL: "Thermal management",
  COMMUNICATION: "Communication",
  PROPULSION: "Propulsion monitoring",
};

const metricPreference: Record<SubsystemKey, string> = {
  POWER: "bus_voltage",
  THERMAL: "radiator_temp",
  COMMUNICATION: "packet_delivery_ratio",
  PROPULSION: "thrust_estimate_n",
};

const colors = ["#68c5d5", "#93a7c3", "#76b7a4", "#d1a96e"];

function latestBySubsystem(readings: TelemetryReading[]) {
  return (["POWER", "THERMAL", "COMMUNICATION", "PROPULSION"] as const).map((subsystem) => {
    const matches = readings.filter((reading) => reading.subsystem === subsystem && reading.value !== null);
    const preferred = matches.filter((reading) => reading.metric_key === metricPreference[subsystem]);
    const preferredMatches = preferred.length ? preferred : matches;
    const metric = preferredMatches[preferredMatches.length - 1];
    const series = metric
      ? matches.filter((reading) => reading.metric_key === metric.metric_key).slice(-16)
      : [];
    return { subsystem, metric, series };
  });
}

function healthLabel(
  subsystem: SubsystemKey,
  metric: TelemetryReading | undefined,
  anomalies: ReturnType<typeof useMission>["anomalies"],
): { label: string; tone: "success" | "warning" | "neutral" } {
  if (!metric) return { label: "NO DATA", tone: "neutral" };
  if (metric.quality !== "VALID") return { label: metric.quality, tone: "warning" };
  if (anomalies.some((item) => item.subsystem === subsystem && item.status === "OPEN")) {
    return { label: "ANOMALY OPEN", tone: "warning" };
  }
  return { label: "MONITORING", tone: "success" };
}

export function DashboardPage() {
  const {
    spacecraft, selectedSpacecraftId, selectedScenarioId, scenarios,
    currentRun, telemetry, anomalies, predictions, recoveryPlans, models, streamEvents, auditEvents,
    dataLoading, refreshMission,
  } = useMission();
  const vehicle = spacecraft.find((item) => item.id === selectedSpacecraftId);
  const scenario = scenarios.find((item) => item.id === selectedScenarioId);
  const systems = useMemo(() => latestBySubsystem(telemetry), [telemetry]);
  const charts = useMemo(() => systems.flatMap(({ subsystem, metric, series }, index) => {
    if (!metric) return [];
    return [{
      name: `${subsystem} · ${metric.metric_key} (${metric.unit})`,
      color: colors[index],
      points: series.map((reading) => reading.value).filter((value): value is number => value !== null),
    }];
  }).filter((series) => series.points.length > 0), [systems]);
  const recentEvents = streamEvents.slice(-5).reverse();
  const historyEvents = auditEvents.slice(0, 5);

  return (
    <div className="space-y-7">
      <div className="flex flex-col justify-between gap-5 xl:flex-row xl:items-end">
        <div>
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <span className="eyebrow text-cyan-300/80">MISSION CONTROL</span>
            <span className="h-1 w-1 rounded-full bg-slate-600" />
            <span className="eyebrow">SIMULATION ONLY</span>
          </div>
          <h2 className="text-[26px] font-semibold tracking-tight sm:text-[30px]">{vehicle?.name ?? "No spacecraft selected"}</h2>
          <p className="mt-1.5 text-xs text-muted">
            {scenario?.name ?? "Select or create a scenario"}
            {currentRun && <> <span className="px-1.5 text-slate-700">/</span> Run {currentRun.id.slice(0, 8)} · step {currentRun.step_index}</>}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {currentRun && <StatusBadge tone={currentRun.status === "RUNNING" ? "success" : currentRun.status === "FAILED" ? "danger" : "info"}>{currentRun.status}</StatusBadge>}
          <RunControls />
          <Link to="/scenarios" className="button-secondary"><Icon name="flask" size={15} /> Scenario laboratory</Link>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-[#0a1725] px-4 py-3">
        <div className="flex items-center gap-3 text-xs">
          <span className={`status-dot ${currentRun ? "status-dot-green" : "status-dot-muted"}`} />
          <span className="text-slate-300">{currentRun ? `Run ${currentRun.status.toLowerCase()} · ${currentRun.seed} seed` : "No simulation run selected"}</span>
          {currentRun?.simulated_at && <span className="font-mono text-[10px] text-slate-500">{new Date(currentRun.simulated_at).toISOString().replace("T", " ").slice(0, 19)} UTC</span>}
        </div>
        <button type="button" className="text-[10px] uppercase tracking-wider text-cyan-200/80" onClick={() => void refreshMission().catch(() => undefined)} disabled={dataLoading}>{dataLoading ? "Refreshing…" : "Refresh mission data"}</button>
      </div>

      <section>
        <SectionHeading
          kicker="BACKEND TELEMETRY / PROFILE-DEFINED SIGNALS"
          title="Subsystem status"
          description="Latest persisted readings and open anomaly records; health is not inferred from real spacecraft thresholds."
          action={<Link to="/spacecraft" className="text-link">Vehicle detail <Icon name="arrow" size={14} /></Link>}
        />
        <div className="grid gap-3 sm:grid-cols-2 2xl:grid-cols-4">
          {systems.map(({ subsystem, metric, series }, index) => {
            const health = healthLabel(subsystem, metric, anomalies);
            return (
              <article key={subsystem} className="system-card">
                <div className="mb-5 flex items-center justify-between"><span className="eyebrow">{subsystem}</span><StatusBadge tone={health.tone}>{health.label}</StatusBadge></div>
                <p className="text-xs text-slate-400">{subsystemNames[subsystem]}</p>
                <div className="mt-2 flex items-end justify-between gap-2">
                  <div>
                    <span className="font-mono text-[27px] leading-none tracking-tight text-slate-100">{metric?.value?.toLocaleString(undefined, { maximumFractionDigits: 4 }) ?? "—"}</span>
                    <span className="ml-1.5 font-mono text-xs text-muted">{metric?.unit ?? ""}</span>
                  </div>
                  {series.length > 1 && <Sparkline points={series.map((reading) => reading.value).filter((value): value is number => value !== null)} color={health.tone === "warning" ? "#d1a96e" : colors[index]} />}
                </div>
                <div className="mt-4 flex items-center justify-between border-t border-line/80 pt-3">
                  <span className="eyebrow">{metric?.metric_key ?? "NO CONFIGURED METRIC"}</span>
                  <span className="font-mono text-[9px] text-slate-500">{metric?.observed_at ? new Date(metric.observed_at).toISOString().slice(11, 19) + " UTC" : "—"}</span>
                </div>
              </article>
            );
          })}
        </div>
        {!currentRun && <p className="mt-3 text-[10px] text-muted">Create a run in the Scenario laboratory to populate telemetry and subsystem status.</p>}
      </section>

      <div className="grid gap-4 2xl:grid-cols-[minmax(0,1.65fr)_minmax(300px,0.85fr)]">
        <Panel title="Telemetry overview" description={currentRun ? `${telemetry.length} persisted / streamed readings · values shown in native units` : "No run-scoped telemetry available"} action={<Link to="/telemetry" className="text-link">Open telemetry <Icon name="arrow" size={14} /></Link>}>
          {charts.length ? <LineChart series={charts} height={220} labels={systems.find((item) => item.series.length)?.series.map((item) => new Date(item.observed_at).toISOString().slice(11, 19) + "Z").filter((_, index) => index % 4 === 0)} /> : <EmptyChart label={dataLoading ? "Loading telemetry…" : "No telemetry readings for this run"} />}
          <div className="mt-4 flex items-center gap-2 border-t border-line pt-3 text-[10px] text-muted"><span className="status-dot status-dot-cyan" />{currentRun ? "Backend-generated synthetic telemetry" : "Start a simulation to receive telemetry"}</div>
        </Panel>

        <Panel title="Intelligence status" description="Only backend model registry and inference records are shown.">
          <div className="space-y-3">
            <MetricLine label="Open anomalies" value={String(anomalies.filter((item) => item.status === "OPEN").length)} />
            <MetricLine label="Persisted predictions" value={String(predictions.length)} />
            <MetricLine label="Registered models" value={String(models.length)} />
          </div>
          <Link to="/intelligence" className="button-secondary mt-4 w-full justify-center">Open intelligence workspace <Icon name="arrow" size={14} /></Link>
        </Panel>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.25fr)_minmax(300px,0.75fr)]">
        <Panel title="Recent event stream" description="Deduplicated WebSocket events and persisted audit history" action={<Link to="/incidents" className="text-link">All events <Icon name="arrow" size={14} /></Link>}>
          {recentEvents.length ? (
            <div className="divide-y divide-line/70">{recentEvents.map((event) => <div key={event.event_id} className="flex gap-4 py-3 first:pt-0 last:pb-0"><span className="w-[66px] shrink-0 pt-0.5 font-mono text-[10px] text-slate-500">{new Date(event.occurred_at).toISOString().slice(11, 19)}Z</span><span className="event-marker event-marker-cyan" /><div className="min-w-0 flex-1"><p className="text-xs font-medium text-slate-200">{event.event_type}</p><p className="mt-1 text-[10px] text-muted">Run {event.run_id.slice(0, 8)} · sequence {event.sequence}</p></div></div>)}</div>
          ) : historyEvents.length ? (
            <div className="divide-y divide-line/70">{historyEvents.map((event) => <div key={event.id} className="flex gap-4 py-3 first:pt-0 last:pb-0"><span className="w-[66px] shrink-0 pt-0.5 font-mono text-[10px] text-slate-500">{new Date(event.occurred_at).toISOString().slice(11, 19)}Z</span><span className="event-marker event-marker-cyan" /><div className="min-w-0 flex-1"><p className="text-xs font-medium text-slate-200">{event.action}</p><p className="mt-1 text-[10px] text-muted">{event.outcome} · {event.reason ?? event.entity_type}</p></div></div>)}</div>
          ) : <div className="table-empty">No run events or audit records are available.</div>}
        </Panel>
        <Panel title="Recovery readiness" description="Deterministic authorization, synthetic execution only">
          <div className="flex items-start gap-3 rounded-lg border border-amber-400/15 bg-amber-400/[0.035] p-3.5">
            <span className="mt-0.5 text-amber-300"><Icon name="shield" size={17} /></span>
            <div><p className="text-xs font-medium text-slate-200">{recoveryStatus(anomalies, recoveryPlans)}</p><p className="mt-1 text-[10px] leading-4 text-muted">AI hypotheses do not authorize actions. Every plan passes deterministic safety checks and the active profile allowlist.</p></div>
          </div>
          <Link to="/recovery" className="button-secondary mt-3 w-full justify-center">Review recovery console <Icon name="arrow" size={14} /></Link>
          <p className="mt-3 text-center text-[9px] leading-4 text-slate-600">No command path to real spacecraft hardware exists.</p>
        </Panel>
      </div>
    </div>
  );
}

function MetricLine({ label, value }: { label: string; value: string }) {
  return <div className="subtle-row"><span className="text-xs text-slate-400">{label}</span><span className="font-mono text-xs text-slate-200">{value}</span></div>;
}

function recoveryStatus(anomalies: ReturnType<typeof useMission>["anomalies"], plans: ReturnType<typeof useMission>["recoveryPlans"]): string {
  if (plans.some((plan) => plan.status === "EXECUTING")) return "Simulated action executing";
  if (plans.some((plan) => plan.status === "PENDING_APPROVAL")) return "Operator approval required";
  if (anomalies.some((item) => item.status === "OPEN")) return "Open anomaly requires review";
  return "No recovery plan currently active";
}

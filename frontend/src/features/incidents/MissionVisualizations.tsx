import { useMemo, useState } from "react";
import { EmptyChart } from "../../components/Chart";
import type {
  AnomalyEvent,
  FaultInjection,
  RecoveryPlan,
  SubsystemKey,
  TelemetryReading,
} from "../../types/mission";
import { statusColor } from "../spacecraft/subsystemState";

function utcLabel(timestamp: string): string {
  const date = new Date(timestamp);
  return Number.isNaN(date.valueOf()) ? "Unknown UTC" : `${date.toISOString().replace("T", " ").slice(0, 19)} UTC`;
}

export function FaultProgressionChart({
  readings,
  anomalies,
  faults,
  selectedSubsystem,
}: {
  readings: TelemetryReading[];
  anomalies: AnomalyEvent[];
  faults: FaultInjection[];
  selectedSubsystem: SubsystemKey | "ALL";
}) {
  const [metric, setMetric] = useState("");
  const sourceReadings = selectedSubsystem === "ALL"
    ? readings
    : readings.filter((reading) => reading.subsystem === selectedSubsystem);
  const availableMetrics = useMemo(() => Array.from(new Map(
    sourceReadings.map((reading) => [`${reading.subsystem}:${reading.metric_key}`, reading]),
  ).values()), [sourceReadings]);
  const metricKey = availableMetrics.some((reading) => `${reading.subsystem}:${reading.metric_key}` === metric)
    ? metric
    : availableMetrics[0] ? `${availableMetrics[0].subsystem}:${availableMetrics[0].metric_key}` : "";
  const selected = availableMetrics.find((reading) => `${reading.subsystem}:${reading.metric_key}` === metricKey);
  const points = useMemo(() => sourceReadings
    .filter((reading) => selected && reading.subsystem === selected.subsystem && reading.metric_key === selected.metric_key && reading.value !== null)
    .sort((a, b) => Date.parse(a.observed_at) - Date.parse(b.observed_at)), [sourceReadings, selected]);
  const relevantAnomalies = anomalies.filter((anomaly) =>
    (!selected || (anomaly.subsystem === selected.subsystem && anomaly.metric_key === selected.metric_key))
      && (selectedSubsystem === "ALL" || anomaly.subsystem === selectedSubsystem),
  );
  const relevantFaults = faults.filter((fault) =>
    (!selected || (fault.subsystem === selected.subsystem && fault.metric_key === selected.metric_key))
      && (selectedSubsystem === "ALL" || fault.subsystem === selectedSubsystem),
  );
  const stepTimestamps = Array.from(new Set(readings.map((reading) => reading.observed_at)))
    .sort((a, b) => Date.parse(a) - Date.parse(b));
  const values = points.map((point) => point.value).filter((value): value is number => value !== null);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  const coords = values.map((value, index) => ({
    x: 42 + (index / Math.max(1, values.length - 1)) * 676,
    y: 170 - ((value - min) / range) * 138,
  }));
  const polyline = coords.map((point) => `${point.x},${point.y}`).join(" ");
  const injectionMarkers = relevantFaults.flatMap((fault) => {
    const injectedAt = stepTimestamps[fault.injection_step];
    if (!injectedAt || !points.length) return [];
    const index = points.reduce((closest, reading, current) =>
      Math.abs(Date.parse(reading.observed_at) - Date.parse(injectedAt))
        < Math.abs(Date.parse(points[closest].observed_at) - Date.parse(injectedAt))
        ? current : closest, 0);
    const point = coords[index];
    return point ? [{ fault, point }] : [];
  });
  const color = selected ? statusColor[
    relevantAnomalies.some((anomaly) => anomaly.severity === "HIGH" || anomaly.severity === "CRITICAL")
      ? "CRITICAL"
      : relevantAnomalies.length ? "WARNING" : "HEALTHY"
  ] : "#69bed0";

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <p className="text-[10px] text-muted">
          {selected ? `${selected.subsystem} · ${selected.metric_key} (${selected.unit})` : "No selected telemetry metric"}
        </p>
        <label className="flex items-center gap-2">
          <span className="eyebrow">METRIC</span>
          <select
            className="field-input max-w-[260px]"
            aria-label="Fault progression metric"
            value={metricKey}
            onChange={(event) => setMetric(event.target.value)}
          >
            {availableMetrics.map((reading) => {
              const key = `${reading.subsystem}:${reading.metric_key}`;
              return <option key={key} value={key}>{reading.subsystem} · {reading.metric_key}</option>;
            })}
          </select>
        </label>
      </div>
      {points.length < 2 ? (
        <EmptyChart label="Insufficient telemetry for progression chart" hint="At least two persisted readings for a metric are required." />
      ) : (
        <div className="w-full overflow-hidden">
          <svg viewBox="0 0 740 210" className="h-auto w-full" role="img" aria-label="Telemetry fault progression with scenario injection and detected anomaly markers">
            {[0, 1, 2, 3].map((index) => {
              const y = 28 + index * 46;
              return <line key={index} x1="42" x2="718" y1={y} y2={y} className="chart-grid" />;
            })}
            <polyline points={polyline} fill="none" stroke={color} strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
            {relevantAnomalies.map((anomaly) => {
              const index = points.reduce((closest, reading, current) =>
                Math.abs(Date.parse(reading.observed_at) - Date.parse(anomaly.detected_at))
                  < Math.abs(Date.parse(points[closest].observed_at) - Date.parse(anomaly.detected_at))
                  ? current : closest, 0);
              const point = coords[index];
              return point ? (
                <g key={anomaly.id}>
                  <line x1={point.x} x2={point.x} y1="24" y2="178" stroke="#d4ae69" strokeDasharray="4 4" opacity="0.55" />
                  <circle cx={point.x} cy={point.y} r="5" fill="#d87979" stroke="#071321" strokeWidth="2">
                    <title>{`${anomaly.severity} ${anomaly.subsystem} anomaly · ${utcLabel(anomaly.detected_at)}`}</title>
                  </circle>
                </g>
              ) : null;
            })}
            {injectionMarkers.map(({ fault, point }) => (
                <g key={fault.fault_id}>
                  <line x1={point.x} x2={point.x} y1="24" y2="178" stroke="#69bed0" strokeDasharray="2 4" opacity="0.75" />
                  <path d={`M ${point.x} ${point.y - 6} L ${point.x + 6} ${point.y} L ${point.x} ${point.y + 6} L ${point.x - 6} ${point.y} Z`} fill="#69bed0" stroke="#071321" strokeWidth="2">
                    <title>{`Scenario ground-truth injection: ${fault.fault_type} · ${fault.severity} · step ${fault.injection_step}`}</title>
                  </path>
                </g>
            ))}
            <text x="42" y="201" className="chart-label">{points[0] ? new Date(points[0].observed_at).toISOString().slice(11, 19) + " UTC" : ""}</text>
            <text x="718" y="201" textAnchor="end" className="chart-label">{points[points.length - 1] ? new Date(points[points.length - 1].observed_at).toISOString().slice(11, 19) + " UTC" : ""}</text>
          </svg>
        </div>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-4 text-[9px] text-muted">
        <span><i className="mr-1.5 inline-block h-2 w-2 rounded-full" style={{ backgroundColor: color }} />Persisted telemetry</span>
        <span><i className="mr-1.5 inline-block h-2 w-2 rounded-full bg-rose-400" />Persisted anomaly</span>
        <span><i className="mr-1.5 inline-block h-2 w-2 rotate-45 bg-cyan-300" />Scenario injection (ground truth)</span>
        <span>{relevantAnomalies.length} detected · {injectionMarkers.length} injected marker(s)</span>
      </div>
    </div>
  );
}

type RecoveryMilestone = {
  id: string;
  timestamp: string;
  label: string;
  status: string;
  subsystem?: SubsystemKey;
};

function milestonesFor(plans: RecoveryPlan[]): RecoveryMilestone[] {
  const milestones: RecoveryMilestone[] = [];
  for (const plan of plans) {
    const subsystem = plan.actions[0]?.target_subsystem;
    milestones.push({
      id: `${plan.id}:proposed`,
      timestamp: plan.proposed_at,
      label: "Recommended",
      status: plan.status,
      subsystem,
    });
    if (plan.approval_at) milestones.push({
      id: `${plan.id}:approved`,
      timestamp: plan.approval_at,
      label: "Approved",
      status: plan.status,
      subsystem,
    });
    for (const action of plan.actions) {
      if (action.started_at) milestones.push({
        id: `${action.id}:started`,
        timestamp: action.started_at,
        label: `${action.action_id} · executing`,
        status: action.status,
        subsystem: action.target_subsystem,
      });
      if (action.completed_at) milestones.push({
        id: `${action.id}:completed`,
        timestamp: action.completed_at,
        label: `${action.action_id} · ${action.status.toLowerCase()}`,
        status: action.status,
        subsystem: action.target_subsystem,
      });
    }
    if (terminalPlanStatuses.has(plan.status) && plan.status !== "VERIFIED" && plan.actions.every((action) => !action.completed_at)) {
      milestones.push({
        id: `${plan.id}:terminal`,
        timestamp: plan.expires_at ?? plan.proposed_at,
        label: `Plan ${plan.status.toLowerCase()}`,
        status: plan.status,
        subsystem,
      });
    }
  }
  return milestones.sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
}

const terminalPlanStatuses = new Set(["FAILED", "INCOMPLETE", "ABORTED", "CANCELLED", "VERIFIED"]);

export function RecoveryActionTimeline({ plans }: { plans: RecoveryPlan[] }) {
  const milestones = useMemo(() => milestonesFor(plans), [plans]);
  if (!milestones.length) {
    return <EmptyChart label="No recovery transitions recorded" hint="Recommendations and action state changes appear here when returned by the backend." />;
  }
  const first = Date.parse(milestones[0].timestamp);
  const last = Date.parse(milestones[milestones.length - 1].timestamp);
  const duration = Math.max(1, last - first);
  return (
    <div>
      <div className="relative mb-4 mt-2 h-7 rounded border border-line bg-[#091522]">
        <div className="absolute inset-y-3 left-3 right-3 h-px bg-slate-700" />
        {milestones.map((milestone, index) => {
          const position = 12 + ((Date.parse(milestone.timestamp) - first) / duration) * 76;
          const done = milestone.status === "VERIFIED" || milestone.status === "SUCCEEDED";
          const failed = milestone.status === "FAILED" || milestone.status === "INCOMPLETE";
          return (
            <span
              key={milestone.id}
              className="absolute top-[8px] h-3 w-3 rounded-full border-2 border-[#071321]"
              style={{ left: `${position}%`, backgroundColor: failed ? "#d87979" : done ? "#72b7a3" : "#69bed0" }}
              title={`${milestone.label} · ${utcLabel(milestone.timestamp)}`}
            >
              <span className="sr-only">{index + 1}. {milestone.label}</span>
            </span>
          );
        })}
      </div>
      <ol className="max-h-64 space-y-2 overflow-y-auto">
        {[...milestones].reverse().map((milestone) => (
          <li key={milestone.id} className="flex flex-wrap items-start gap-2 border-l border-line pl-3 text-[10px]">
            <time className="min-w-[155px] font-mono text-slate-500">{utcLabel(milestone.timestamp)}</time>
            {milestone.subsystem && <span className="text-slate-500">{milestone.subsystem}</span>}
            <span className="font-medium text-slate-300">{milestone.label}</span>
            <span className="ml-auto text-slate-600">{milestone.status}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}

export function ModelComparisonChart({ models }: { models: Array<{
  id: string;
  name: string;
  status: string;
  metrics: Record<string, unknown>;
}> }) {
  const [metric, setMetric] = useState("macro_f1");
  const availableMetrics = ["macro_f1", "f1", "precision", "recall", "false_alarm_rate"]
    .filter((name) => models.some((model) => typeof model.metrics[name] === "number"));
  const selectedMetric = availableMetrics.includes(metric) ? metric : availableMetrics[0] ?? metric;
  const values = models.map((model) => ({
    id: model.id,
    name: model.name,
    status: model.status,
    value: model.metrics[selectedMetric],
  })).filter((item): item is typeof item & { value: number } =>
    typeof item.value === "number" && Number.isFinite(item.value),
  );
  const max = Math.max(1, ...values.map((item) => item.value));

  return (
    <div>
      {availableMetrics.length > 0 && (
        <label className="mb-3 flex items-center gap-2">
          <span className="eyebrow">METRIC</span>
          <select className="field-input" value={selectedMetric} onChange={(event) => setMetric(event.target.value)}>
            {availableMetrics.map((name) => <option key={name} value={name}>{name.replace(/_/g, " ").toUpperCase()}</option>)}
          </select>
        </label>
      )}
      {!values.length ? (
        <EmptyChart label="No comparable persisted metric values" hint="The model registry has no numeric evaluation values for this metric." />
      ) : (
        <div className="space-y-3">
          {values.map((item) => {
            const width = Math.min(100, Math.max(1, (item.value / max) * 100));
            const percentLike = selectedMetric !== "false_alarm_rate" || max <= 1;
            return (
              <div key={item.id} className="grid grid-cols-[minmax(90px,0.7fr)_minmax(100px,2fr)_auto] items-center gap-3">
                <div className="min-w-0">
                  <p className="truncate text-[10px] text-slate-300">{item.name}</p>
                  <p className="font-mono text-[8px] text-slate-600">{item.status}</p>
                </div>
                <div className="h-2 overflow-hidden rounded-full bg-[#1a2a3a]">
                  <div className="h-full rounded-full bg-cyan-300/75" style={{ width: `${width}%` }} />
                </div>
                <span className="min-w-14 text-right font-mono text-[10px] text-slate-300">
                  {percentLike ? `${(item.value * 100).toFixed(2)}%` : item.value.toFixed(3)}
                </span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function ConfusionMatrixHeatmap({ labels, matrix }: { labels: string[]; matrix: number[][] }) {
  const max = Math.max(1, ...matrix.flat());
  if (!labels.length || !matrix.length) {
    return <EmptyChart label="Confusion matrix has no class data" hint="No class labels or counts were returned in the registered model metrics." />;
  }
  return (
    <div className="overflow-auto">
      <table className="mx-auto border-separate border-spacing-1 text-center text-[9px]">
        <thead>
          <tr>
            <th className="min-w-20 p-2 text-left font-medium text-slate-500">ACTUAL ↓<br />PREDICTED →</th>
            {labels.map((label) => <th key={label} className="min-w-16 px-2 py-1 font-medium text-slate-400">{label}</th>)}
          </tr>
        </thead>
        <tbody>
          {matrix.map((row, rowIndex) => (
            <tr key={labels[rowIndex] ?? rowIndex}>
              <th className="px-2 py-1 text-left font-medium text-slate-400">{labels[rowIndex] ?? `CLASS ${rowIndex + 1}`}</th>
              {row.map((count, columnIndex) => {
                const intensity = Math.min(0.82, 0.1 + (count / max) * 0.72);
                return (
                  <td
                    key={columnIndex}
                    className="h-12 min-w-16 rounded border border-white/[0.04] font-mono text-slate-100"
                    style={{ backgroundColor: `rgba(70, 174, 191, ${intensity})` }}
                    title={`${labels[rowIndex] ?? rowIndex} actual, ${labels[columnIndex] ?? columnIndex} predicted: ${count}`}
                  >
                    {count}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-3 text-center text-[9px] text-slate-500">Cell color intensity is scaled to the largest stored count.</p>
    </div>
  );
}

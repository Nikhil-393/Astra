import { useEffect, useMemo, useState } from "react";
import { useMission } from "../../app/MissionContext";
import { EmptyChart } from "../../components/Chart";
import { Panel } from "../../components/Panel";
import { SectionHeading } from "../../components/SectionHeading";
import { StatusBadge } from "../../components/StatusBadge";
import type { ModelVersion } from "../../api/client";
import { ConfusionMatrixHeatmap, ModelComparisonChart } from "../incidents/MissionVisualizations";
import { evaluateNASABenchmark, getNASAStatus } from "../../api/client";

type Matrix = { labels: string[]; matrix: number[][] };

function matrixFrom(model: ModelVersion | undefined): Matrix | null {
  const matrix = model?.metrics.confusion_matrix;
  if (!matrix || typeof matrix !== "object") return null;
  const value = matrix as Record<string, unknown>;
  if (!Array.isArray(value.labels) || !Array.isArray(value.matrix)) return null;
  if (!value.matrix.every((row) => Array.isArray(row) && row.every((cell) => typeof cell === "number"))) return null;
  return { labels: value.labels.map(String), matrix: value.matrix as number[][] };
}

function metricValue(model: ModelVersion, key: string): string {
  const value = model.metrics[key];
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return key.includes("rate") || key === "precision" || key === "recall" || key.includes("f1")
    ? `${(value * 100).toFixed(2)}%`
    : value.toFixed(3);
}

export function EvaluationPage() {
  const { models, refreshConfiguration, loading } = useMission();
  const [selectedId, setSelectedId] = useState("");
  const [task, setTask] = useState("ALL");
  const [nasaStatus, setNasaStatus] = useState<{ status: string; channel_count?: number; reason?: string } | null>(null);
  const [nasaResult, setNasaResult] = useState<Record<string, unknown> | null>(null);
  const [nasaLoading, setNasaLoading] = useState(false);

  useEffect(() => {
    void getNASAStatus().then(setNasaStatus).catch((error: unknown) => setNasaStatus({ status: "UNAVAILABLE", reason: error instanceof Error ? error.message : "NASA benchmark unavailable." }));
  }, []);

  const runNASA = async () => {
    setNasaLoading(true);
    try {
      setNasaResult(await evaluateNASABenchmark());
    } catch (error) {
      setNasaStatus({ status: "UNAVAILABLE", reason: error instanceof Error ? error.message : "NASA benchmark unavailable." });
    } finally {
      setNasaLoading(false);
    }
  };
  const filtered = useMemo(() => models.filter((model) => task === "ALL" || model.task === task), [models, task]);
  const selectedModel = filtered.find((model) => model.id === selectedId) ?? filtered[0];
  const matrix = matrixFrom(selectedModel);
  const metricNames = ["precision", "recall", "f1", "macro_f1", "false_alarm_rate"];
  const withMetrics = models.filter((model) => typeof model.metrics.macro_f1 === "number");

  return (
    <div>
      <SectionHeading kicker="RESEARCH EVALUATION" title="Model evaluation" description="Review backend-persisted metrics associated with registered model versions." action={<StatusBadge tone={models.length ? "info" : "neutral"}>{models.length} MODEL RECORDS</StatusBadge>} />
      <div className="source-note"><span>Evaluation values are read from the model registry response. There is no separate evaluation-list API route in the current contract; metrics are stored on each model registration.</span></div>
      <Panel title="NASA SMAP/MSL benchmark" description="External real benchmark anomaly detection. It does not activate ASTRA-X models or trigger FDIR." className="mt-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div><p className="text-[10px] text-slate-400">STATUS: <span className="font-mono text-cyan-200">{nasaStatus?.status ?? "CHECKING"}</span></p><p className="mt-1 text-[10px] text-muted">{nasaStatus?.status === "AVAILABLE" ? `${nasaStatus.channel_count ?? 0} labeled channels · no subsystem mapping · no recovery connection` : nasaStatus?.reason ?? "Checking local benchmark data…"}</p></div>
          <button type="button" className="button-primary px-3 py-2 text-[10px]" onClick={() => void runNASA()} disabled={nasaLoading || nasaStatus?.status !== "AVAILABLE"}>{nasaLoading ? "Running benchmark…" : "Run NASA benchmark"}</button>
        </div>
        {nasaResult && <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {Object.entries((nasaResult.macro_metrics as Record<string, number>) ?? {}).map(([key, value]) => <Metric key={key} label={key.replace(/_/g, " ").toUpperCase()} value={`${(value * 100).toFixed(2)}%`} note="NASA benchmark macro mean" />)}
        </div>}
      </Panel>
      <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Metric label="REGISTERED MODELS" value={String(models.length)} note="GET /models" />
        <Metric label="ACTIVE MODELS" value={String(models.filter((model) => model.status === "ACTIVE").length)} note="Backend registry status" />
        <Metric label="WITH MACRO F1" value={String(withMetrics.length)} note="Persisted evaluation metric" />
        <Metric label="MODEL TASKS" value={String(new Set(models.map((model) => model.task)).size)} note="Registry task categories" />
      </div>
      <div className="mt-4 flex flex-wrap items-end justify-between gap-3 rounded-lg border border-line bg-[#0a1725] p-3">
        <label><span className="eyebrow mb-1.5 block">TASK FILTER</span><select className="field-input min-w-[220px]" value={task} onChange={(event) => setTask(event.target.value)}><option value="ALL">All model tasks</option>{Array.from(new Set(models.map((model) => model.task))).map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
        <label><span className="eyebrow mb-1.5 block">MODEL VERSION</span><select className="field-input min-w-[280px]" value={selectedModel?.id ?? ""} onChange={(event) => setSelectedId(event.target.value)}><option value="">No model selected</option>{filtered.map((model) => <option key={model.id} value={model.id}>{model.name} · {model.status} · {model.id.slice(0, 8)}</option>)}</select></label>
        <button type="button" className="text-[10px] uppercase tracking-wider text-cyan-200/80" onClick={() => void refreshConfiguration().catch(() => undefined)} disabled={loading}>{loading ? "Refreshing…" : "Refresh registry"}</button>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,0.85fr)_minmax(0,1.15fr)]">
        <Panel title="Confusion matrix" description={selectedModel ? `${selectedModel.task} · ${selectedModel.name}` : "No model selected"}>
          {matrix ? (
            <ConfusionMatrixHeatmap labels={matrix.labels} matrix={matrix.matrix} />
          ) : <EmptyChart
            label={selectedModel ? "No confusion matrix stored for this model" : "Select a model with evaluation metrics"}
            hint={selectedModel
              ? "The model registry did not include a confusion matrix."
              : "Evaluation data is read from registered models and is independent of the selected simulation run."}
          />}
        </Panel>
        <Panel title="Performance metrics" description="Numeric metrics from the selected model registration">
          {selectedModel ? <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">{metricNames.map((name) => <Metric key={name} label={name.replace(/_/g, " ").toUpperCase()} value={metricValue(selectedModel, name)} note={typeof selectedModel.metrics[name] === "number" ? "Persisted metric" : "Not reported"} />)}</div> : <EmptyChart label="No model evaluation data available" hint="Metrics appear here only when persisted on a registered model." />}
          {selectedModel && <div className="mt-4 space-y-2 border-t border-line pt-3 text-[10px]"><Detail label="MODEL VERSION" value={selectedModel.id} /><Detail label="PIPELINE" value={selectedModel.feature_pipeline_version} /><Detail label="DATASET" value={selectedModel.training_dataset_ref} /><Detail label="SOURCE" value={selectedModel.training_data_source_type ?? "Not reported"} /><Detail label="CREATED (UTC)" value={new Date(selectedModel.created_at).toISOString()} /></div>}
        </Panel>
      </div>
      <Panel title="Model comparison" description="Only registry models with persisted metrics are listed." className="mt-4">
        <div className="mb-5 rounded-lg border border-line bg-[#091522] p-3">
          <p className="eyebrow mb-3">PERSISTED METRIC COMPARISON</p>
          <ModelComparisonChart models={models} />
        </div>
        {models.length ? <div className="table-wrap"><table className="data-table"><thead><tr><th>MODEL VERSION</th><th>TASK</th><th>ALGORITHM</th><th>DATASET / SPLIT</th><th>MACRO F1</th><th>FALSE ALARM RATE</th><th>STATUS</th></tr></thead><tbody>{models.map((model) => <tr key={model.id}><td>{model.name}<small className="block font-mono text-slate-500">{model.id.slice(0, 8)}</small></td><td>{model.task}</td><td>{String(model.metrics.algorithm ?? model.metadata.algorithm ?? "—")}</td><td>{model.training_dataset_ref}</td><td className="font-mono">{metricValue(model, "macro_f1")}</td><td className="font-mono">{metricValue(model, "false_alarm_rate")}</td><td><StatusBadge tone={model.status === "ACTIVE" ? "success" : "neutral"}>{model.status}</StatusBadge></td></tr>)}</tbody></table></div> : <div className="table-empty">{loading ? "Loading model registry…" : "No registered model versions or evaluation results are available."}</div>}
        <p className="mt-3 text-[10px] text-slate-600">Scores describe the recorded research dataset and do not imply flight validation. Missing metrics remain blank.</p>
      </Panel>
    </div>
  );
}

function Metric({ label, value, note }: { label: string; value: string; note: string }) {
  return <div className="metric-stub"><p className="eyebrow">{label}</p><p className="mt-3 font-mono text-2xl text-slate-300">{value}</p><p className="mt-1 text-[10px] text-muted">{note}</p></div>;
}

function Detail({ label, value }: { label: string; value: string }) {
  return <div className="flex items-center justify-between gap-3"><span className="eyebrow">{label}</span><span className="truncate font-mono text-[10px] text-slate-300">{value}</span></div>;
}

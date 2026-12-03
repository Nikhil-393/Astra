import { useMemo, useRef, useState, type ReactNode } from "react";
import {
  getDiagnosis,
  requestAnomalyDetection,
  requestDiagnosis,
  requestFailurePrediction,
} from "../../api/client";
import { useMission } from "../../app/MissionContext";
import { EmptyChart } from "../../components/Chart";
import { Icon } from "../../components/Icon";
import { Panel } from "../../components/Panel";
import { SectionHeading } from "../../components/SectionHeading";
import { StatusBadge } from "../../components/StatusBadge";
import type { FaultDiagnosis, InferenceResult, SubsystemKey } from "../../types/mission";

const subsystems: SubsystemKey[] = ["POWER", "THERMAL", "COMMUNICATION", "PROPULSION"];

export function IntelligencePage() {
  const {
    currentRun, selectedSubsystem, setSelectedSubsystem, intelligenceStatus,
    anomalies, predictions, refreshMission, reportError,
  } = useMission();
  const [horizon, setHorizon] = useState(5);
  const [activeInference, setActiveInference] = useState<InferenceResult | null>(null);
  const [diagnosis, setDiagnosis] = useState<FaultDiagnosis | null>(null);
  const [selectedAnomalyId, setSelectedAnomalyId] = useState("");
  const [busyAction, setBusyAction] = useState("");
  const lock = useRef(false);
  const fallbackAnomaly = anomalies.find((anomaly) => anomaly.subsystem === selectedSubsystem && anomaly.status === "OPEN")
    ?? anomalies.find((anomaly) => anomaly.status === "OPEN")
    ?? anomalies[0];
  const selectedAnomaly = anomalies.find((anomaly) => anomaly.id === selectedAnomalyId) ?? fallbackAnomaly;
  const compatibleModels = useMemo(() => intelligenceStatus?.models.filter((model) =>
    !model.subsystem || selectedSubsystem === "ALL" || model.subsystem === selectedSubsystem,
  ) ?? [], [intelligenceStatus, selectedSubsystem]);

  const perform = async (label: string, operation: () => Promise<void>) => {
    if (lock.current) return;
    lock.current = true;
    setBusyAction(label);
    reportError(null);
    try {
      await operation();
    } catch (reason) {
      reportError(reason instanceof Error ? reason.message : "Intelligence request failed.");
    } finally {
      lock.current = false;
      setBusyAction("");
    }
  };

  const detect = () => perform("anomaly", async () => {
    if (!currentRun) throw new Error("Create and start a simulation run before requesting anomaly inference.");
    if (selectedSubsystem === "ALL") throw new Error("Choose one subsystem for model inference.");
    const result = await requestAnomalyDetection(currentRun.id, selectedSubsystem);
    setActiveInference(result);
    await refreshMission();
  });
  const predict = () => perform("prediction", async () => {
    if (!currentRun) throw new Error("Create and start a simulation run before requesting failure prediction.");
    if (selectedSubsystem === "ALL") throw new Error("Choose one subsystem for model inference.");
    const result = await requestFailurePrediction(currentRun.id, selectedSubsystem, horizon);
    setActiveInference(result);
    await refreshMission();
  });
  const diagnose = () => perform("diagnosis", async () => {
    if (!selectedAnomaly) throw new Error("An anomaly record is required before diagnosis.");
    const result = await requestDiagnosis(selectedAnomaly.id);
    setActiveInference(result);
    if (result.status === "AVAILABLE") {
      const diagnosisId = result.outputs.diagnosis_id;
      if (typeof diagnosisId === "string") setDiagnosis(await getDiagnosis(selectedAnomaly.id));
    }
    await refreshMission();
  });

  const anomalyModels = compatibleModels.filter((model) => model.task === "ANOMALY_DETECTION");
  const predictionModels = compatibleModels.filter((model) => model.task === "RISK_ESTIMATION");
  const diagnosisModels = compatibleModels.filter((model) => model.task === "FAULT_CLASSIFICATION");
  const output = activeInference?.outputs ?? {};
  const anomalyOutput = output.anomaly as Record<string, unknown> | undefined;
  const explanationItems = (output.explanations as Array<Record<string, unknown>> | undefined) ?? [];
  const hypotheses = (output.hypotheses as Array<Record<string, unknown>> | undefined) ?? diagnosis?.hypotheses ?? [];

  return (
    <div>
      <SectionHeading kicker="ANALYTICS WORKSPACE" title="Intelligence & diagnosis" description="Invoke available registered models against current synthetic run data; unavailable models produce no scores." action={<StatusBadge tone={intelligenceStatus?.pipeline_status === "READY" ? "success" : "neutral"}>{intelligenceStatus?.pipeline_status ?? "LOADING"}</StatusBadge>} />
      <div className="source-note"><Icon name="info" size={14} /><span>Model outputs are synthetic research estimates, not calibrated flight probabilities or validated spacecraft fault modes. No result is substituted when a compatible model is unavailable.</span></div>

      <div className="mt-5 grid gap-4 xl:grid-cols-3">
        <Panel title="Anomaly detection" description="Model inference is an explicit action and may persist a detected anomaly.">
          <div className="mb-3 flex items-center justify-between gap-3"><label className="eyebrow" htmlFor="intelligence-subsystem">SUBSYSTEM</label><select id="intelligence-subsystem" className="field-input" value={selectedSubsystem} onChange={(event) => setSelectedSubsystem(event.target.value as SubsystemKey | "ALL")}><option value="ALL">Select subsystem</option>{subsystems.map((item) => <option key={item} value={item}>{item}</option>)}</select></div>
          <ModelAvailability count={anomalyModels.length} />
          <button type="button" className="button-secondary mt-3 w-full justify-center" onClick={detect} disabled={!currentRun || selectedSubsystem === "ALL" || busyAction !== ""}>
            <Icon name="activity" size={15} /> {busyAction === "anomaly" ? "Evaluating…" : "Run anomaly detection"}
          </button>
          {activeInference?.task === "ANOMALY_DETECTION" && <InferenceSummary result={activeInference}><div className="mt-3 grid grid-cols-2 gap-2"><ValueTile label="ANOMALOUS" value={anomalyOutput?.is_anomaly === true ? "YES" : anomalyOutput?.is_anomaly === false ? "NO" : "—"} /><ValueTile label="SCORE" value={typeof anomalyOutput?.score === "number" ? anomalyOutput.score.toPrecision(4) : "—"} /></div></InferenceSummary>}
          {anomalies.filter((item) => item.run_id === currentRun?.id).length > 0 && <p className="mt-3 text-[10px] text-slate-500">{anomalies.filter((item) => item.run_id === currentRun?.id).length} run anomaly record(s)</p>}
        </Panel>

        <Panel title="Failure prediction" description="Risk estimate uses an explicit supported future simulation-step horizon.">
          <div className="mb-3 flex items-center justify-between gap-3"><label className="eyebrow" htmlFor="prediction-horizon">HORIZON (STEPS)</label><input id="prediction-horizon" className="field-input w-24" type="number" min={1} max={10000} value={horizon} onChange={(event) => setHorizon(Math.max(1, Math.min(10000, Number(event.target.value))))} /></div>
          <ModelAvailability count={predictionModels.length} />
          <button type="button" className="button-secondary mt-3 w-full justify-center" onClick={predict} disabled={!currentRun || selectedSubsystem === "ALL" || busyAction !== ""}>
            <Icon name="spark" size={15} /> {busyAction === "prediction" ? "Evaluating…" : "Request prediction"}
          </button>
          {activeInference?.task === "RISK_ESTIMATION" && <InferenceSummary result={activeInference}><div className="mt-3 grid grid-cols-2 gap-2"><ValueTile label="RISK SCORE" value={typeof output.risk_score === "number" ? `${(output.risk_score * 100).toFixed(1)}%` : "—"} /><ValueTile label="HORIZON" value={`${horizon} steps`} /></div><ExplanationList items={explanationItems} /></InferenceSummary>}
          <div className="mt-4 border-t border-line pt-3"><p className="eyebrow mb-2">PERSISTED PREDICTIONS</p>{predictions.slice(0, 3).map((prediction) => <div key={prediction.id} className="flex items-center justify-between gap-3 py-1.5 text-[10px]"><span className="text-slate-400">{prediction.subsystem} · {prediction.target}</span><span className="font-mono text-slate-300">{prediction.risk_score === null ? prediction.status : `${(prediction.risk_score * 100).toFixed(1)}%`}</span></div>)}{predictions.length === 0 && <p className="text-[10px] text-slate-600">No predictions have been persisted for this run.</p>}</div>
        </Panel>

        <Panel title="Fault diagnosis" description="Diagnosis is linked to a persisted anomaly and preserves model uncertainty.">
          <ModelAvailability count={diagnosisModels.length} />
          <div className="mt-3">
            <label className="eyebrow mb-1.5 block" htmlFor="anomaly-select">ANOMALY EVIDENCE</label>
            <select id="anomaly-select" className="field-input w-full" value={selectedAnomaly?.id ?? ""} onChange={async (event) => {
              const anomalyId = event.target.value;
              setSelectedAnomalyId(anomalyId);
              if (!anomalyId) { setDiagnosis(null); return; }
              try {
                setDiagnosis(await getDiagnosis(anomalyId));
              } catch (reason) {
                setDiagnosis(null);
                reportError(reason instanceof Error ? reason.message : "Unable to load the selected anomaly diagnosis.");
              }
            }}>
              <option value="">No anomaly selected</option>
              {anomalies.map((anomaly) => <option key={anomaly.id} value={anomaly.id}>{anomaly.subsystem} · {anomaly.metric_key} · {new Date(anomaly.detected_at).toISOString().slice(11, 19)}Z</option>)}
            </select>
          </div>
          <button type="button" className="button-secondary mt-3 w-full justify-center" onClick={diagnose} disabled={!selectedAnomaly || busyAction !== ""}>
            <Icon name="layers" size={15} /> {busyAction === "diagnosis" ? "Diagnosing…" : "Run diagnosis"}
          </button>
          {activeInference?.task === "FAULT_CLASSIFICATION" && <InferenceSummary result={activeInference}><div className="mt-3 space-y-2">{hypotheses.length ? hypotheses.map((item, index) => <div key={`${String(item.fault_class)}-${index}`} className="rounded-md border border-line bg-[#091522] p-2.5"><div className="flex justify-between gap-3"><span className="font-mono text-[10px] text-slate-200">{String(item.fault_class)}</span><span className="font-mono text-[10px] text-cyan-200">{typeof item.confidence === "number" ? `${(item.confidence * 100).toFixed(1)}%` : "score not provided"}</span></div><p className="mt-1 text-[10px] leading-4 text-muted">{String(item.rationale ?? item.score_semantics ?? "No explanation supplied by the model.")}</p></div>) : <p className="text-xs text-muted">Model returned no fault hypotheses.</p>}</div></InferenceSummary>}
          {diagnosis && <p className="mt-3 text-[10px] text-slate-500">Saved diagnosis · {diagnosis.status} · {diagnosis.model_version_id ?? "no model version"}</p>}
        </Panel>
      </div>

      <Panel title="Model registry status" description="Backend-reported model availability and provenance." className="mt-4">
        {intelligenceStatus?.models.length ? <div className="table-wrap"><table className="data-table"><thead><tr><th>TASK</th><th>SUBSYSTEM</th><th>MODEL</th><th>FRAMEWORK</th><th>STATUS</th><th>RUNTIME</th></tr></thead><tbody>{intelligenceStatus.models.map((model) => <tr key={model.id}><td>{model.task}</td><td>{model.subsystem ?? "—"}</td><td className="font-mono">{model.algorithm ?? model.id.slice(0, 8)}</td><td>{model.framework ?? "—"}</td><td>{model.status}</td><td>{model.runtime_available ? "AVAILABLE" : "UNAVAILABLE"}</td></tr>)}</tbody></table></div> : <EmptyChart label="No registered models are reported by the backend" hint="Train and register a model before requesting inference; no model output is fabricated." />}
      </Panel>

      <Panel title="Latest inference provenance" description="Each result retains model, feature pipeline, input window, generation time, and limitations." className="mt-4">
        {activeInference ? <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4"><ValueTile label="STATUS" value={activeInference.status} /><ValueTile label="MODEL VERSION" value={activeInference.model_version_id ?? "—"} /><ValueTile label="FEATURE PIPELINE" value={activeInference.feature_pipeline_version} /><ValueTile label="GENERATED (UTC)" value={new Date(activeInference.generated_at).toISOString()} /></div> : <EmptyChart label="Run an inference request to view its backend result" hint={currentRun ? "Select a subsystem and request inference to retrieve the current backend status." : "Create or select a simulation run first."} />}
        {activeInference?.warnings.map((warning) => <p key={warning} className="mt-3 text-[10px] leading-4 text-amber-100/70">{warning}</p>)}
      </Panel>
    </div>
  );
}

function ModelAvailability({ count }: { count: number }) {
  return <div className="flex items-center justify-between rounded-md border border-line bg-[#091522] px-3 py-2"><span className="text-[10px] text-slate-400">Compatible registry entries</span><StatusBadge tone={count ? "info" : "neutral"}>{count ? `${count} MODEL(S)` : "NO MODEL"}</StatusBadge></div>;
}

function InferenceSummary({ result, children }: { result: InferenceResult; children: ReactNode }) {
  return <div className="mt-3 rounded-lg border border-line bg-[#0a1725] p-3"><div className="flex items-center justify-between gap-3"><span className="eyebrow">{result.task}</span><StatusBadge tone={result.status === "AVAILABLE" ? "success" : result.status === "FAILED" ? "danger" : "warning"}>{result.status}</StatusBadge></div>{result.status === "AVAILABLE" ? children : <p className="mt-2 text-[10px] leading-4 text-muted">{result.warnings.join(" ") || "No output is available."}</p>}{result.score_semantics && <p className="mt-3 text-[9px] leading-4 text-slate-600">{result.score_semantics}</p>}</div>;
}

function ValueTile({ label, value }: { label: string; value: string }) {
  return <div className="min-w-0 rounded-md border border-line bg-[#091522] p-2.5"><p className="eyebrow">{label}</p><p className="mt-1 truncate font-mono text-[10px] text-slate-200">{value}</p></div>;
}

function ExplanationList({ items }: { items: Array<Record<string, unknown>> }) {
  if (!items.length) return null;
  return <div className="mt-3"><p className="eyebrow mb-2">MODEL EXPLANATION</p>{items.slice(0, 4).map((item, index) => <p className="py-1 text-[10px] text-slate-400" key={`${String(item.feature)}-${index}`}>{String(item.feature)}: {String(item.contribution ?? item.value ?? item.importance ?? "reported")}</p>)}</div>;
}

import { useMemo, useRef, useState } from "react";
import { approveRecoveryPlan, createRecoveryPlan, executeRecoveryPlan } from "../../api/client";
import { useMission } from "../../app/MissionContext";
import { Icon } from "../../components/Icon";
import { Panel } from "../../components/Panel";
import { SectionHeading } from "../../components/SectionHeading";
import { StatusBadge } from "../../components/StatusBadge";
import type { PlanStatus, RecoveryAction, RecoveryPlan } from "../../types/mission";

const guardrails = [
  "Simulation-only executor",
  "Profile allowlisted action catalog",
  "Run-scoped valid evidence and diagnosis",
  "Independent operator approval where required",
  "Pre-execution safety revalidation",
  "Post-action synthetic verification and audit",
];

const statusTone: Record<PlanStatus, "success" | "warning" | "danger" | "info" | "neutral"> = {
  PROPOSED: "info",
  BLOCKED: "danger",
  PENDING_APPROVAL: "warning",
  APPROVED: "info",
  REJECTED: "neutral",
  EXECUTING: "info",
  VERIFIED: "success",
  FAILED: "danger",
  ABORTED: "warning",
  CANCELLED: "neutral",
  INCOMPLETE: "warning",
};

function legacyVarianceOnly(action: RecoveryAction): boolean {
  const verification = action.verification_result;
  return Boolean(
    verification
    && !("method" in verification && verification.method === "OBJECTIVE_BASELINE")
    && ("status" in verification),
  );
}

export function RecoveryPage() {
  const {
    currentRun, anomalies, recoveryPlans, recoveryCatalog, refreshRecovery,
    reportError, selectedSubsystem,
  } = useMission();
  const [selectedAnomalyId, setSelectedAnomalyId] = useState("");
  const [selectedPlanId, setSelectedPlanId] = useState("");
  const [busyAction, setBusyAction] = useState("");
  const lock = useRef(false);
  const runAnomalies = anomalies.filter((anomaly) => anomaly.run_id === currentRun?.id);
  const selectedAnomaly = runAnomalies.find((anomaly) => anomaly.id === selectedAnomalyId)
    ?? runAnomalies.find((anomaly) => selectedSubsystem === "ALL" || anomaly.subsystem === selectedSubsystem)
    ?? runAnomalies[0];
  const visiblePlans = useMemo(() => recoveryPlans.filter((plan) => !currentRun || plan.run_id === currentRun.id), [recoveryPlans, currentRun]);
  const selectedPlan = visiblePlans.find((plan) => plan.id === selectedPlanId) ?? visiblePlans[0];
  const existingPlan = selectedAnomaly && visiblePlans.find((plan) => plan.anomaly_id === selectedAnomaly.id);

  const perform = async (label: string, operation: () => Promise<void>) => {
    if (lock.current) return;
    lock.current = true;
    setBusyAction(label);
    reportError(null);
    try {
      await operation();
    } catch (reason) {
      reportError(reason instanceof Error ? reason.message : "Recovery request failed.");
    } finally {
      lock.current = false;
      setBusyAction("");
    }
  };

  const propose = () => perform("plan", async () => {
    if (!currentRun || !selectedAnomaly) throw new Error("A current simulation run and anomaly are required.");
    const plan = await createRecoveryPlan(currentRun.id, selectedAnomaly.id);
    setSelectedPlanId(plan.id);
    await refreshRecovery();
  });
  const approve = (plan: RecoveryPlan) => perform(`approve:${plan.id}`, async () => {
    const updated = await approveRecoveryPlan(plan.id);
    setSelectedPlanId(updated.id);
    await refreshRecovery();
  });
  const execute = (plan: RecoveryPlan) => perform(`execute:${plan.id}`, async () => {
    const updated = await executeRecoveryPlan(plan.id);
    setSelectedPlanId(updated.id);
    await refreshRecovery();
  });

  return (
    <div>
      <SectionHeading kicker="FAULT DETECTION / ISOLATION / RECOVERY" title="Recovery console" description="Review evidence, recommendations, safety checks, independent approval, and simulator-only execution." action={<StatusBadge tone="info">VIRTUAL SIMULATOR ONLY</StatusBadge>} />
      <div className="source-note"><Icon name="shield" size={14} /><span>Model output can inform diagnosis but cannot authorize or directly execute an action. No real spacecraft command path exists.</span></div>

      <div className="mt-5 grid gap-4 xl:grid-cols-[minmax(0,1.3fr)_minmax(290px,0.7fr)]">
        <Panel title="Recovery decision" description="A plan is bound to an anomaly, diagnosis, profile revision, evidence readings, and catalog revision.">
          <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto]">
            <label className="block"><span className="eyebrow mb-1.5 block">CURRENT RUN ANOMALY</span><select className="field-input w-full" value={selectedAnomaly?.id ?? ""} onChange={(event) => setSelectedAnomalyId(event.target.value)}><option value="">Select run anomaly</option>{runAnomalies.map((anomaly) => <option key={anomaly.id} value={anomaly.id}>{anomaly.subsystem} · {anomaly.metric_key} · {anomaly.severity} · {new Date(anomaly.detected_at).toISOString().slice(11, 19)}Z</option>)}</select></label>
            <button type="button" className="button-primary self-end" onClick={propose} disabled={!currentRun || !selectedAnomaly || !!existingPlan || busyAction !== ""}>
              <Icon name="shield" size={14} /> {busyAction === "plan" ? "Assessing…" : existingPlan ? "Plan already recorded" : "Assess & recommend"}
            </button>
          </div>
          {selectedAnomaly && <div className="mt-4 rounded-lg border border-line bg-[#091522] p-3"><div className="flex flex-wrap items-center justify-between gap-2"><span className="font-mono text-xs text-slate-200">{selectedAnomaly.subsystem} · {selectedAnomaly.metric_key}</span><StatusBadge tone={selectedAnomaly.status === "OPEN" ? "warning" : "neutral"}>{selectedAnomaly.status} · {selectedAnomaly.severity}</StatusBadge></div><p className="mt-2 text-[10px] text-muted">Detected {new Date(selectedAnomaly.detected_at).toISOString()} · {selectedAnomaly.detector_kind} · evidence readings {selectedAnomaly.reading_ids.length}</p></div>}
          {!currentRun && <p className="mt-4 text-xs text-muted">Start a simulation before planning a recovery action.</p>}
          {currentRun && runAnomalies.length === 0 && <p className="mt-4 text-xs text-muted">No anomaly records exist for this run. Run a configured detector in the Intelligence workspace; ASTRA-X does not invent anomalies.</p>}
        </Panel>

        <Panel title="Safety interlocks" description="Deterministic backend checks and policy outcomes">
          <ul className="space-y-3">{guardrails.map((item, index) => <li key={item} className="flex items-center gap-3"><span className="grid h-5 w-5 place-items-center rounded-full border border-line bg-[#091522] font-mono text-[9px] text-slate-500">{String(index + 1).padStart(2, "0")}</span><span className="text-[11px] text-slate-400">{item}</span></li>)}</ul>
          <p className="mt-4 border-t border-line pt-3 text-[10px] leading-4 text-slate-500">The API response for each plan is authoritative. A recommendation or successful HTTP response alone is not authorization.</p>
        </Panel>
      </div>

      <Panel title="Recovery plans" description="Plan status distinguishes recommendation, approval, execution, and verification." className="mt-4">
        {visiblePlans.length === 0 ? <div className="table-empty">No recovery plans are recorded for the selected run.</div> : (
          <div className="table-wrap"><table className="data-table"><thead><tr><th>PROPOSED (UTC)</th><th>ANOMALY</th><th>RECOMMENDED ACTION</th><th>OPERATING MODE</th><th>STATE</th><th>DETAILS</th></tr></thead><tbody>
            {visiblePlans.map((plan) => {
              const legacy = plan.actions.some(legacyVarianceOnly);
              return <tr key={plan.id}><td className="font-mono">{new Date(plan.proposed_at).toISOString().replace("T", " ").slice(0, 19)}</td><td>{plan.anomaly_id ? anomalies.find((anomaly) => anomaly.id === plan.anomaly_id)?.metric_key ?? plan.anomaly_id.slice(0, 8) : "—"}</td><td>{plan.actions[0]?.action_id ?? "No action selected"}</td><td>{plan.operating_mode}</td><td><StatusBadge tone={legacy && plan.status === "VERIFIED" ? "warning" : statusTone[plan.status]}>{legacy && plan.status === "VERIFIED" ? "VERIFIED · LEGACY" : plan.status}</StatusBadge></td><td><button type="button" className="text-[10px] text-cyan-200" onClick={() => setSelectedPlanId(plan.id)}>Review</button></td></tr>;
            })}
          </tbody></table></div>
        )}
      </Panel>

      {selectedPlan && (
        <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,1.25fr)_minmax(290px,0.75fr)]">
          <Panel title="Selected plan review" description={`Plan ${selectedPlan.id} · catalog ${selectedPlan.action_catalog_revision}`}>
            <div className="flex flex-wrap items-center justify-between gap-3"><StatusBadge tone={selectedPlan.status === "VERIFIED" && selectedPlan.actions.some(legacyVarianceOnly) ? "warning" : statusTone[selectedPlan.status]}>{selectedPlan.status === "VERIFIED" && selectedPlan.actions.some(legacyVarianceOnly) ? "VERIFIED · LEGACY VARIANCE ONLY" : selectedPlan.status}</StatusBadge><span className="font-mono text-[10px] text-slate-500">{selectedPlan.evidence_reading_ids.length} evidence reading(s)</span></div>
            <p className="mt-3 text-xs leading-5 text-slate-300">{selectedPlan.rationale}</p>
            {selectedPlan.expires_at && <p className="mt-2 text-[10px] text-amber-100/70">Approval expires: {new Date(selectedPlan.expires_at).toISOString()}</p>}
            <div className="mt-4"><p className="eyebrow mb-2">RECOMMENDATIONS</p>{selectedPlan.recommendations.length ? selectedPlan.recommendations.map((recommendation, index) => <div key={`${String(recommendation.action_id)}-${index}`} className="mb-2 rounded-md border border-line bg-[#091522] p-3"><div className="flex flex-wrap items-center justify-between gap-2"><span className="font-mono text-[10px] text-slate-200">{String(recommendation.action_id)}</span><span className="text-[9px] text-slate-500">{String(recommendation.risk)} · profile permitted: {String(recommendation.permitted_by_profile)}</span></div><p className="mt-1 text-[10px] text-muted">{String(recommendation.description)}</p></div>) : <p className="text-[10px] text-muted">No supported recovery action was recommended.</p>}</div>
            <div className="mt-4"><p className="eyebrow mb-2">DETERMINISTIC SAFETY CHECKS</p><div className="max-h-64 space-y-1 overflow-auto">{selectedPlan.safety_checks.map((check) => <div key={check.check_id} className="flex flex-wrap items-start gap-2 border-b border-line/60 py-2 text-[10px]"><StatusBadge tone={check.result === "PASS" ? "success" : check.result === "BLOCK" ? "danger" : "neutral"}>{check.result}</StatusBadge><span className="font-mono text-slate-300">{check.check_id}</span><span className="min-w-[180px] flex-1 text-muted">{check.reason}</span><time className="text-slate-600">{new Date(check.evaluated_at).toISOString()}</time></div>)}</div></div>
            {selectedPlan.status === "PENDING_APPROVAL" && (
              <div className="mt-4 rounded-lg border border-amber-300/15 bg-amber-300/[0.035] p-3">
                <p className="text-[10px] leading-4 text-muted">Approval uses the API's APPROVER or ADMIN role and rejects self-approval. Configure the role credential through <span className="text-cyan-100">API access</span> in the top bar if required.</p>
                <button type="button" className="button-primary mt-3" onClick={() => approve(selectedPlan)} disabled={busyAction !== ""}>{busyAction === `approve:${selectedPlan.id}` ? "Revalidating…" : "Approve simulated action"}</button>
              </div>
            )}
            {selectedPlan.status === "APPROVED" && <div className="mt-4 rounded-lg border border-cyan-300/15 bg-cyan-300/[0.035] p-3"><p className="text-xs text-cyan-100/80">Plan is approved. Execution will queue the allowlisted action for a subsequent simulator step.</p><button type="button" className="button-primary mt-3" onClick={() => execute(selectedPlan)} disabled={busyAction !== ""}>{busyAction === `execute:${selectedPlan.id}` ? "Queueing…" : "Execute in simulator"}</button></div>}
            <div className="mt-4 rounded-lg border border-amber-400/15 bg-amber-400/[0.035] p-3 text-[10px] leading-4 text-amber-100/70"><Icon name="alert" size={14} className="mr-2 inline" />Simulation-only. Verification indicates a synthetic metric outcome, not physical spacecraft stabilization.</div>
          </Panel>
          <Panel title="Action lifecycle" description="Backend action state and post-simulation verification">
            {selectedPlan.actions.length ? selectedPlan.actions.map((action) => {
              const verification = action.verification_result ?? {};
              const legacy = legacyVarianceOnly(action);
              const objectiveResults = Array.isArray(verification.objective_results)
                ? verification.objective_results as Array<Record<string, unknown>>
                : [];
              return <div key={action.id} className="mb-3 rounded-lg border border-line bg-[#091522] p-3 last:mb-0"><div className="flex items-start justify-between gap-2"><div><p className="font-mono text-xs text-slate-200">{action.action_id}</p><p className="mt-1 text-[10px] text-muted">{action.target_subsystem} · {action.id.slice(0, 8)}</p></div><StatusBadge tone={legacy && action.status === "SUCCEEDED" ? "warning" : action.status === "SUCCEEDED" ? "success" : action.status === "FAILED" ? "danger" : action.status === "RUNNING" ? "info" : "warning"}>{legacy ? `${action.status} · LEGACY` : action.status}</StatusBadge></div><p className="mt-3 text-[10px] text-slate-400">Verification: {String(verification.status ?? "NOT STARTED")}</p>{typeof verification.reason === "string" && <p className="mt-1 text-[10px] leading-4 text-muted">{verification.reason}</p>}
                {legacy && <p role="note" className="mt-3 rounded border border-amber-300/20 bg-amber-300/[0.05] p-2 text-[10px] leading-4 text-amber-100">LEGACY VARIANCE-ONLY RESULT — this historical outcome does not establish that subsystem health was restored. Original records and audit history are unchanged.</p>}
                {!legacy && objectiveResults.length > 0 && <div className="mt-3 space-y-2"><p className="eyebrow">OBJECTIVE CHECKS · {String(verification.method ?? "UNKNOWN METHOD")}</p>{objectiveResults.map((objective, index) => <div key={`${String(objective.metric_key)}-${index}`} className="flex flex-wrap items-center gap-2 text-[10px]"><StatusBadge tone={objective.status === "VERIFIED" ? "success" : objective.status === "FAILED" ? "danger" : "warning"}>{String(objective.status)}</StatusBadge><span className="font-mono text-slate-200">{String(objective.metric_key)}</span><span className="text-muted">{String(objective.direction)} · {String(objective.unit)}</span></div>)}</div>}
                {action.error_code && <p className="mt-1 font-mono text-[9px] text-rose-200/70">{action.error_code}</p>}</div>;
            }) : <div className="table-empty">No action is authorized for this plan.</div>}
          </Panel>
        </div>
      )}

      <Panel title="Catalog and audit boundary" description={recoveryCatalog ? `${recoveryCatalog.catalog_revision} · ${recoveryCatalog.execution_scope}` : "Loading action catalog"} className="mt-4">
        <div className="table-wrap"><table className="data-table"><thead><tr><th>ACTION ID</th><th>SUBSYSTEM</th><th>RISK</th><th>HUMAN APPROVAL</th><th>AUTONOMOUS ELIGIBLE</th><th>REPEAT LIMIT</th></tr></thead><tbody>{(recoveryCatalog?.actions ?? []).map((action) => <tr key={action.action_id}><td className="font-mono">{action.action_id}</td><td>{action.subsystem}</td><td>{action.risk}</td><td>{action.requires_human_approval ? "REQUIRED" : "POLICY DEPENDENT"}</td><td>{action.autonomous_eligible ? "YES" : "NO"}</td><td>{action.max_executions_per_run}</td></tr>)}</tbody></table></div>
      </Panel>
    </div>
  );
}

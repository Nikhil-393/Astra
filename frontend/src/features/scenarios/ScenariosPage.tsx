import { useMemo, useRef, useState } from "react";
import {
  activateProfile,
  createProfile,
  createScenario,
  createSpacecraft,
} from "../../api/client";
import { useMission } from "../../app/MissionContext";
import { Icon } from "../../components/Icon";
import { Panel } from "../../components/Panel";
import { SectionHeading } from "../../components/SectionHeading";
import { StatusBadge } from "../../components/StatusBadge";
import type { FaultInjection, OperatingProfile } from "../../types/mission";
import { RunControls } from "../shared/RunControls";

const metricDefinitions = [
  { subsystem: "POWER" as const, metric_key: "bus_voltage", unit: "V", description: "Synthetic electrical bus signal" },
  { subsystem: "THERMAL" as const, metric_key: "radiator_temp", unit: "degC", description: "Synthetic radiator temperature signal" },
  { subsystem: "COMMUNICATION" as const, metric_key: "packet_delivery_ratio", unit: "ratio", description: "Synthetic packet delivery signal" },
  { subsystem: "PROPULSION" as const, metric_key: "thrust_estimate_n", unit: "N", description: "Synthetic thrust estimate signal" },
];

export function ScenariosPage() {
  const {
    spacecraft, profiles, scenarios, presets, recoveryCatalog,
    selectedSpacecraftId, selectedScenarioId, setSelectedScenarioId,
    setSelectedSpacecraftId, refreshConfiguration, currentRun,
    reportError, loading,
  } = useMission();
  const [spacecraftName, setSpacecraftName] = useState("ASTRA-X Virtual Vehicle");
  const [scenarioName, setScenarioName] = useState("");
  const [presetId, setPresetId] = useState("normal_baseline");
  const [seed, setSeed] = useState(() => Math.floor(Math.random() * 2_000_000_000) + 1);
  const [maxSteps, setMaxSteps] = useState(40);
  const [permittedActions, setPermittedActions] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const activeProfile = profiles.find((profile) => profile.status === "ACTIVE");
  const selectedPreset = useMemo(() => presets.find((preset) => preset.preset_id === presetId), [presets, presetId]);
  const selectedScenario = scenarios.find((scenario) => scenario.id === selectedScenarioId);

  const perform = async (operation: () => Promise<void>) => {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    reportError(null);
    try {
      await operation();
    } catch (reason) {
      reportError(reason instanceof Error ? reason.message : "Scenario operation failed.");
    } finally {
      lock.current = false;
      setBusy(false);
    }
  };

  const handleCreateProfile = () => perform(async () => {
    let spacecraftId = selectedSpacecraftId;
    if (!spacecraftId) {
      const vehicle = await createSpacecraft(spacecraftName, "Synthetic ASTRA-X research simulation vehicle.");
      spacecraftId = vehicle.id;
      setSelectedSpacecraftId(spacecraftId);
    }
    const profile = await createProfile(spacecraftId, {
      source_policy: "SIMULATED_ONLY",
      metric_definitions: metricDefinitions,
      synthetic_limits: [],
      detector_policy: {},
      fdir_policy: {
        autonomous_simulation_enabled: false,
        approval_required: true,
        permitted_action_ids: permittedActions,
        confidence_policy_ref: "astra-x-fdir-default-v1",
        rate_limit_policy_ref: "astra-x-fdir-default-v1",
      },
    });
    await activateProfile(profile.id);
    await refreshConfiguration(spacecraftId);
  });

  const handleCreateScenario = () => perform(async () => {
    if (!selectedSpacecraftId || !activeProfile || !selectedPreset) {
      throw new Error("An active synthetic profile and a simulator preset are required.");
    }
    const scenario = await createScenario(selectedSpacecraftId, {
      name: scenarioName.trim() || selectedPreset.name,
      description: `${selectedPreset.description} Synthetic values only.`,
      profile_revision_id: activeProfile.id,
      seed,
      step_policy: { mode: "STEP", interval_seconds: 1, max_steps: maxSteps },
      operating_profile: selectedPreset.operating_profile as OperatingProfile,
      faults: selectedPreset.faults as FaultInjection[],
    });
    await refreshConfiguration(selectedSpacecraftId);
    setSelectedScenarioId(scenario.id);
  });

  const faultCount = selectedPreset?.faults.length ?? 0;
  const needProfile = !activeProfile;

  return (
    <div>
      <SectionHeading
        kicker="CONTROLLED EXPERIMENTS"
        title="Scenario laboratory"
        description="Configure repeatable synthetic runs, then start, pause, resume, stop, or reset the selected mission."
        action={<StatusBadge tone="info">SIMULATION ONLY</StatusBadge>}
      />
      <div className="source-note"><Icon name="info" size={14} /><span>Generator values, seeded noise, presets, fault labels, and recovery effects are synthetic. They are not real spacecraft telemetry or operating limits.</span></div>

      <div className="mt-5 grid gap-4 xl:grid-cols-[minmax(0,1.15fr)_minmax(300px,0.85fr)]">
        <Panel title={needProfile ? "Mission setup" : "Scenario configuration"} description="Versioned profile and scenario records are created through the FastAPI contract.">
          {needProfile ? (
            <div className="space-y-4">
              {!selectedSpacecraftId && (
                <label className="block">
                  <span className="eyebrow mb-1.5 block">VIRTUAL SPACECRAFT NAME</span>
                  <input className="field-input w-full" value={spacecraftName} maxLength={160} onChange={(event) => setSpacecraftName(event.target.value)} />
                </label>
              )}
              <div>
                <p className="eyebrow">PERMITTED SIMULATED RECOVERY ACTIONS</p>
                <p className="mt-1 text-[10px] leading-4 text-muted">Optional profile allowlist. Every selected action still requires diagnosis, safety checks, and human approval under this profile.</p>
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  {(recoveryCatalog?.actions ?? []).map((action) => (
                    <label key={action.action_id} className="flex items-start gap-2 rounded-md border border-line bg-[#091522] p-2.5 text-[10px]">
                      <input
                        type="checkbox"
                        checked={permittedActions.includes(action.action_id)}
                        onChange={(event) => setPermittedActions((current) => event.target.checked
                          ? [...current, action.action_id]
                          : current.filter((id) => id !== action.action_id))}
                      />
                      <span className="min-w-0"><span className="block font-mono text-slate-300">{action.action_id}</span><span className="mt-1 block text-muted">{action.risk} · {action.description}</span></span>
                    </label>
                  ))}
                </div>
              </div>
              <button type="button" className="button-primary" onClick={handleCreateProfile} disabled={busy || loading || (spacecraft.length > 0 && !selectedSpacecraftId)}>
                <Icon name="plus" size={14} /> {busy ? "Creating profile…" : "Create and activate synthetic profile"}
              </button>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block"><span className="eyebrow mb-1.5 block">SCENARIO NAME</span><input className="field-input w-full" placeholder="Scenario name" value={scenarioName} maxLength={160} onChange={(event) => setScenarioName(event.target.value)} /></label>
                <label className="block"><span className="eyebrow mb-1.5 block">PRESET</span><select className="field-input w-full" value={presetId} onChange={(event) => setPresetId(event.target.value)}>{presets.map((preset) => <option key={preset.preset_id} value={preset.preset_id}>{preset.name}</option>)}</select></label>
                <label className="block"><span className="eyebrow mb-1.5 block">RANDOM SEED</span><input className="field-input w-full font-mono" type="number" value={seed} onChange={(event) => setSeed(Number(event.target.value))} /></label>
                <label className="block"><span className="eyebrow mb-1.5 block">MAX SIMULATION STEPS</span><input className="field-input w-full" type="number" min={10} max={10000} value={maxSteps} onChange={(event) => setMaxSteps(Math.max(10, Math.min(10000, Number(event.target.value))))} /></label>
              </div>
              <div className="rounded-lg border border-line bg-[#091522] p-3">
                <div className="flex items-center justify-between gap-3"><span className="eyebrow">FAULT INJECTION</span><StatusBadge tone={faultCount ? "warning" : "neutral"}>{faultCount} CONFIGURED</StatusBadge></div>
                {faultCount ? <div className="mt-3 space-y-2">{selectedPreset?.faults.map((fault) => <div key={fault.fault_id} className="flex flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-2 text-[10px]"><span className="font-mono text-slate-300">{fault.subsystem} · {fault.metric_key}</span><span className="text-amber-200/75">{fault.fault_type} · step {fault.injection_step}</span></div>)}</div> : <p className="mt-2 text-[10px] text-muted">Normal baseline; no faults are injected.</p>}
              </div>
              <button type="button" className="button-primary" onClick={handleCreateScenario} disabled={busy || !selectedPreset || !selectedSpacecraftId}>
                <Icon name="plus" size={14} /> {busy ? "Saving scenario…" : "Create scenario"}
              </button>
            </div>
          )}
        </Panel>

        <div className="space-y-4">
          <Panel title="Mission controls" description="Every control targets the selected backend simulation run.">
            <div className="flex flex-wrap items-center gap-2"><RunControls /></div>
            {currentRun && <div className="mt-4 space-y-2 border-t border-line pt-3 text-[10px]"><Detail label="RUN ID" value={currentRun.id} /><Detail label="STATUS" value={currentRun.status} /><Detail label="STEP" value={String(currentRun.step_index)} /><Detail label="SIMULATED AT" value={currentRun.simulated_at ? new Date(currentRun.simulated_at).toLocaleString() + " UTC" : "—"} /></div>}
          </Panel>
          <Panel title="Selected configuration" description="Backend records currently in use.">
            <div className="space-y-2">
              <Detail label="SPACECRAFT" value={spacecraft.find((item) => item.id === selectedSpacecraftId)?.name ?? "Not selected"} />
              <Detail label="ACTIVE PROFILE" value={activeProfile ? `Revision ${activeProfile.revision} · ${activeProfile.id.slice(0, 8)}` : "No active profile"} />
              <Detail label="SCENARIO" value={selectedScenario?.name ?? "No scenario selected"} />
              <Detail label="SEED" value={selectedScenario ? String(selectedScenario.seed) : "—"} />
            </div>
          </Panel>
        </div>
      </div>

      <Panel title="Saved scenarios" description="Select a saved scenario to create a fresh run; historical runs and telemetry remain preserved." className="mt-4">
        {scenarios.length === 0 ? <div className="table-empty">No scenarios are available for this spacecraft.</div> : (
          <div className="table-wrap"><table className="data-table"><thead><tr><th>SCENARIO</th><th>PRESET CONTENT</th><th>PROFILE</th><th>SEED</th><th>STEPS</th><th>SELECT</th></tr></thead><tbody>
            {scenarios.map((scenario) => <tr key={scenario.id}><td>{scenario.name}<small className="block text-slate-500">{scenario.id.slice(0, 8)}</small></td><td>{scenario.faults.length ? scenario.faults.map((fault) => fault.fault_type).join(", ") : "Normal synthetic baseline"}</td><td>{profiles.find((item) => item.id === scenario.profile_revision_id)?.revision ?? "—"}</td><td className="font-mono">{scenario.seed}</td><td>{scenario.step_policy.max_steps}</td><td><button type="button" className={selectedScenarioId === scenario.id ? "text-cyan-200" : "text-slate-500"} onClick={() => setSelectedScenarioId(scenario.id)}>{selectedScenarioId === scenario.id ? "SELECTED" : "Select"}</button></td></tr>)}
          </tbody></table></div>
        )}
      </Panel>
    </div>
  );
}

function Detail({ label, value }: { label: string; value: string }) {
  return <div className="flex items-center justify-between gap-3"><span className="eyebrow">{label}</span><span className="truncate font-mono text-[10px] text-slate-300">{value}</span></div>;
}

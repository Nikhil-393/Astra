import { useRef, useState } from "react";
import { createRun, pauseRun, resetRun, resumeRun, startRun, stopRun } from "../../api/client";
import { Icon } from "../../components/Icon";
import { useMission } from "../../app/MissionContext";

export function RunControls({ compact = false }: { compact?: boolean }) {
  const { currentRun, selectedScenarioId, setCurrentRun, reportError } = useMission();
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);

  const run = async (operation: () => Promise<void>) => {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    reportError(null);
    try {
      await operation();
    } catch (reason) {
      reportError(reason instanceof Error ? reason.message : "Simulation control request failed.");
    } finally {
      lock.current = false;
      setBusy(false);
    }
  };

  const create = () => run(async () => {
    if (!selectedScenarioId) throw new Error("Select or create a scenario before starting a simulation.");
    setCurrentRun(await createRun(selectedScenarioId));
  });
  const start = () => currentRun && run(async () => setCurrentRun(await startRun(currentRun.id)));
  const pause = () => currentRun && run(async () => setCurrentRun(await pauseRun(currentRun.id)));
  const resume = () => currentRun && run(async () => setCurrentRun(await resumeRun(currentRun.id)));
  const stop = () => currentRun && run(async () => setCurrentRun(await stopRun(currentRun.id)));
  const reset = () => currentRun && run(async () => setCurrentRun(await resetRun(currentRun.id)));

  const buttonClass = compact ? "button-secondary px-2.5 py-1.5 text-[10px]" : "button-secondary";
  const primaryClass = compact ? "button-primary px-2.5 py-1.5 text-[10px]" : "button-primary";

  if (!currentRun) {
    return <button type="button" className={primaryClass} onClick={create} disabled={busy || !selectedScenarioId}>
      <Icon name="play" size={14} /> {busy ? "Creating…" : "Create run"}
    </button>;
  }
  if (currentRun.status === "QUEUED") {
    return <button type="button" className={primaryClass} onClick={start} disabled={busy}>
      <Icon name="play" size={14} /> {busy ? "Starting…" : "Start"}
    </button>;
  }
  if (currentRun.status === "RUNNING") {
    return <div className="flex items-center gap-2">
      <button type="button" className={buttonClass} onClick={pause} disabled={busy}><Icon name="pause" size={13} /> Pause</button>
      <button type="button" className={`${buttonClass} text-rose-200`} onClick={stop} disabled={busy}>Stop</button>
    </div>;
  }
  if (currentRun.status === "PAUSED") {
    return <div className="flex items-center gap-2">
      <button type="button" className={primaryClass} onClick={resume} disabled={busy}><Icon name="play" size={14} /> Resume</button>
      <button type="button" className={`${buttonClass} text-rose-200`} onClick={stop} disabled={busy}>Stop</button>
    </div>;
  }
  return <button type="button" className={buttonClass} onClick={reset} disabled={busy}>
    <Icon name="refresh" size={13} /> {busy ? "Resetting…" : "Reset mission"}
  </button>;
}

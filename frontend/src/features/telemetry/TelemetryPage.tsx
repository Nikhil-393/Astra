import { useEffect, useMemo, useState } from "react";
import { useMission } from "../../app/MissionContext";
import { EmptyChart, LineChart } from "../../components/Chart";
import { Icon } from "../../components/Icon";
import { Panel } from "../../components/Panel";
import { SectionHeading } from "../../components/SectionHeading";
import { StatusBadge } from "../../components/StatusBadge";
import type { SubsystemKey } from "../../types/mission";
import { getNASAChannel, getNASAStatus, listNASAChannels, type NASAChannelData, type NASAChannelSummary } from "../../api/client";

const filters: { key: SubsystemKey | "ALL"; label: string }[] = [
  { key: "ALL", label: "All subsystems" },
  { key: "POWER", label: "Power" },
  { key: "THERMAL", label: "Thermal" },
  { key: "COMMUNICATION", label: "Communication" },
  { key: "PROPULSION", label: "Propulsion" },
];
const palette = ["#68c5d5", "#93a7c3", "#76b7a4", "#d1a96e", "#c38ca1", "#9aafd1"];

export function TelemetryPage() {
  const { currentRun, telemetry, selectedSubsystem, setSelectedSubsystem, socketStatus, dataLoading, refreshMission } = useMission();
  const [metricKey, setMetricKey] = useState("ALL");
  const [range, setRange] = useState("ALL");
  const [telemetrySource, setTelemetrySource] = useState<"SYNTHETIC" | "NASA_SMAP" | "NASA_MSL">("SYNTHETIC");
  const [nasaStatus, setNasaStatus] = useState<{ status: string; reason?: string; channel_count?: number } | null>(null);
  const [nasaChannels, setNasaChannels] = useState<NASAChannelSummary[]>([]);
  const [nasaChannelId, setNasaChannelId] = useState("");
  const [nasaChannel, setNasaChannel] = useState<NASAChannelData | null>(null);

  useEffect(() => {
    if (telemetrySource === "SYNTHETIC") return;
    const dataset = telemetrySource === "NASA_SMAP" ? "SMAP" : "MSL";
    void Promise.all([getNASAStatus(), listNASAChannels(dataset)])
      .then(([status, channels]) => {
        setNasaStatus(status);
        setNasaChannels(channels.items);
        setNasaChannelId((current) => channels.items.some((item) => item.channel_id === current) ? current : (channels.items[0]?.channel_id ?? ""));
      })
      .catch((error: unknown) => setNasaStatus({ status: "UNAVAILABLE", reason: error instanceof Error ? error.message : "NASA benchmark unavailable." }));
  }, [telemetrySource]);

  useEffect(() => {
    if (!nasaChannelId || telemetrySource === "SYNTHETIC") return;
    void getNASAChannel(nasaChannelId)
      .then(setNasaChannel)
      .catch((error: unknown) => setNasaStatus({ status: "UNAVAILABLE", reason: error instanceof Error ? error.message : "NASA channel unavailable." }));
  }, [nasaChannelId, telemetrySource]);

  const subsystemReadings = useMemo(() => telemetry.filter((reading) => selectedSubsystem === "ALL" || reading.subsystem === selectedSubsystem), [telemetry, selectedSubsystem]);
  const metricOptions = useMemo(
    () => Array.from(new Map(subsystemReadings.map((reading) => [`${reading.subsystem}:${reading.metric_key}`, reading])).values()),
    [subsystemReadings],
  );
  const visibleReadings = useMemo(() => {
    const threshold = range === "ALL" ? 0 : Date.now() - (range === "1H" ? 60 : range === "6H" ? 360 : 1440) * 60_000;
    return subsystemReadings.filter((reading) =>
      (metricKey === "ALL" || `${reading.subsystem}:${reading.metric_key}` === metricKey)
      && Date.parse(reading.observed_at) >= threshold,
    );
  }, [subsystemReadings, metricKey, range]);

  const chartSeries = useMemo(() => {
    if (selectedSubsystem === "ALL" && metricKey === "ALL") return [];
    const groups = new Map<string, typeof visibleReadings>();
    for (const reading of visibleReadings) {
      const key = `${reading.subsystem}:${reading.metric_key}`;
      groups.set(key, [...(groups.get(key) ?? []), reading]);
    }
    return Array.from(groups.entries()).map(([key, readings], index) => {
      const first = readings[0];
      return {
        name: `${first.subsystem} · ${first.metric_key} (${first.unit})`,
        color: palette[index % palette.length],
        points: readings.map((reading) => reading.value).filter((value): value is number => value !== null),
        key,
      };
    }).filter((series) => series.points.length > 0);
  }, [selectedSubsystem, metricKey, visibleReadings]);

  return (
    <div>
      <SectionHeading kicker="TELEMETRY EXPLORER" title="Telemetry stream" description="Inspect persisted run telemetry with subsystem, metric, quality, provenance, and UTC timestamps." action={<StatusBadge tone={socketStatus === "connected" ? "success" : socketStatus === "reconnecting" || socketStatus === "resyncing" ? "warning" : "neutral"}>{socketStatus.toUpperCase()}</StatusBadge>} />
      <div className="source-note"><Icon name="info" size={14} /><span>{telemetrySource === "SYNTHETIC" ? "Synthetic values come from the ASTRA-X simulator. No real telemetry or default operational limits are displayed." : "NASA benchmark telemetry is external, anonymized and not mapped to ASTRA-X subsystems. This mode has no FDIR or recovery connection."}</span></div>
      <div className="mt-4 flex flex-wrap items-end gap-3 rounded-lg border border-line bg-[#0a1725] p-3">
        <label><span className="eyebrow mb-1.5 block">TELEMETRY SOURCE</span><select className="field-input min-w-[220px]" value={telemetrySource} onChange={(event) => setTelemetrySource(event.target.value as typeof telemetrySource)}><option value="SYNTHETIC">ASTRA-X Synthetic</option><option value="NASA_SMAP">NASA SMAP</option><option value="NASA_MSL">NASA MSL</option></select></label>
        {telemetrySource !== "SYNTHETIC" && <label><span className="eyebrow mb-1.5 block">ANONYMIZED CHANNEL</span><select className="field-input min-w-[220px]" value={nasaChannelId} onChange={(event) => setNasaChannelId(event.target.value)}>{nasaChannels.map((channel) => <option key={channel.channel_id} value={channel.channel_id}>{channel.channel_id} · {channel.test_samples} test values</option>)}</select></label>}
      </div>
      {telemetrySource !== "SYNTHETIC" && <Panel title="NASA benchmark channel" description="Original pre-scaled test-array values with dataset-provided anomaly labels. No units or timestamps are invented." className="mt-4">
        {nasaStatus?.status === "UNAVAILABLE" ? <EmptyChart label="NASA benchmark unavailable" hint={nasaStatus.reason ?? "Dataset files are missing or malformed."} /> : !nasaChannel ? <EmptyChart label="Loading NASA channel…" /> : (
          <>
            <div className="mb-4 grid gap-3 sm:grid-cols-4">
              <div className="metric-stub"><p className="eyebrow">DATASET</p><p className="mt-2 font-mono text-lg text-slate-300">NASA {nasaChannel.dataset}</p></div>
              <div className="metric-stub"><p className="eyebrow">CHANNEL</p><p className="mt-2 font-mono text-lg text-slate-300">{nasaChannel.channel_id}</p></div>
              <div className="metric-stub"><p className="eyebrow">TEST SAMPLES</p><p className="mt-2 font-mono text-lg text-slate-300">{nasaChannel.test_samples}</p></div>
              <div className="metric-stub"><p className="eyebrow">GROUND-TRUTH ANOMALIES</p><p className="mt-2 font-mono text-lg text-slate-300">{nasaChannel.readings.filter((reading) => reading.anomaly_label === 1).length}</p></div>
            </div>
            <LineChart
              series={[{
                name: `NASA ${nasaChannel.dataset} · ${nasaChannel.channel_id}`,
                color: "#68c5d5",
                points: nasaChannel.readings.map((reading) => reading.value),
              }]}
              height={300}
              showLegend
            />
            <p className="mt-3 text-[10px] text-slate-500">X-axis uses sequence index; source timestamps are unavailable. Red anomaly markers are represented separately in labeled test metadata.</p>
          </>
        )}
      </Panel>}
      <div className="mt-5 grid gap-4 xl:grid-cols-[minmax(0,1.8fr)_minmax(270px,0.7fr)]">
        <Panel title="Subsystem trends" description="Numeric readings use their original units; no normalization or threshold overlays are applied.">
          <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-1.5">{filters.map((filter) => <button type="button" key={filter.key} className={`filter-chip ${selectedSubsystem === filter.key ? "filter-chip-active" : ""}`} onClick={() => { setSelectedSubsystem(filter.key); setMetricKey("ALL"); }}>{filter.label}</button>)}</div>
            <div className="flex gap-1">{["1H", "6H", "24H", "ALL"].map((option) => <button type="button" className={`range-chip ${range === option ? "range-chip-active" : ""}`} onClick={() => setRange(option)} key={option}>{option}</button>)}</div>
          </div>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <label className="flex items-center gap-2"><span className="eyebrow">METRIC</span><select className="field-input min-w-[220px]" value={metricKey} onChange={(event) => setMetricKey(event.target.value)}><option value="ALL">{selectedSubsystem === "ALL" ? "Select subsystem for chart" : "All configured metrics"}</option>{metricOptions.map((reading) => <option key={`${reading.subsystem}:${reading.metric_key}`} value={`${reading.subsystem}:${reading.metric_key}`}>{reading.subsystem} · {reading.metric_key} ({reading.unit})</option>)}</select></label>
            <button type="button" className="text-[10px] uppercase tracking-wider text-cyan-200/80" onClick={() => void refreshMission().catch(() => undefined)} disabled={dataLoading}>{dataLoading ? "Refreshing…" : "Refresh"}</button>
          </div>
          {chartSeries.length ? <LineChart series={chartSeries} height={300} showLegend /> : <EmptyChart label={!currentRun ? "No simulation run selected" : selectedSubsystem === "ALL" && metricKey === "ALL" ? "Select a subsystem and metric to chart" : "No readings in the selected window"} hint={!currentRun ? "Create or select a run to populate telemetry." : selectedSubsystem === "ALL" && metricKey === "ALL" ? "Choose a subsystem and metric above." : "Try a wider time window or refresh persisted telemetry."} />}
          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3">
            <span className="font-mono text-[9px] text-muted">{visibleReadings.length} API / LIVE READINGS</span>
            <span className="inline-flex items-center gap-1.5 text-[9px] text-slate-500"><Icon name="clock" size={12} /> Window: {range === "ALL" ? "all available" : `last ${range}`}</span>
          </div>
        </Panel>
        <Panel title="Run and stream" description="Current selected simulation context">
          <div className="space-y-3">
            <FilterField label="SIMULATION RUN" value={currentRun?.id ?? "No run selected"} />
            <FilterField label="RUN STATUS" value={currentRun?.status ?? "—"} />
            <FilterField label="SOCKET" value={socketStatus.toUpperCase()} />
            <FilterField label="READINGS IN VIEW" value={String(visibleReadings.length)} />
            <FilterField label="LAST OBSERVED" value={visibleReadings.length ? new Date(visibleReadings[visibleReadings.length - 1].observed_at).toISOString().replace("T", " ").slice(0, 19) + " UTC" : "—"} />
          </div>
          {socketStatus !== "connected" && currentRun && <p className="mt-4 rounded-md border border-amber-300/15 bg-amber-300/[0.04] p-3 text-[10px] leading-4 text-amber-100/70">Live event stream is {socketStatus}. The client will retry with backoff; refresh loads persisted telemetry from REST.</p>}
        </Panel>
      </div>
      <Panel title="Reading table" description="Persisted and de-duplicated streamed readings for the selected run and subsystem." className="mt-4">
        {!currentRun ? <EmptyChart label="Create or select a run to inspect telemetry" /> : visibleReadings.length === 0 ? <div className="table-empty">{dataLoading ? "Loading readings…" : "No readings match the selected filters."}</div> : (
          <div className="table-wrap max-h-[460px] overflow-auto"><table className="data-table"><thead><tr><th>OBSERVED AT (UTC)</th><th>SUBSYSTEM</th><th>METRIC</th><th>VALUE</th><th>QUALITY</th><th>VALID</th><th>SOURCE</th></tr></thead><tbody>
            {[...visibleReadings].reverse().map((reading) => <tr key={reading.id}><td className="font-mono">{new Date(reading.observed_at).toISOString().replace("T", " ").slice(0, 23)}</td><td>{reading.subsystem}</td><td>{reading.metric_key}</td><td className="font-mono">{reading.value === null ? "—" : `${reading.value} ${reading.unit}`}</td><td><StatusBadge tone={reading.quality === "VALID" ? "success" : "warning"}>{reading.quality}</StatusBadge></td><td>{reading.sensor_validity ? "YES" : "NO"}</td><td>{reading.source_type}</td></tr>)}
          </tbody></table></div>
        )}
      </Panel>
    </div>
  );
}

function FilterField({ label, value }: { label: string; value: string }) {
  return <div className="block"><span className="eyebrow mb-1.5 block">{label}</span><span className="block overflow-hidden text-ellipsis rounded-lg border border-line bg-[#091522] px-3 py-2.5 font-mono text-[10px] text-slate-400">{value}</span></div>;
}

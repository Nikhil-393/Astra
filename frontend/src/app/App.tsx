import { lazy, Suspense, useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { StatusBadge } from "../components/StatusBadge";
import { getHealth } from "../api/client";
import type { IconName } from "../components/Icon";
import { Icon } from "../components/Icon";
import { MissionProvider, useMission } from "./MissionContext";
import { ApiAccessSettings } from "./ApiAccessSettings";

const DashboardPage = lazy(() => import("../features/dashboard/DashboardPage").then((module) => ({ default: module.DashboardPage })));
const SpacecraftPage = lazy(() => import("../features/spacecraft/SpacecraftPage").then((module) => ({ default: module.SpacecraftPage })));
const TelemetryPage = lazy(() => import("../features/telemetry/TelemetryPage").then((module) => ({ default: module.TelemetryPage })));
const IntelligencePage = lazy(() => import("../features/intelligence/IntelligencePage").then((module) => ({ default: module.IntelligencePage })));
const RecoveryPage = lazy(() => import("../features/recovery/RecoveryPage").then((module) => ({ default: module.RecoveryPage })));
const ScenariosPage = lazy(() => import("../features/scenarios/ScenariosPage").then((module) => ({ default: module.ScenariosPage })));
const IncidentsPage = lazy(() => import("../features/incidents/IncidentsPage").then((module) => ({ default: module.IncidentsPage })));
const EvaluationPage = lazy(() => import("../features/evaluation/EvaluationPage").then((module) => ({ default: module.EvaluationPage })));

const navigation: { label: string; path: string; icon: IconName; group: string }[] = [
  { label: "Dashboard", path: "/dashboard", icon: "grid", group: "MISSION" },
  { label: "Spacecraft", path: "/spacecraft", icon: "orbit", group: "MISSION" },
  { label: "Telemetry", path: "/telemetry", icon: "activity", group: "MISSION" },
  { label: "Intelligence", path: "/intelligence", icon: "spark", group: "ANALYSIS" },
  { label: "Recovery", path: "/recovery", icon: "shield", group: "ANALYSIS" },
  { label: "Scenarios", path: "/scenarios", icon: "flask", group: "ANALYSIS" },
  { label: "Incidents", path: "/incidents", icon: "history", group: "RECORDS" },
  { label: "Evaluation", path: "/evaluation", icon: "chart", group: "RECORDS" },
];

const routeTitles: Record<string, { title: string; subtitle: string }> = {
  "/dashboard": { title: "Mission overview", subtitle: "SPACECRAFT HEALTH MANAGEMENT" },
  "/spacecraft": { title: "Spacecraft", subtitle: "VEHICLE CONFIGURATION" },
  "/telemetry": { title: "Telemetry", subtitle: "LIVE DATA EXPLORER" },
  "/intelligence": { title: "Intelligence", subtitle: "MODEL OUTPUT & DIAGNOSIS" },
  "/recovery": { title: "Recovery", subtitle: "SIMULATION-ONLY FDIR" },
  "/scenarios": { title: "Scenarios", subtitle: "FAULT INJECTION LABORATORY" },
  "/incidents": { title: "Incidents", subtitle: "EVENT HISTORY" },
  "/evaluation": { title: "Evaluation", subtitle: "MODEL PERFORMANCE" },
};

function useApiStatus() {
  const [status, setStatus] = useState<"checking" | "connected" | "offline">("checking");

  useEffect(() => {
    let active = true;
    const check = () => {
      getHealth()
        .then(() => active && setStatus("connected"))
        .catch(() => active && setStatus("offline"));
    };
    check();
    const interval = window.setInterval(check, 30_000);
    window.addEventListener("astra-x-credentials-updated", check);
    return () => {
      active = false;
      window.clearInterval(interval);
      window.removeEventListener("astra-x-credentials-updated", check);
    };
  }, []);

  return status;
}

function MissionClock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const interval = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(interval);
  }, []);

  return (
    <span className="font-mono text-[11px] tabular-nums text-slate-300">
      {now.toISOString().slice(11, 19)} <span className="text-muted">UTC</span>
    </span>
  );
}

export default function App() {
  return (
    <MissionProvider>
      <MissionShell />
    </MissionProvider>
  );
}

function MissionShell() {
  const { pathname } = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);
  const apiStatus = useApiStatus();
  const { spacecraft, selectedSpacecraftId, setSelectedSpacecraftId, currentRun, socketStatus, error, dismissError } = useMission();
  const route = routeTitles[pathname] ?? routeTitles["/dashboard"];

  useEffect(() => setMobileOpen(false), [pathname]);

  return (
    <div className="min-h-screen bg-midnight text-slate-100">
      <aside className="sidebar fixed inset-y-0 left-0 z-30 hidden w-[252px] flex-col border-r border-line lg:flex">
        <Brand />
        <Navigation />
        <div className="mt-auto border-t border-line p-4">
          <div className="rounded-xl border border-line bg-[#0a1725] p-3.5">
            <div className="mb-2 flex items-center justify-between">
              <span className="eyebrow">ENVIRONMENT</span>
              <span className="status-dot status-dot-cyan" />
            </div>
            <p className="text-sm font-medium">Simulation lab</p>
            <p className="mt-1 text-[11px] leading-5 text-muted">Virtual systems only · no flight link</p>
          </div>
          <div className="mt-4 flex items-center gap-2 px-1 text-[10px] text-slate-500">
            <span className="h-1.5 w-1.5 rounded-full bg-slate-600" />
            ASTRA-X <span className="text-slate-700">/</span> RESEARCH BUILD
          </div>
        </div>
      </aside>

      {mobileOpen && (
        <button
          className="fixed inset-0 z-30 bg-black/60 lg:hidden"
          aria-label="Close navigation"
          onClick={() => setMobileOpen(false)}
        />
      )}
      <aside className={`sidebar fixed inset-y-0 left-0 z-40 flex w-[260px] flex-col border-r border-line transition-transform lg:hidden ${mobileOpen ? "translate-x-0" : "-translate-x-full"}`}>
        <Brand onClose={() => setMobileOpen(false)} />
        <Navigation />
        <div className="mt-auto border-t border-line p-4 text-xs leading-5 text-muted">
          Virtual systems only · no live spacecraft connection.
        </div>
      </aside>

      <div className="min-h-screen lg:ml-[252px]">
        <header className="topbar sticky top-0 z-20 border-b border-line">
          <div className="flex h-[58px] items-center justify-between gap-4 px-4 sm:px-7">
            <div className="flex min-w-0 items-center gap-3">
              <button
                className="icon-button lg:hidden"
                aria-label="Open navigation"
                onClick={() => setMobileOpen(true)}
              >
                <Icon name="menu" size={18} />
              </button>
              <div className="min-w-0">
                <p className="eyebrow hidden sm:block">{route.subtitle}</p>
                <h1 className="truncate text-[15px] font-semibold tracking-wide sm:mt-0.5">{route.title}</h1>
              </div>
            </div>
            <div className="flex shrink-0 items-center gap-3 sm:gap-5">
              <label className="hidden items-center gap-2 md:flex">
                <span className="eyebrow">VEHICLE</span>
                <select
                  aria-label="Select spacecraft"
                  className="max-w-[155px] rounded-md border border-line bg-[#091522] px-2 py-1 text-[10px] text-slate-300"
                  value={selectedSpacecraftId}
                  onChange={(event) => setSelectedSpacecraftId(event.target.value)}
                >
                  {spacecraft.length === 0 && <option value="">No spacecraft</option>}
                  {spacecraft.map((vehicle) => <option key={vehicle.id} value={vehicle.id}>{vehicle.name}</option>)}
                </select>
              </label>
              <div className="hidden items-center gap-2 sm:flex">
                <span className={`status-dot ${apiStatus === "connected" ? "status-dot-green" : apiStatus === "offline" ? "status-dot-red" : "status-dot-muted"}`} />
                <span className="text-[10px] font-medium tracking-wider text-slate-400">
                  {apiStatus === "connected" ? "API CONNECTED" : apiStatus === "offline" ? "API OFFLINE" : "CONNECTING"}
                </span>
              </div>
              <ApiAccessSettings />
              <div className="h-5 w-px bg-line" />
              <MissionClock />
              <div className="hidden h-5 w-px bg-line md:block" />
              {currentRun ? (
                <StatusBadge
                  tone={currentRun.status === "RUNNING" ? "success" : currentRun.status === "FAILED" ? "danger" : "info"}
                  className="hidden md:inline-flex"
                >
                  {currentRun.status} · {socketStatus.toUpperCase()}
                </StatusBadge>
              ) : <StatusBadge tone="neutral" className="hidden md:inline-flex">NO ACTIVE RUN</StatusBadge>}
            </div>
          </div>
          <div className="flex h-8 items-center justify-between border-t border-line/70 bg-[#0a1623] px-4 sm:px-7">
            <p className="truncate font-mono text-[9px] tracking-[0.12em] text-slate-500">
              ASTRA-X <span className="px-1 text-slate-700">/</span> VIRTUAL MISSION ENVIRONMENT
            </p>
            <p className="font-mono text-[9px] tracking-wider text-cyan-300/70">
              {apiStatus === "connected" ? "GROUND SEGMENT READY" : "GROUND SEGMENT DEGRADED"}
            </p>
          </div>
        </header>

        <main className="mx-auto max-w-[1500px] px-4 py-6 sm:px-7 sm:py-8">
          {error && (
            <div role="alert" className="mb-4 flex items-start justify-between gap-4 rounded-lg border border-rose-400/20 bg-rose-400/[0.05] px-4 py-3 text-xs text-rose-100/90">
              <span>{error}</span>
              <button type="button" className="text-[10px] uppercase tracking-wider text-rose-200/70" onClick={dismissError}>Dismiss</button>
            </div>
          )}
          <Suspense fallback={<div className="readiness-state" role="status">Loading mission view…</div>}>
            <Routes>
              <Route path="/" element={<Navigate to="/dashboard" replace />} />
              <Route path="/dashboard" element={<DashboardPage />} />
              <Route path="/spacecraft" element={<SpacecraftPage />} />
              <Route path="/telemetry" element={<TelemetryPage />} />
              <Route path="/intelligence" element={<IntelligencePage />} />
              <Route path="/recovery" element={<RecoveryPage />} />
              <Route path="/scenarios" element={<ScenariosPage />} />
              <Route path="/incidents" element={<IncidentsPage />} />
              <Route path="/evaluation" element={<EvaluationPage />} />
              <Route path="*" element={<Navigate to="/dashboard" replace />} />
            </Routes>
          </Suspense>
        </main>
      </div>
    </div>
  );
}

function Brand({ onClose }: { onClose?: () => void }) {
  return (
    <div className="flex h-[82px] items-center justify-between border-b border-line px-5">
      <div className="flex items-center gap-3">
        <div className="brand-mark">A</div>
        <div>
          <p className="text-[14px] font-semibold tracking-[0.2em]">ASTRA-X</p>
          <p className="mt-0.5 text-[9px] font-medium tracking-[0.19em] text-muted">MISSION CONTROL</p>
        </div>
      </div>
      {onClose && (
        <button className="icon-button" aria-label="Close navigation" onClick={onClose}>
          <Icon name="close" size={17} />
        </button>
      )}
    </div>
  );
}

function Navigation() {
  const groups = [...new Set(navigation.map((item) => item.group))];
  return (
    <nav className="flex-1 overflow-y-auto px-3 py-5" aria-label="Main navigation">
      {groups.map((group) => (
        <div key={group} className="mb-6">
          <p className="mb-2 px-3 text-[9px] font-semibold tracking-[0.18em] text-slate-600">{group}</p>
          <div className="space-y-0.5">
            {navigation.filter((item) => item.group === group).map(({ label, path, icon }) => (
              <NavLink key={path} to={path} className={({ isActive }) => `nav-link ${isActive ? "nav-link-active" : ""}`}>
                <Icon name={icon} size={16} />
                <span>{label}</span>
                {path === "/incidents" && <span className="ml-auto font-mono text-[9px] text-slate-600">—</span>}
              </NavLink>
            ))}
          </div>
        </div>
      ))}
    </nav>
  );
}

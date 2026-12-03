import type { ReactNode } from "react";
import { Icon } from "../../components/Icon";

export function ReadinessState({
  icon,
  title,
  children,
}: {
  icon: ReactNode;
  title: string;
  children: ReactNode;
}) {
  return (
    <div className="readiness-state">
      <div className="readiness-icon">{icon}</div>
      <div>
        <p className="text-sm font-medium text-slate-200">{title}</p>
        <div className="mt-1 text-xs leading-5 text-muted">{children}</div>
      </div>
    </div>
  );
}

export function SourceNote({ children = "This view contains no live spacecraft data." }: { children?: ReactNode }) {
  return (
    <div className="source-note">
      <Icon name="info" size={14} />
      <span>{children}</span>
    </div>
  );
}

export function MetricStub({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div className="metric-stub">
      <p className="eyebrow">{label}</p>
      <p className="mt-3 font-mono text-2xl text-slate-300">{value}</p>
      <p className="mt-1 text-[10px] text-muted">{note}</p>
    </div>
  );
}

import type { PropsWithChildren } from "react";

type BadgeTone = "success" | "warning" | "danger" | "info" | "neutral";

const toneClasses: Record<BadgeTone, string> = {
  success: "badge-success",
  warning: "badge-warning",
  danger: "badge-danger",
  info: "badge-info",
  neutral: "badge-neutral",
};

export function StatusBadge({
  tone = "neutral",
  children,
  className = "",
}: PropsWithChildren<{ tone?: BadgeTone; className?: string }>) {
  return (
    <span className={`status-badge ${toneClasses[tone]} ${className}`}>
      <span className="badge-indicator" />
      {children}
    </span>
  );
}

import type { PropsWithChildren, ReactNode } from "react";

interface PanelProps extends PropsWithChildren {
  title: string;
  description?: string;
  action?: ReactNode;
  className?: string;
  contentClassName?: string;
}

export function Panel({
  title,
  description,
  action,
  className = "",
  contentClassName = "",
  children,
}: PanelProps) {
  return (
    <section className={`panel ${className}`}>
      <div className="panel-heading">
        <div>
          <h2 className="panel-title">{title}</h2>
          {description && <p className="panel-description">{description}</p>}
        </div>
        {action}
      </div>
      <div className={`p-4 sm:p-5 ${contentClassName}`}>{children}</div>
    </section>
  );
}

import type { ReactNode } from "react";

export function SectionHeading({
  kicker,
  title,
  description,
  action,
}: {
  kicker?: string;
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
      <div>
        {kicker && <p className="eyebrow mb-2">{kicker}</p>}
        <h2 className="text-xl font-semibold tracking-tight text-slate-100 sm:text-[22px]">{title}</h2>
        {description && <p className="mt-1.5 max-w-2xl text-xs leading-5 text-muted">{description}</p>}
      </div>
      {action}
    </div>
  );
}

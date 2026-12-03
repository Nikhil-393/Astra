import type { TelemetryPoint } from "../types/mission";

interface LineChartProps {
  series: { name: string; color: string; points: number[] }[];
  labels?: string[];
  height?: number;
  showLegend?: boolean;
}

export function LineChart({ series, labels = [], height = 190, showLegend = true }: LineChartProps) {
  const width = 720;
  const padding = { top: 12, right: 12, bottom: 24, left: 12 };
  const chartWidth = width - padding.left - padding.right;
  const chartHeight = height - padding.top - padding.bottom;
  const values = series.flatMap((item) => item.points);
  const min = Math.min(...values, 0);
  const max = Math.max(...values, 1);
  const range = max - min || 1;
  const pointFor = (value: number, index: number, count: number) => ({
    x: padding.left + (count <= 1 ? chartWidth / 2 : (index / (count - 1)) * chartWidth),
    y: padding.top + chartHeight - ((value - min) / range) * chartHeight,
  });

  return (
    <div>
      <div className="w-full overflow-hidden">
        <svg viewBox={`0 0 ${width} ${height}`} className="h-auto w-full" role="img" aria-label="Synthetic telemetry trend chart">
          {[0, 1, 2, 3].map((line) => {
            const y = padding.top + (chartHeight / 3) * line;
            return <line key={line} x1={padding.left} x2={width - padding.right} y1={y} y2={y} className="chart-grid" />;
          })}
          {series.map((item) => {
            const points = item.points.map((value, index) => pointFor(value, index, item.points.length));
            const line = points.map((point) => `${point.x},${point.y}`).join(" ");
            const area = `${points[0]?.x},${padding.top + chartHeight} ${line} ${points[points.length - 1]?.x},${padding.top + chartHeight}`;
            return (
              <g key={item.name}>
                <polygon points={area} fill={item.color} opacity="0.055" />
                <polyline points={line} fill="none" stroke={item.color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
                {points.filter((_, index) => index === points.length - 1).map((point) => (
                  <circle key={point.x} cx={point.x} cy={point.y} r="3.2" fill={item.color} stroke="#0d1926" strokeWidth="2" vectorEffect="non-scaling-stroke" />
                ))}
              </g>
            );
          })}
          {(labels.length ? labels : ["−60m", "−45m", "−30m", "−15m", "NOW"]).map((label, index, all) => (
            <text
              key={`${label}-${index}`}
              x={padding.left + (index / Math.max(1, all.length - 1)) * chartWidth}
              y={height - 4}
              textAnchor={index === 0 ? "start" : index === all.length - 1 ? "end" : "middle"}
              className="chart-label"
            >
              {label}
            </text>
          ))}
        </svg>
      </div>
      {showLegend && (
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-2">
          {series.map((item) => (
            <span className="inline-flex items-center gap-2 text-[10px] text-muted" key={item.name}>
              <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: item.color }} />
              {item.name}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export function Sparkline({ points, color = "#62c7d7" }: { points: number[]; color?: string }) {
  const width = 92;
  const height = 28;
  const min = Math.min(...points);
  const range = Math.max(...points) - min || 1;
  const coordinates = points.map((value, index) => {
    const x = (index / Math.max(1, points.length - 1)) * width;
    const y = height - 3 - ((value - min) / range) * (height - 6);
    return `${x},${y}`;
  }).join(" ");

  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="h-7 w-[92px]" aria-hidden="true">
      <polyline points={coordinates} fill="none" stroke={color} strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

export function EmptyChart({ label, hint }: { label: string; hint?: string }) {
  return (
    <div className="empty-chart">
      <div className="empty-chart-grid" />
      <div className="relative text-center">
        <p className="text-xs font-medium text-slate-300">{label}</p>
        {hint && <p className="mt-1 text-[10px] text-muted">{hint}</p>}
      </div>
    </div>
  );
}

export function miniSeries(points: TelemetryPoint[]): number[] {
  return points.map((point) => point.value);
}

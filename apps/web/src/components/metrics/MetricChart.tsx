"use client";

type Point = { t: string; value: number | null };

export function MetricChart({
  points,
  kind,
  breakdown,
}: {
  points: Point[];
  kind: "line" | "bar" | "duration" | "breakdown";
  breakdown?: Array<{ key: string; value: number }>;
}) {
  if (kind === "breakdown") {
    const rows = breakdown ?? [];
    if (rows.length === 0) return <p className="text-[12px] text-ink-faint">אין פילוח בחלון הזה.</p>;
    const max = Math.max(...rows.map((row) => row.value), 1);
    return (
      <ul className="space-y-2" data-testid="metric-breakdown">
        {rows.map((row) => (
          <li key={row.key} className="text-[12px] text-ink">
            <div className="flex justify-between gap-2">
              <span>{row.key}</span>
              <span className="tabular-nums">{row.value}</span>
            </div>
            <div className="mt-1 h-1.5 rounded bg-[#1C2021]">
              <div className="h-1.5 rounded bg-[#58C5A6]" style={{ width: `${(row.value / max) * 100}%` }} />
            </div>
          </li>
        ))}
      </ul>
    );
  }

  if (points.length === 0) {
    return <p className="text-[12px] text-ink-faint" data-testid="metric-chart-empty">אין נקודות היסטוריות בחלון. פערים לא ממולאים באפס.</p>;
  }

  const width = 320;
  const height = 120;
  const values = points.map((point) => point.value).filter((value): value is number => value != null);
  const max = Math.max(...values, 1);
  const step = points.length > 1 ? width / (points.length - 1) : width;

  if (kind === "bar" || kind === "duration") {
    const barW = Math.max(4, width / Math.max(points.length, 1) - 3);
    return (
      <svg viewBox={`0 0 ${width} ${height}`} className="h-[120px] w-full" data-testid="metric-chart" role="img">
        {points.map((point, index) => {
          if (point.value == null) return null;
          const h = (point.value / max) * (height - 8);
          const x = index * (width / points.length);
          return <rect key={`${point.t}-${index}`} x={x} y={height - h} width={barW} height={h} fill="#58C5A6" />;
        })}
      </svg>
    );
  }

  const segments: string[] = [];
  let current = "";
  points.forEach((point, index) => {
    if (point.value == null) {
      if (current) segments.push(current);
      current = "";
      return;
    }
    const x = index * step;
    const y = height - (point.value / max) * (height - 8) - 4;
    current += current ? ` L${x.toFixed(1)},${y.toFixed(1)}` : `M${x.toFixed(1)},${y.toFixed(1)}`;
  });
  if (current) segments.push(current);

  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="h-[120px] w-full" data-testid="metric-chart" role="img">
      {segments.map((d) => (
        <path key={d} d={d} fill="none" stroke="#58C5A6" strokeWidth="2" />
      ))}
    </svg>
  );
}

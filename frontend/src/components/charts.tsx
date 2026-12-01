import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

// Categorical slots 1-2 of the validated reference palette (fixed order, never cycled).
const SERIES = ["#2a78d6", "#eb6834"];

export interface SeriesDef {
  key: string;
  label: string;
}

function shortDate(d: string) {
  const date = new Date(`${d}T00:00:00`);
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

/** Daily bar chart with hover tooltip, legend for >= 2 series and an accessible table fallback. */
export function DailyBarChart({
  data,
  series,
  title,
  height = 220,
}: {
  data: Record<string, number | string>[];
  series: SeriesDef[];
  title: string;
  height?: number;
}) {
  const total = data.reduce((sum, row) => sum + series.reduce((s, def) => s + Number(row[def.key] ?? 0), 0), 0);
  return (
    <figure aria-label={title}>
      {total === 0 ? (
        <div className="flex items-center justify-center rounded-lg border border-dashed text-sm text-muted-foreground" style={{ height }}>
          No activity in this period yet.
        </div>
      ) : (
        <div style={{ height }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} margin={{ top: 8, right: 8, left: -16, bottom: 0 }} barGap={2}>
              <CartesianGrid vertical={false} stroke="var(--border)" />
              <XAxis dataKey="date" tickFormatter={shortDate} tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} tickLine={false} axisLine={false} minTickGap={24} />
              <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} tickLine={false} axisLine={false} width={40} />
              <Tooltip
                cursor={{ fill: "var(--muted)" }}
                labelFormatter={(d) => shortDate(String(d))}
                contentStyle={{ borderRadius: 8, border: "1px solid var(--border)", fontSize: 12, color: "var(--foreground)" }}
              />
              {series.length > 1 && <Legend iconType="square" wrapperStyle={{ fontSize: 12, color: "var(--muted-foreground)" }} />}
              {series.map((s, i) => (
                <Bar key={s.key} dataKey={s.key} name={s.label} fill={SERIES[i % SERIES.length]} radius={[4, 4, 0, 0]} maxBarSize={18} />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
      <details className="mt-2 text-xs text-muted-foreground">
        <summary className="cursor-pointer">View as table</summary>
        <div className="mt-2 max-h-48 overflow-auto">
          <table className="w-full text-left">
            <thead>
              <tr>
                <th className="py-1 pr-2 font-medium">Date</th>
                {series.map((s) => (
                  <th key={s.key} className="py-1 pr-2 font-medium">{s.label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.filter((row) => series.some((s) => Number(row[s.key]) > 0)).map((row) => (
                <tr key={String(row.date)} className="border-t">
                  <td className="py-1 pr-2">{String(row.date)}</td>
                  {series.map((s) => (
                    <td key={s.key} className="py-1 pr-2 tabular-nums">{Number(row[s.key] ?? 0).toLocaleString()}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}

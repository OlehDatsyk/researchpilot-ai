import { useQuery } from "@tanstack/react-query";
import { Info } from "lucide-react";
import { useState } from "react";
import { DailyBarChart } from "@/components/charts";
import { ErrorState, LoadingState, PageHeader, StatCard } from "@/components/common";
import { Alert, AlertDescription, Card, CardContent, CardDescription, CardHeader, CardTitle, Select } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useWorkspace, useWsPath } from "@/lib/auth";
import type { Usage as UsageData } from "@/lib/types";

const LIMIT_LABELS: Record<string, string> = {
  runs_per_month: "Research runs per month",
  concurrent_runs: "Concurrent runs",
  search_requests_per_run: "Search requests per run",
  ai_requests_per_run: "AI requests per run",
  tokens_per_run: "AI tokens per run",
  run_time_seconds: "Run time limit (seconds)",
  chat_messages_per_user_per_day: "Chat messages per user per day",
};

export default function Usage() {
  const ws = useWsPath();
  const { current } = useWorkspace();
  const [days, setDays] = useState(30);
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["usage", current?.id, days],
    queryFn: () => api<UsageData>(ws(`/usage?days=${days}`)),
  });
  const t = data?.totals;
  return (
    <>
      <PageHeader
        title="Usage analytics"
        description="Requests made to external providers by this workspace."
        actions={
          <Select aria-label="Time range" value={String(days)} onChange={(e) => setDays(Number(e.target.value))} className="w-40">
            <option value="7">Last 7 days</option>
            <option value="30">Last 30 days</option>
            <option value="90">Last 90 days</option>
          </Select>
        }
      />
      {isLoading ? (
        <LoadingState rows={4} />
      ) : error ? (
        <ErrorState error={error} onRetry={() => refetch()} />
      ) : data && t ? (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <StatCard label="Research runs" value={t.research_runs} />
            <StatCard label="Search requests" value={t.search_requests} />
            <StatCard label="AI requests" value={t.ai_requests} hint={`${data.failed_requests} failed requests overall`} />
            <StatCard label="Tokens (in / out)" value={`${(t.input_tokens / 1000).toFixed(1)}k / ${(t.output_tokens / 1000).toFixed(1)}k`} hint="As reported by the provider" />
            <StatCard
              label="Estimated AI cost"
              value={t.estimated_cost_usd === null ? "—" : `$${t.estimated_cost_usd.toFixed(4)}`}
              hint={data.pricing_configured ? (t.ai_requests_without_pricing ? `${t.ai_requests_without_pricing} requests without pricing` : "Estimate") : "No pricing configured"}
            />
          </div>
          <Alert variant="info">
            <Info />
            <AlertDescription>{data.cost_notice}</AlertDescription>
          </Alert>
          <Card>
            <CardHeader>
              <CardTitle>Provider requests per day</CardTitle>
            </CardHeader>
            <CardContent>
              <DailyBarChart title="Provider requests per day" data={data.daily} series={[{ key: "search_requests", label: "Search requests" }, { key: "ai_requests", label: "AI requests" }]} />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>AI tokens per day</CardTitle>
              <CardDescription>Input plus output tokens reported by the AI provider</CardDescription>
            </CardHeader>
            <CardContent>
              <DailyBarChart title="AI tokens per day" data={data.daily} series={[{ key: "tokens", label: "Tokens" }]} height={180} />
            </CardContent>
          </Card>
          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader><CardTitle>By provider and model</CardTitle></CardHeader>
              <CardContent className="overflow-x-auto">
                {data.by_provider.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No provider requests in this period.</p>
                ) : (
                  <table className="w-full text-sm">
                    <thead className="text-left text-xs text-muted-foreground">
                      <tr><th className="py-2 pr-3 font-medium">Provider</th><th className="py-2 pr-3 font-medium">Requests</th><th className="py-2 pr-3 font-medium">Failed</th><th className="py-2 pr-3 font-medium">Tokens</th><th className="py-2 font-medium">Est. cost</th></tr>
                    </thead>
                    <tbody>
                      {data.by_provider.map((row) => (
                        <tr key={`${row.kind}-${row.provider}-${row.model}`} className="border-t">
                          <td className="py-2 pr-3">
                            <div className="font-medium">{row.provider}</div>
                            <div className="text-xs text-muted-foreground">{row.kind === "ai_request" ? row.model : "search"}</div>
                          </td>
                          <td className="py-2 pr-3 tabular-nums">{row.requests}</td>
                          <td className="py-2 pr-3 tabular-nums">{row.failed}</td>
                          <td className="py-2 pr-3 tabular-nums">{row.kind === "ai_request" ? (row.input_tokens + row.output_tokens).toLocaleString() : "—"}</td>
                          <td className="py-2 tabular-nums">{row.estimated_cost_usd === null ? "—" : `$${row.estimated_cost_usd.toFixed(4)}`}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Usage limits</CardTitle>
                <CardDescription>Configured by the server administrator to prevent runaway research.</CardDescription>
              </CardHeader>
              <CardContent>
                <dl className="divide-y text-sm">
                  <div className="flex justify-between py-2">
                    <dt className="text-muted-foreground">Runs used this month</dt>
                    <dd className="font-medium tabular-nums">{data.limits.runs_used_this_month} / {data.limits.runs_per_month}</dd>
                  </div>
                  {Object.entries(LIMIT_LABELS).filter(([k]) => k !== "runs_per_month").map(([k, label]) => (
                    <div key={k} className="flex justify-between py-2">
                      <dt className="text-muted-foreground">{label}</dt>
                      <dd className="font-medium tabular-nums">{data.limits[k]?.toLocaleString()}</dd>
                    </div>
                  ))}
                </dl>
              </CardContent>
            </Card>
          </div>
        </div>
      ) : null}
    </>
  );
}

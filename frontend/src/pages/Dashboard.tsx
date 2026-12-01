import { useQuery } from "@tanstack/react-query";
import { Activity, Bookmark, CheckCircle2, FileText, FolderSearch, Plus, Search } from "lucide-react";
import { Link } from "react-router-dom";
import { DailyBarChart } from "@/components/charts";
import { EmptyState, ErrorState, LoadingState, PageHeader, ProviderNotice, StatCard, StatusBadge } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useWorkspace, useWsPath } from "@/lib/auth";
import type { Dashboard as DashboardData } from "@/lib/types";
import { DEPTH_LABEL, relativeTime } from "@/lib/utils";

export default function Dashboard() {
  const ws = useWsPath();
  const { current, canEdit } = useWorkspace();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["dashboard", current?.id],
    queryFn: () => api<DashboardData>(ws("/dashboard")),
    refetchInterval: (q) => ((q.state.data?.research_in_progress ?? 0) > 0 ? 5000 : false),
  });

  return (
    <>
      <PageHeader
        title="Dashboard"
        description={current ? `Overview of ${current.name}` : undefined}
        actions={
          canEdit && (
            <Button asChild>
              <Link to="/app/projects/new">
                <Plus /> Start new research
              </Link>
            </Button>
          )
        }
      />
      <div className="mb-6">
        <ProviderNotice compact />
      </div>
      {isLoading ? (
        <LoadingState rows={4} />
      ) : error ? (
        <ErrorState error={error} onRetry={() => refetch()} />
      ) : data ? (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <StatCard label="Research projects" value={data.total_projects} icon={<FolderSearch className="size-4" />} />
            <StatCard label="Completed reports" value={data.completed_reports} icon={<CheckCircle2 className="size-4" />} />
            <StatCard label="In progress" value={data.research_in_progress} icon={<Activity className="size-4" />} hint="Queued, running or paused" />
            <StatCard label="Saved sources" value={data.saved_sources} icon={<Bookmark className="size-4" />} hint={`${data.total_sources} sources collected`} />
            <StatCard
              label="Searches this month"
              value={data.usage_this_month.search_requests}
              icon={<Search className="size-4" />}
              hint={`${data.usage_this_month.ai_requests} AI requests`}
            />
          </div>

          <div className="grid gap-6 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader>
                <CardTitle>Research activity</CardTitle>
                <CardDescription>Search requests and new sources per day, last 30 days</CardDescription>
              </CardHeader>
              <CardContent>
                <DailyBarChart
                  title="Research activity per day"
                  data={data.activity}
                  series={[
                    { key: "searches", label: "Search requests" },
                    { key: "sources", label: "New sources" },
                  ]}
                />
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Recent searches</CardTitle>
                <CardDescription>Queries sent to the search provider</CardDescription>
              </CardHeader>
              <CardContent>
                {data.recent_searches.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No searches yet.</p>
                ) : (
                  <ul className="space-y-3">
                    {data.recent_searches.map((s) => (
                      <li key={s.id} className="text-sm">
                        <Link to={`/app/projects/${s.project_id}?tab=progress`} className="line-clamp-2 font-medium hover:text-primary">
                          {s.query}
                        </Link>
                        <div className="mt-0.5 flex items-center gap-2 text-xs text-muted-foreground">
                          <span className={s.status === "ok" ? "" : "text-red-700"}>
                            {s.status === "ok" ? `${s.result_count} results` : "failed"}
                          </span>
                          <span>· {s.provider}</span>
                          <span>· {relativeTime(s.created_at)}</span>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader className="flex-row items-center justify-between">
              <div>
                <CardTitle>Recent projects</CardTitle>
              </div>
              <Button asChild variant="ghost" size="sm">
                <Link to="/app/projects">View all</Link>
              </Button>
            </CardHeader>
            <CardContent>
              {data.recent_projects.length === 0 ? (
                <EmptyState
                  icon={<FileText className="size-5" />}
                  title="No research projects yet"
                  description="Create a project with a research question to collect sources and generate a cited report."
                  action={canEdit && <Button asChild><Link to="/app/projects/new"><Plus /> New research</Link></Button>}
                />
              ) : (
                <ul className="divide-y">
                  {data.recent_projects.map((p) => (
                    <li key={p.id} className="flex flex-col gap-1 py-3 sm:flex-row sm:items-center sm:justify-between">
                      <Link to={`/app/projects/${p.id}`} className="font-medium hover:text-primary">{p.title}</Link>
                      <div className="flex items-center gap-3 text-xs text-muted-foreground">
                        <span>{DEPTH_LABEL[p.depth]}</span>
                        <span>{relativeTime(p.updated_at)}</span>
                        <StatusBadge status={p.status} />
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>
      ) : null}
    </>
  );
}

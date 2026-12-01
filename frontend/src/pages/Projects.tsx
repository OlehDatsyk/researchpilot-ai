import { useQuery } from "@tanstack/react-query";
import { FolderSearch, Plus, Search } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { EmptyState, ErrorState, LoadingState, PageHeader, StatusBadge } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Badge, Input, Progress, Select } from "@/components/ui/primitives";
import { api, qs } from "@/lib/api";
import { useWorkspace, useWsPath } from "@/lib/auth";
import type { Project } from "@/lib/types";
import { DEPTH_LABEL, relativeTime } from "@/lib/utils";

const STATUSES = ["", "draft", "queued", "running", "paused", "completed", "failed", "cancelled"];

export default function Projects() {
  const ws = useWsPath();
  const { current, canEdit } = useWorkspace();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["projects", current?.id, q, status],
    queryFn: () => api<Project[]>(ws(`/projects${qs({ q, status })}`)),
    refetchInterval: (query) =>
      query.state.data?.some((p) => ["queued", "running"].includes(p.status)) ? 4000 : false,
  });

  return (
    <>
      <PageHeader
        title="Research projects"
        description="Each project holds a research question, its runs, sources, report and follow-up chat."
        actions={
          canEdit && (
            <Button asChild>
              <Link to="/app/projects/new"><Plus /> New research</Link>
            </Button>
          )
        }
      />
      <div className="mb-4 flex flex-col gap-2 sm:flex-row">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted-foreground" aria-hidden />
          <Input aria-label="Search projects" placeholder="Search titles and questions" className="pl-8" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <Select aria-label="Filter by status" className="sm:w-44" value={status} onChange={(e) => setStatus(e.target.value)}>
          {STATUSES.map((s) => (
            <option key={s} value={s}>{s ? s[0].toUpperCase() + s.slice(1) : "All statuses"}</option>
          ))}
        </Select>
      </div>
      {isLoading ? (
        <LoadingState />
      ) : error ? (
        <ErrorState error={error} onRetry={() => refetch()} />
      ) : !data?.length ? (
        <EmptyState
          icon={<FolderSearch className="size-5" />}
          title={q || status ? "No projects match these filters" : "No research projects yet"}
          description={q || status ? "Try a different search or status." : "Start by describing a question you want investigated."}
          action={canEdit && !q && !status && <Button asChild><Link to="/app/projects/new"><Plus /> New research</Link></Button>}
        />
      ) : (
        <ul className="grid gap-3 md:grid-cols-2">
          {data.map((p) => (
            <li key={p.id}>
              <Link to={`/app/projects/${p.id}`} className="block h-full rounded-xl border bg-card p-4 shadow-xs transition-colors hover:border-primary/40">
                <div className="flex items-start justify-between gap-3">
                  <h2 className="font-semibold leading-snug">{p.title}</h2>
                  <StatusBadge status={p.status} />
                </div>
                <p className="mt-1 line-clamp-2 text-sm text-muted-foreground">{p.question}</p>
                {p.latest_run && ["queued", "running"].includes(p.latest_run.status) && (
                  <Progress value={p.latest_run.progress} className="mt-3" label={`${p.title} progress`} />
                )}
                <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                  <Badge variant="secondary">{DEPTH_LABEL[p.depth]}</Badge>
                  <span>{p.source_count} sources</span>
                  {p.report_id && <span>· report ready</span>}
                  <span>· updated {relativeTime(p.updated_at)}</span>
                </div>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

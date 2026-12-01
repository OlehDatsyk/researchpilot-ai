import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Circle,
  CircleSlash,
  FileText,
  Library,
  ListChecks,
  MessagesSquare,
  Pause,
  Pencil,
  Play,
  RotateCcw,
  Square,
  Trash2,
  XCircle,
} from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ChatPanel } from "@/components/ChatPanel";
import { EmptyState, ErrorState, LoadingState, ProviderNotice, Spinner, StatusBadge, useSystemStatus } from "@/components/common";
import { ReportView } from "@/components/ReportView";
import { SourceCard } from "@/components/SourceCard";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/overlays";
import { Alert, AlertDescription, AlertTitle, Badge, Card, CardContent, CardHeader, CardTitle, Input, Label, Progress, Select, Textarea } from "@/components/ui/primitives";
import { api, download } from "@/lib/api";
import { useWorkspace, useWsPath } from "@/lib/auth";
import type { Depth, Project, Report, Run, SourcePage, Task } from "@/lib/types";
import { DEPTH_LABEL, formatDate, relativeTime } from "@/lib/utils";

const TASK_ICON: Record<Task["status"], React.ReactNode> = {
  completed: <CheckCircle2 className="size-4 text-emerald-600" aria-hidden />,
  running: <Spinner className="text-primary" />,
  pending: <Circle className="size-4 text-muted-foreground" aria-hidden />,
  failed: <XCircle className="size-4 text-red-600" aria-hidden />,
  skipped: <CircleSlash className="size-4 text-muted-foreground" aria-hidden />,
};

function RunProgress({ run }: { run: Run }) {
  const active = ["queued", "running"].includes(run.status);
  return (
    <div className="space-y-5">
      <Card>
        <CardContent className="space-y-3 pt-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <StatusBadge status={run.status} />
              <span className="text-sm text-muted-foreground">
                {run.status === "queued" ? "Waiting for a worker…" : `Started ${relativeTime(run.started_at ?? run.created_at)}`}
                {run.finished_at && ` · finished ${formatDate(run.finished_at, true)}`}
              </span>
            </div>
            <span className="text-sm font-medium tabular-nums">{run.progress}%</span>
          </div>
          <Progress value={run.progress} label="Research run progress" />
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
            <span>Search: {run.search_provider ?? "—"}</span>
            <span>AI: {run.ai_provider ? `${run.ai_provider} · ${run.ai_model}` : "none"}</span>
            <span>Search requests: {run.stats.search_requests ?? 0}</span>
            <span>AI requests: {run.stats.ai_requests ?? 0}</span>
            {run.stats.ai_tokens ? <span>Tokens: {run.stats.ai_tokens.toLocaleString()}</span> : null}
          </div>
          {(run.cancel_requested || run.pause_requested) && active && (
            <p className="text-sm text-amber-800">{run.cancel_requested ? "Cancelling" : "Pausing"} after the current step…</p>
          )}
        </CardContent>
      </Card>
      {run.error_message && (
        <Alert variant="destructive">
          <AlertTriangle />
          <AlertTitle>The run failed</AlertTitle>
          <AlertDescription>{run.error_message}</AlertDescription>
        </Alert>
      )}
      <Card>
        <CardHeader>
          <CardTitle>Research steps</CardTitle>
        </CardHeader>
        <CardContent>
          <ol className="space-y-3">
            {run.tasks.map((t) => (
              <li key={t.id} className="flex gap-3">
                <div className="mt-0.5">{TASK_ICON[t.status]}</div>
                <div className="min-w-0">
                  <p className="text-sm font-medium">
                    {t.step_order + 1}. {t.title}
                    {t.status === "skipped" && <span className="ml-2 text-xs font-normal text-muted-foreground">skipped</span>}
                  </p>
                  {t.detail && <p className="text-sm text-muted-foreground">{t.detail}</p>}
                  {t.error && t.error !== t.detail && <p className="text-sm text-red-700">{t.error}</p>}
                </div>
              </li>
            ))}
          </ol>
        </CardContent>
      </Card>
      {run.limitations.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Limitations of this run</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
              {run.limitations.map((l, i) => <li key={i}>{l}</li>)}
            </ul>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function EditProjectDialog({ project, open, onOpenChange }: { project: Project; open: boolean; onOpenChange: (v: boolean) => void }) {
  const ws = useWsPath();
  const queryClient = useQueryClient();
  const [form, setForm] = useState({
    title: project.title,
    question: project.question,
    objectives: project.objectives.join("\n"),
    depth: project.depth,
    instructions: project.instructions,
  });
  const save = useMutation({
    mutationFn: () =>
      api<Project>(ws(`/projects/${project.id}`), {
        method: "PATCH",
        body: { ...form, objectives: form.objectives.split("\n").map((o) => o.trim()).filter(Boolean) },
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["project", project.id] });
      onOpenChange(false);
    },
  });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Edit research configuration</DialogTitle>
          <DialogDescription>Changes apply to the next run.</DialogDescription>
        </DialogHeader>
        <form
          className="space-y-3"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="edit-title">Title</Label>
            <Input id="edit-title" maxLength={200} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="edit-question">Question</Label>
            <Textarea id="edit-question" maxLength={2000} value={form.question} onChange={(e) => setForm({ ...form, question: e.target.value })} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="edit-objectives">Objectives (one per line)</Label>
            <Textarea id="edit-objectives" value={form.objectives} onChange={(e) => setForm({ ...form, objectives: e.target.value })} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="edit-depth">Depth</Label>
            <Select id="edit-depth" value={form.depth} onChange={(e) => setForm({ ...form, depth: e.target.value as Depth })}>
              {Object.entries(DEPTH_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="edit-instructions">Instructions</Label>
            <Textarea id="edit-instructions" maxLength={2000} value={form.instructions} onChange={(e) => setForm({ ...form, instructions: e.target.value })} />
          </div>
          {save.error && <p role="alert" className="text-sm text-destructive">{(save.error as Error).message}</p>}
          <DialogFooter>
            <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" disabled={save.isPending}>{save.isPending && <Spinner />} Save changes</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ProjectSources({ projectId, report }: { projectId: string; report?: Report }) {
  const ws = useWsPath();
  const [showDupes, setShowDupes] = useState(false);
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["sources", "project", projectId, showDupes],
    queryFn: () => api<SourcePage>(ws(`/sources?project_id=${projectId}&page_size=100&include_duplicates=${showDupes}`)),
  });
  const refOf = Object.fromEntries((report?.content.bibliography ?? []).map((b) => [b.source_id, b.ref]));
  if (isLoading) return <LoadingState />;
  if (error) return <ErrorState error={error} onRetry={() => refetch()} />;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground">{data?.total ?? 0} sources · sorted by relevance (keyword overlap + provider rank, not quality)</p>
        <div className="flex gap-2">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={showDupes} onChange={(e) => setShowDupes(e.target.checked)} className="size-4 accent-[var(--primary)]" />
            Show duplicates
          </label>
          <Button variant="outline" size="sm" onClick={() => download(ws(`/projects/${projectId}/sources/export.csv`), "sources.csv")}>
            Export CSV
          </Button>
        </div>
      </div>
      {!data?.items.length ? (
        <EmptyState icon={<Library className="size-5" />} title="No sources yet" description="Sources appear here once a research run has searched the web." />
      ) : (
        data.items.map((s) => <SourceCard key={s.id} source={s} refKey={refOf[s.id]} />)
      )}
      {data && data.total > data.items.length && (
        <p className="text-sm text-muted-foreground">
          Showing {data.items.length} of {data.total}. <Link className="text-primary hover:underline" to={`/app/sources?project=${projectId}`}>Open in the source library</Link> for all.
        </p>
      )}
    </div>
  );
}

export default function ProjectWorkspace() {
  const { projectId = "" } = useParams();
  const ws = useWsPath();
  const { canEdit, isAdmin } = useWorkspace();
  const { data: status } = useSystemStatus();
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [editOpen, setEditOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const startError = (location.state as { startError?: string | null } | null)?.startError;

  const project = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => api<Project>(ws(`/projects/${projectId}`)),
    refetchInterval: (q) => (["queued", "running"].includes(q.state.data?.status ?? "") ? 3000 : false),
  });
  const runId = project.data?.latest_run?.id;
  const run = useQuery({
    queryKey: ["run", runId],
    queryFn: () => api<Run>(ws(`/projects/${projectId}/runs/${runId}`)),
    enabled: !!runId,
    refetchInterval: (q) => (["queued", "running"].includes(q.state.data?.status ?? "") ? 2000 : false),
  });
  const reportId = project.data?.report_id;
  const report = useQuery({
    queryKey: ["report", reportId],
    queryFn: () => api<Report>(ws(`/reports/${reportId}`)),
    enabled: !!reportId,
  });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["project", projectId] });
    queryClient.invalidateQueries({ queryKey: ["run"] });
    queryClient.invalidateQueries({ queryKey: ["projects"] });
    queryClient.invalidateQueries({ queryKey: ["dashboard"] });
  };
  const start = useMutation({ mutationFn: () => api<Run>(ws(`/projects/${projectId}/runs`), { method: "POST" }), onSuccess: () => { refresh(); setParams({ tab: "progress" }); } });
  const control = useMutation({ mutationFn: (action: string) => api<Run>(ws(`/projects/${projectId}/runs/${runId}/${action}`), { method: "POST" }), onSuccess: refresh });
  const remove = useMutation({
    mutationFn: () => api(ws(`/projects/${projectId}`), { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      navigate("/app/projects");
    },
  });

  if (project.isLoading) return <LoadingState rows={4} />;
  if (project.error || !project.data) return <ErrorState error={project.error ?? new Error("Project not found")} onRetry={() => project.refetch()} />;
  const p = project.data;
  const r = run.data;
  const runStatus = r?.status ?? p.latest_run?.status;
  const active = runStatus === "queued" || runStatus === "running";
  const tab = params.get("tab") ?? (p.report_id ? "report" : "progress");
  const actionError = (start.error ?? control.error ?? remove.error) as Error | null;
  const searchReady = status?.search.configured ?? true;

  return (
    <>
      <div className="mb-6 space-y-3">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-2xl font-semibold tracking-tight">{p.title}</h1>
              <StatusBadge status={p.status} />
            </div>
            <p className="mt-1 text-muted-foreground">{p.question}</p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              <Badge variant="secondary">{DEPTH_LABEL[p.depth]}</Badge>
              {p.source_categories.map((c) => <Badge key={c} variant="outline" className="capitalize">{c}</Badge>)}
              {p.objectives.map((o) => <Badge key={o} variant="outline">{o}</Badge>)}
            </div>
          </div>
          {canEdit && (
            <div className="flex flex-wrap gap-2">
              {runStatus === "running" && <Button variant="outline" onClick={() => control.mutate("pause")} disabled={control.isPending}><Pause /> Pause</Button>}
              {runStatus === "paused" && <Button onClick={() => control.mutate("resume")} disabled={control.isPending || !searchReady}><Play /> Resume</Button>}
              {(active || runStatus === "paused") && <Button variant="outline" onClick={() => control.mutate("cancel")} disabled={control.isPending}><Square /> Cancel</Button>}
              {(runStatus === "failed" || runStatus === "cancelled") && (
                <Button variant="outline" onClick={() => control.mutate("retry")} disabled={control.isPending || !searchReady}><RotateCcw /> Retry from last step</Button>
              )}
              {!active && runStatus !== "paused" && (
                <Button onClick={() => start.mutate()} disabled={start.isPending || !searchReady}>
                  {start.isPending ? <Spinner /> : <Play />} {p.latest_run ? "Run again" : "Start research"}
                </Button>
              )}
              <Button variant="ghost" size="icon" aria-label="Edit research configuration" onClick={() => setEditOpen(true)} disabled={active}><Pencil /></Button>
              <Button variant="ghost" size="icon" aria-label="Delete project" onClick={() => setDeleteOpen(true)}><Trash2 /></Button>
            </div>
          )}
        </div>
        {(startError || actionError) && (
          <Alert variant="destructive">
            <AlertTriangle />
            <AlertDescription>{actionError?.message ?? startError}</AlertDescription>
          </Alert>
        )}
        {!searchReady && <ProviderNotice />}
      </div>

      <Tabs value={tab} onValueChange={(v) => setParams({ tab: v }, { replace: true })}>
        <TabsList>
          <TabsTrigger value="progress"><ListChecks /> Progress</TabsTrigger>
          <TabsTrigger value="sources"><Library /> Sources ({p.source_count})</TabsTrigger>
          <TabsTrigger value="report"><FileText /> Report</TabsTrigger>
          <TabsTrigger value="chat"><MessagesSquare /> Chat</TabsTrigger>
        </TabsList>
        <TabsContent value="progress">
          {!p.latest_run ? (
            <EmptyState title="Research has not started" description="Start a run to search the web, collect sources and build a report." />
          ) : run.isLoading ? (
            <LoadingState />
          ) : run.error ? (
            <ErrorState error={run.error} onRetry={() => run.refetch()} />
          ) : r ? (
            <RunProgress run={r} />
          ) : null}
        </TabsContent>
        <TabsContent value="sources">
          <ProjectSources projectId={p.id} report={report.data} />
        </TabsContent>
        <TabsContent value="report">
          {!p.report_id ? (
            <EmptyState icon={<FileText className="size-5" />} title="No report yet" description={active ? "The report is generated in the final steps of the run." : "Complete a research run to generate a report."} />
          ) : report.isLoading ? (
            <LoadingState rows={5} />
          ) : report.error ? (
            <ErrorState error={report.error} onRetry={() => report.refetch()} />
          ) : report.data ? (
            <ReportView report={report.data} />
          ) : null}
        </TabsContent>
        <TabsContent value="chat">
          <ChatPanel projectId={p.id} hasSources={p.source_count > 0} />
        </TabsContent>
      </Tabs>

      {editOpen && <EditProjectDialog project={p} open={editOpen} onOpenChange={setEditOpen} />}
      <Dialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete “{p.title}”?</DialogTitle>
            <DialogDescription>
              This permanently deletes the project with all runs, sources, reports and conversations. This cannot be undone.
              {!isAdmin && " Only the project creator or an administrator can do this."}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteOpen(false)}>Keep project</Button>
            <Button variant="destructive" onClick={() => remove.mutate()} disabled={remove.isPending}>
              {remove.isPending && <Spinner />} Delete permanently
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

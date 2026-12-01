import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ExternalLink, Inbox, Info, Loader2, RefreshCw } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Alert, AlertDescription, AlertTitle, Badge, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type { SystemStatus } from "@/lib/types";
import { cn, safeHttpUrl } from "@/lib/utils";

export function PageHeader({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function LoadingState({ label = "Loading…", rows = 3 }: { label?: string; rows?: number }) {
  return (
    <div className="space-y-3" aria-busy="true" aria-live="polite">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton key={i} className="h-16 w-full" />
      ))}
    </div>
  );
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn("size-4 animate-spin", className)} aria-hidden />;
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message = error instanceof Error ? error.message : "Something went wrong.";
  return (
    <Alert variant="destructive">
      <AlertTriangle />
      <AlertTitle>Could not load this data</AlertTitle>
      <AlertDescription>
        <p>{message}</p>
        {onRetry && (
          <Button variant="outline" size="sm" className="mt-2" onClick={onRetry}>
            <RefreshCw /> Try again
          </Button>
        )}
      </AlertDescription>
    </Alert>
  );
}

export function EmptyState({ title, description, action, icon }: { title: string; description?: string; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed bg-card px-6 py-12 text-center">
      <div className="mb-3 rounded-full bg-muted p-3 text-muted-foreground">{icon ?? <Inbox className="size-5" />}</div>
      <h3 className="font-medium">{title}</h3>
      {description && <p className="mt-1 max-w-md text-sm text-muted-foreground">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

const STATUS_VARIANT: Record<string, "success" | "warning" | "destructive" | "info" | "secondary" | "default"> = {
  completed: "success",
  running: "info",
  queued: "info",
  paused: "warning",
  failed: "destructive",
  cancelled: "secondary",
  draft: "secondary",
  pending: "secondary",
  skipped: "secondary",
  ok: "success",
};

export function StatusBadge({ status }: { status: string }) {
  return (
    <Badge variant={STATUS_VARIANT[status] ?? "secondary"} className="capitalize">
      {(status === "running" || status === "queued") && <Spinner className="size-3" />}
      {status}
    </Badge>
  );
}

export function ExternalSourceLink({ url, children, className }: { url: string; children: ReactNode; className?: string }) {
  const safe = safeHttpUrl(url);
  if (!safe) return <span className={className}>{children}</span>;
  return (
    <a href={safe} target="_blank" rel="noopener noreferrer nofollow" className={cn("inline-flex items-center gap-1 text-primary hover:underline", className)}>
      {children}
      <ExternalLink className="size-3 shrink-0" aria-hidden />
      <span className="sr-only">(opens original source in a new tab)</span>
    </a>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useSystemStatus() {
  return useQuery({ queryKey: ["system-status"], queryFn: () => api<SystemStatus>("/api/system/status"), staleTime: 60_000 });
}

export function ProviderNotice({ compact = false }: { compact?: boolean }) {
  const { data } = useSystemStatus();
  if (!data) return null;
  const notices: { title: string; text: string; variant: "warning" | "info" }[] = [];
  if (!data.search.configured && data.search.message)
    notices.push({ title: "Web search is not configured", text: data.search.message, variant: "warning" });
  if (!data.ai.configured && data.ai.message)
    notices.push({ title: "AI provider is not configured", text: data.ai.message, variant: "info" });
  if (!notices.length) return null;
  return (
    <div className="space-y-2">
      {notices.map((n) => (
        <Alert key={n.title} variant={n.variant}>
          <Info />
          <AlertTitle>{n.title}</AlertTitle>
          {!compact && <AlertDescription>{n.text}</AlertDescription>}
        </Alert>
      ))}
    </div>
  );
}

export function StatCard({ label, value, hint, icon }: { label: string; value: ReactNode; hint?: string; icon?: ReactNode }) {
  return (
    <div className="rounded-xl border bg-card p-4 shadow-xs">
      <div className="flex items-center justify-between text-sm text-muted-foreground">
        <span>{label}</span>
        {icon}
      </div>
      <div className="mt-2 text-2xl font-semibold tabular-nums">{value}</div>
      {hint && <div className="mt-1 text-xs text-muted-foreground">{hint}</div>}
    </div>
  );
}

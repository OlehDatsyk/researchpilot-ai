import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bookmark, BookmarkCheck, CalendarDays, EyeOff, FolderPlus, Globe, StickyNote, ThumbsDown, ThumbsUp, Trash2 } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/overlays";
import { Badge, Textarea } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useWorkspace, useWsPath } from "@/lib/auth";
import type { Collection, Source } from "@/lib/types";
import { ACCESS_LABEL, CATEGORY_LABEL, cn, formatDate } from "@/lib/utils";
import { ExternalSourceLink } from "./common";

function VerificationRow({ source }: { source: Source }) {
  const access = source.accessibility_status;
  const accessVariant = access === "accessible" ? "success" : access === "not_checked" ? "secondary" : "warning";
  return (
    <div className="flex flex-wrap gap-1.5" aria-label="Verification status">
      <Badge variant="secondary" title="Returned by the configured search provider">Retrieved {formatDate(source.retrieved_at)}</Badge>
      <Badge variant={accessVariant} title={source.http_status ? `HTTP ${source.http_status}` : undefined}>
        {ACCESS_LABEL[access] ?? access}
      </Badge>
      {source.published_date ? (
        <Badge variant={source.published_date_basis === "page_metadata" ? "success" : "outline"}>
          <CalendarDays className="size-3" />
          {source.published_date}
          {source.published_date_basis === "page_metadata" ? " · from page metadata" : " · provider-reported, unconfirmed"}
        </Badge>
      ) : (
        <Badge variant="outline">Publication date unknown</Badge>
      )}
      {source.cited_in_report && <Badge variant="info">Cited in report</Badge>}
      {source.duplicate_of_id && <Badge variant="secondary">Duplicate</Badge>}
      {source.excluded_from_report && <Badge variant="warning">Removed from report</Badge>}
    </div>
  );
}

export function SourceCard({ source, showProject = false, refKey }: { source: Source; showProject?: boolean; refKey?: string }) {
  const ws = useWsPath();
  const { canEdit } = useWorkspace();
  const queryClient = useQueryClient();
  const [notesOpen, setNotesOpen] = useState(false);
  const [notes, setNotes] = useState(source.notes);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const collections = useQuery({ queryKey: ["collections"], queryFn: () => api<Collection[]>(ws("/collections")), enabled: canEdit });

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["sources"] });
    queryClient.invalidateQueries({ queryKey: ["report"] });
    queryClient.invalidateQueries({ queryKey: ["collections"] });
  };
  const update = useMutation({
    mutationFn: (body: Record<string, unknown>) => api<Source>(ws(`/sources/${source.id}`), { method: "PATCH", body }),
    onSuccess: invalidate,
  });
  const remove = useMutation({
    mutationFn: () => api(ws(`/sources/${source.id}`), { method: "DELETE" }),
    onSuccess: invalidate,
  });
  const addToCollection = useMutation({
    mutationFn: (cid: string) => api(ws(`/collections/${cid}/sources`), { method: "POST", body: { source_id: source.id } }),
    onSuccess: invalidate,
  });
  const error = update.error ?? remove.error ?? addToCollection.error;

  return (
    <article className={cn("rounded-xl border bg-card p-4 shadow-xs", source.excluded_from_report && "opacity-75")}>
      <div className="flex flex-col gap-1 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
        <div className="min-w-0">
          <h3 className="font-medium leading-snug">
            {refKey && <span className="mr-1.5 font-mono text-xs text-primary">[{refKey}]</span>}
            <ExternalSourceLink url={source.url}>{source.title}</ExternalSourceLink>
          </h3>
          <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1"><Globe className="size-3" aria-hidden />{source.domain}</span>
            {source.publisher && <span>· {source.publisher}</span>}
            <span>· {CATEGORY_LABEL[source.category] ?? source.category}</span>
            <span title="Keyword overlap with the question plus search-provider rank. Not a quality score.">
              · relevance {source.relevance_score.toFixed(2)}
            </span>
            {showProject && source.project_title && <span>· {source.project_title}</span>}
          </div>
        </div>
        {source.user_rating && (
          <Badge variant={source.user_rating === "useful" ? "success" : "destructive"} className="self-start">
            Marked {source.user_rating}
          </Badge>
        )}
      </div>

      {source.excerpt && <p className="mt-3 text-sm text-foreground/90">{source.excerpt}</p>}
      {source.page_excerpt && (
        <details className="mt-2 text-sm">
          <summary className="cursor-pointer text-xs font-medium text-muted-foreground">Excerpts from the page</summary>
          <p className="mt-1 whitespace-pre-line text-muted-foreground">{source.page_excerpt}</p>
        </details>
      )}
      {source.notes && !notesOpen && (
        <p className="mt-2 rounded-md bg-muted px-3 py-2 text-sm"><span className="font-medium">Note: </span>{source.notes}</p>
      )}
      <div className="mt-3"><VerificationRow source={source} /></div>

      {canEdit && (
        <div className="mt-3 flex flex-wrap gap-1.5 border-t pt-3">
          <Button size="sm" variant={source.user_rating === "useful" ? "secondary" : "ghost"} aria-pressed={source.user_rating === "useful"}
            onClick={() => update.mutate(source.user_rating === "useful" ? { clear_rating: true } : { user_rating: "useful" })}>
            <ThumbsUp /> Useful
          </Button>
          <Button size="sm" variant={source.user_rating === "unreliable" ? "secondary" : "ghost"} aria-pressed={source.user_rating === "unreliable"}
            onClick={() => update.mutate(source.user_rating === "unreliable" ? { clear_rating: true } : { user_rating: "unreliable" })}>
            <ThumbsDown /> Unreliable
          </Button>
          <Button size="sm" variant="ghost" aria-pressed={source.is_saved} onClick={() => update.mutate({ is_saved: !source.is_saved })}>
            {source.is_saved ? <BookmarkCheck /> : <Bookmark />} {source.is_saved ? "Saved" : "Save"}
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button size="sm" variant="ghost"><FolderPlus /> Add to collection</Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent>
              <DropdownMenuLabel>Collections</DropdownMenuLabel>
              {collections.data?.length ? (
                collections.data.map((c) => (
                  <DropdownMenuItem key={c.id} onSelect={() => addToCollection.mutate(c.id)}>{c.name}</DropdownMenuItem>
                ))
              ) : (
                <div className="px-2 py-1.5 text-xs text-muted-foreground">Create a collection in the Source library first.</div>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
          <Button size="sm" variant="ghost" onClick={() => setNotesOpen((v) => !v)}><StickyNote /> Notes</Button>
          <Button size="sm" variant="ghost" onClick={() => update.mutate({ excluded_from_report: !source.excluded_from_report })}>
            <EyeOff /> {source.excluded_from_report ? "Restore to report" : "Remove from report"}
          </Button>
          <Button size="sm" variant="ghost" className="text-destructive" onClick={() => setConfirmDelete(true)}><Trash2 /> Delete</Button>
        </div>
      )}
      {notesOpen && (
        <div className="mt-3 space-y-2">
          <Textarea aria-label="Source notes" value={notes} maxLength={5000} onChange={(e) => setNotes(e.target.value)} />
          <div className="flex gap-2">
            <Button size="sm" onClick={() => update.mutate({ notes }, { onSuccess: () => setNotesOpen(false) })}>Save note</Button>
            <Button size="sm" variant="ghost" onClick={() => { setNotes(source.notes); setNotesOpen(false); }}>Cancel</Button>
          </div>
        </div>
      )}
      {error && <p role="alert" className="mt-2 text-sm text-destructive">{(error as Error).message}</p>}
      <Dialog open={confirmDelete} onOpenChange={setConfirmDelete}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete this source?</DialogTitle>
            <DialogDescription>
              It is removed from the project, its collections and report citations. Report statements that relied only on it become unsupported. This cannot be undone.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirmDelete(false)}>Cancel</Button>
            <Button variant="destructive" onClick={() => remove.mutate(undefined, { onSuccess: () => setConfirmDelete(false) })}>Delete source</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </article>
  );
}

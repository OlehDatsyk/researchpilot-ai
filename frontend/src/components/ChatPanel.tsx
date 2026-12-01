import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, MessageSquarePlus, Send, Trash2 } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Alert, AlertDescription, Badge, Textarea } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useWorkspace, useWsPath } from "@/lib/auth";
import type { Conversation, Message } from "@/lib/types";
import { cn, relativeTime } from "@/lib/utils";
import { EmptyState, ErrorState, ExternalSourceLink, LoadingState, Spinner, useSystemStatus } from "./common";

function AssistantMessage({ m }: { m: Message }) {
  const p = m.payload;
  return (
    <div className="space-y-3">
      <p className="whitespace-pre-line leading-relaxed">{m.content}</p>
      {p.evidence_sufficient === false && (
        <Alert variant="warning">
          <AlertTriangle />
          <AlertDescription>The collected evidence does not fully answer this question.</AlertDescription>
        </Alert>
      )}
      {p.evidence_statements && p.evidence_statements.length > 0 && (
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">What the sources say</p>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">
            {p.evidence_statements.map((s, i) => (
              <li key={i}>
                {s.statement}{" "}
                {s.supported ? (
                  s.source_refs.map((r) => <span key={r} className="ml-0.5 rounded bg-accent px-1 font-mono text-[11px] text-accent-foreground">{r}</span>)
                ) : (
                  <Badge variant="warning">unsupported</Badge>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {p.interpretation && (
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Interpretation (not directly from sources)</p>
          <p className="mt-1 text-sm text-muted-foreground">{p.interpretation}</p>
        </div>
      )}
      {p.citations && p.citations.length > 0 && (
        <div className="rounded-lg bg-muted/60 p-3">
          <p className="text-xs font-medium text-muted-foreground">Sources used</p>
          <ul className="mt-1 space-y-1 text-sm">
            {p.citations.map((c) => (
              <li key={c.ref}>
                <span className="mr-1.5 font-mono text-xs text-primary">{c.ref}</span>
                <ExternalSourceLink url={c.url}>{c.title}</ExternalSourceLink>
                <span className="ml-1 text-xs text-muted-foreground">{c.domain}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {(p.invalid_citations_removed ?? 0) > 0 && (
        <p className="text-xs text-muted-foreground">{p.invalid_citations_removed} citation(s) to sources outside this project were removed.</p>
      )}
    </div>
  );
}

export function ChatPanel({ projectId, hasSources }: { projectId: string; hasSources: boolean }) {
  const ws = useWsPath();
  const { canEdit } = useWorkspace();
  const { data: status } = useSystemStatus();
  const queryClient = useQueryClient();
  const base = ws(`/projects/${projectId}/conversations`);
  const [active, setActive] = useState<string | null>(null);
  const [text, setText] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);

  const conversations = useQuery({ queryKey: ["conversations", projectId], queryFn: () => api<Conversation[]>(base) });
  const activeId = active ?? conversations.data?.[0]?.id ?? null;
  const messages = useQuery({
    queryKey: ["messages", activeId],
    queryFn: () => api<Message[]>(`${base}/${activeId}/messages`),
    enabled: !!activeId,
  });
  const create = useMutation({
    mutationFn: () => api<Conversation>(base, { method: "POST", body: {} }),
    onSuccess: (c) => {
      queryClient.invalidateQueries({ queryKey: ["conversations", projectId] });
      setActive(c.id);
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`${base}/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setActive(null);
      queryClient.invalidateQueries({ queryKey: ["conversations", projectId] });
    },
  });
  const send = useMutation({
    mutationFn: async (content: string) => {
      let id = activeId;
      if (!id) {
        const c = await api<Conversation>(base, { method: "POST", body: {} });
        id = c.id;
        setActive(id);
        queryClient.invalidateQueries({ queryKey: ["conversations", projectId] });
      }
      await api<Message[]>(`${base}/${id}/messages`, { method: "POST", body: { content } });
      return id;
    },
    onSuccess: (id) => {
      setText("");
      queryClient.invalidateQueries({ queryKey: ["messages", id] });
    },
    onSettled: (id) => queryClient.invalidateQueries({ queryKey: ["messages", id ?? activeId] }),
  });

  useEffect(() => {
    bottomRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [messages.data?.length]);

  function submit(e: FormEvent) {
    e.preventDefault();
    if (text.trim()) send.mutate(text.trim());
  }

  if (status && !status.ai.configured) {
    return (
      <EmptyState
        title="Research chat needs an AI provider"
        description="Set OPENAI_API_KEY, ANTHROPIC_API_KEY or GEMINI_API_KEY on the server to ask follow-up questions about collected evidence."
      />
    );
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[220px_1fr]">
      <div className="space-y-2">
        {canEdit && (
          <Button variant="outline" className="w-full" onClick={() => create.mutate()} disabled={create.isPending}>
            <MessageSquarePlus /> New conversation
          </Button>
        )}
        {conversations.isLoading ? (
          <LoadingState rows={2} />
        ) : (
          <ul className="space-y-1">
            {conversations.data?.map((c) => (
              <li key={c.id} className="group flex items-center gap-1">
                <button
                  onClick={() => setActive(c.id)}
                  className={cn("flex-1 truncate rounded-md px-2 py-1.5 text-left text-sm cursor-pointer", c.id === activeId ? "bg-accent text-accent-foreground" : "hover:bg-muted")}
                >
                  {c.title}
                  <span className="block text-xs text-muted-foreground">{relativeTime(c.created_at)}</span>
                </button>
                {canEdit && (
                  <Button size="icon" variant="ghost" aria-label={`Delete conversation ${c.title}`} onClick={() => remove.mutate(c.id)}>
                    <Trash2 />
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="flex min-h-[420px] flex-col rounded-xl border bg-card">
        <div className="flex-1 space-y-4 overflow-y-auto p-4" aria-live="polite">
          {!hasSources && (
            <Alert variant="warning">
              <AlertDescription>This project has no collected sources yet. Run the research first — answers are grounded only in this project's evidence.</AlertDescription>
            </Alert>
          )}
          {messages.error && <ErrorState error={messages.error} />}
          {!activeId || (messages.data && messages.data.length === 0) ? (
            <p className="text-sm text-muted-foreground">
              Ask a follow-up question about this research. Answers use only this project's collected sources, cite them, and say when the evidence does not answer the question.
            </p>
          ) : (
            messages.data?.map((m) => (
              <div key={m.id} className={cn("max-w-[92%] rounded-xl px-4 py-3", m.role === "user" ? "ml-auto bg-primary text-primary-foreground" : "bg-muted/50")}>
                {m.role === "user" ? <p className="whitespace-pre-line">{m.content}</p> : <AssistantMessage m={m} />}
              </div>
            ))
          )}
          {send.isPending && (
            <div className="flex items-center gap-2 text-sm text-muted-foreground"><Spinner /> Reading the evidence…</div>
          )}
          <div ref={bottomRef} />
        </div>
        {send.error && <p role="alert" className="px-4 pb-2 text-sm text-destructive">{(send.error as Error).message}</p>}
        {canEdit ? (
          <form onSubmit={submit} className="flex gap-2 border-t p-3">
            <Textarea
              aria-label="Follow-up question"
              value={text}
              maxLength={4000}
              rows={2}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) submit(e);
              }}
              placeholder="e.g. What do the sources say about maintenance costs?"
              className="min-h-0 resize-none"
            />
            <Button type="submit" size="icon" aria-label="Send question" disabled={!text.trim() || send.isPending} className="self-end">
              <Send />
            </Button>
          </form>
        ) : (
          <p className="border-t p-3 text-sm text-muted-foreground">Viewers can read conversations but not send questions.</p>
        )}
      </div>
    </div>
  );
}

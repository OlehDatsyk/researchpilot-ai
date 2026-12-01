import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Info, Minus, Plus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router-dom";
import { PageHeader, ProviderNotice, Spinner, useSystemStatus } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Alert, AlertDescription, Card, CardContent, CardDescription, CardHeader, CardTitle, Input, Label, Textarea } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { useWorkspace, useWsPath } from "@/lib/auth";
import type { Depth, Project, Run } from "@/lib/types";
import { CATEGORY_LABEL, cn } from "@/lib/utils";

const DEFAULT_DEPTHS = [
  { key: "quick", label: "Quick overview", description: "Up to 3 searches and 15 sources. Uses search-result snippets only.", limitations: "Pages are not opened." },
  { key: "standard", label: "Standard research", description: "Up to 6 searches and 40 sources. Opens the 8 most relevant pages.", limitations: "Only public pages are read." },
  { key: "deep", label: "Deep research", description: "Up to 10 searches and 80 sources. Opens the 20 most relevant pages.", limitations: "Uses more search and AI quota." },
];

export default function NewResearch() {
  const ws = useWsPath();
  const { canEdit } = useWorkspace();
  const { data: status } = useSystemStatus();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [title, setTitle] = useState("");
  const [question, setQuestion] = useState("");
  const [objectives, setObjectives] = useState<string[]>([""]);
  const [depth, setDepth] = useState<Depth>("standard");
  const [categories, setCategories] = useState<string[]>([]);
  const [instructions, setInstructions] = useState("");
  const [error, setError] = useState<string | null>(null);
  const depths = status?.depths ?? DEFAULT_DEPTHS;
  const canRun = Boolean(status?.search.configured);

  const mutation = useMutation({
    mutationFn: async (start: boolean) => {
      const project = await api<Project>(ws("/projects"), {
        method: "POST",
        body: { title, question, objectives: objectives.filter((o) => o.trim()), depth, source_categories: categories, instructions },
      });
      if (start) {
        try {
          await api<Run>(ws(`/projects/${project.id}/runs`), { method: "POST" });
        } catch (err) {
          // Project is saved; surface the start error on the project page.
          return { project, startError: (err as ApiError).message };
        }
      }
      return { project, startError: null as string | null };
    },
    onSuccess: ({ project, startError }) => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      navigate(`/app/projects/${project.id}?tab=progress`, { state: { startError } });
    },
    onError: (err) => setError((err as Error).message),
  });

  function submit(e: FormEvent, start: boolean) {
    e.preventDefault();
    setError(null);
    mutation.mutate(start);
  }

  if (!canEdit) {
    return (
      <Alert variant="warning">
        <AlertDescription>Your role (viewer) can read projects but cannot create research.</AlertDescription>
      </Alert>
    );
  }

  const valid = title.trim().length > 0 && question.trim().length >= 10;

  return (
    <>
      <PageHeader title="New research" description="Describe what you want to find out. You can edit the project before starting." />
      <div className="mb-6">
        <ProviderNotice />
      </div>
      <form onSubmit={(e) => submit(e, canRun)} className="grid gap-6 lg:grid-cols-[1fr_320px]">
        <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Research question</CardTitle>
              <CardDescription>Be specific about scope, population, time period or geography.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              {error && (
                <Alert variant="destructive">
                  <AlertDescription>{error}</AlertDescription>
                </Alert>
              )}
              <div className="space-y-1.5">
                <Label htmlFor="title">Project title</Label>
                <Input id="title" required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Heat pumps in cold climates" />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="question">Question</Label>
                <Textarea id="question" required minLength={10} maxLength={2000} rows={3} value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="How well do air-source heat pumps perform in climates below -15 °C?" />
                <p className="text-xs text-muted-foreground">{question.length}/2000 · at least 10 characters</p>
              </div>
              <fieldset className="space-y-2">
                <legend className="text-sm font-medium">Research objectives <span className="font-normal text-muted-foreground">(optional, up to 10)</span></legend>
                {objectives.map((o, i) => (
                  <div key={i} className="flex gap-2">
                    <Input
                      aria-label={`Objective ${i + 1}`}
                      maxLength={300}
                      value={o}
                      onChange={(e) => setObjectives(objectives.map((x, j) => (j === i ? e.target.value : x)))}
                      placeholder="e.g. Efficiency at very low temperatures"
                    />
                    <Button variant="ghost" size="icon" aria-label={`Remove objective ${i + 1}`} onClick={() => setObjectives(objectives.length > 1 ? objectives.filter((_, j) => j !== i) : [""])}>
                      <Minus />
                    </Button>
                  </div>
                ))}
                {objectives.length < 10 && (
                  <Button variant="outline" size="sm" onClick={() => setObjectives([...objectives, ""])}>
                    <Plus /> Add objective
                  </Button>
                )}
              </fieldset>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Research depth</CardTitle>
              <CardDescription>Depth sets hard limits on searches, sources and pages opened.</CardDescription>
            </CardHeader>
            <CardContent>
              <div role="radiogroup" aria-label="Research depth" className="grid gap-3 sm:grid-cols-3">
                {depths.map((d) => (
                  <button
                    type="button"
                    key={d.key}
                    role="radio"
                    aria-checked={depth === d.key}
                    onClick={() => setDepth(d.key as Depth)}
                    className={cn(
                      "rounded-lg border p-3 text-left text-sm transition-colors cursor-pointer",
                      depth === d.key ? "border-primary bg-accent/60 ring-1 ring-primary" : "hover:bg-muted",
                    )}
                  >
                    <div className="font-medium">{d.label}</div>
                    <p className="mt-1 text-xs text-muted-foreground">{d.description}</p>
                    <p className="mt-2 text-xs text-amber-800">{d.limitations}</p>
                  </button>
                ))}
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Preferences</CardTitle>
              <CardDescription>Preferred categories add targeted searches and slightly raise those sources' relevance.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <fieldset>
                <legend className="mb-2 text-sm font-medium">Preferred source categories</legend>
                <div className="flex flex-wrap gap-2">
                  {Object.entries(CATEGORY_LABEL).filter(([k]) => k !== "other").map(([key, label]) => {
                    const on = categories.includes(key);
                    return (
                      <button
                        type="button"
                        key={key}
                        aria-pressed={on}
                        onClick={() => setCategories(on ? categories.filter((c) => c !== key) : [...categories, key])}
                        className={cn("rounded-full border px-3 py-1 text-sm cursor-pointer", on ? "border-primary bg-accent text-accent-foreground" : "hover:bg-muted")}
                      >
                        {label}
                      </button>
                    );
                  })}
                </div>
              </fieldset>
              <div className="space-y-1.5">
                <Label htmlFor="instructions">Research instructions <span className="text-muted-foreground">(optional)</span></Label>
                <Textarea id="instructions" maxLength={2000} rows={3} value={instructions} onChange={(e) => setInstructions(e.target.value)} placeholder="Audience, focus or format preferences, e.g. 'Focus on residential buildings in Canada.'" />
                <p className="text-xs text-muted-foreground">Instructions guide focus and format. They cannot override evidence or citation rules.</p>
              </div>
            </CardContent>
          </Card>
        </div>

        <aside className="space-y-4 lg:sticky lg:top-8 lg:self-start">
          <Card>
            <CardContent className="space-y-3 pt-5">
              <Button type="submit" className="w-full" disabled={!valid || mutation.isPending || !canRun}>
                {mutation.isPending && <Spinner />} Create and start research
              </Button>
              <Button variant="outline" className="w-full" disabled={!valid || mutation.isPending} onClick={(e) => submit(e as unknown as FormEvent, false)}>
                Save as draft
              </Button>
              {!canRun && status && (
                <p className="text-xs text-muted-foreground">Starting research is disabled until a web search provider is configured. You can still save a draft.</p>
              )}
            </CardContent>
          </Card>
          <Alert variant="info">
            <Info />
            <AlertDescription>
              Runs execute in the background. You can leave this page, pause or cancel, and return later.
              {status && !status.ai.configured && " Without an AI provider, the report lists sources and excerpts only."}
            </AlertDescription>
          </Alert>
        </aside>
      </form>
    </>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FolderOpen, Library, Plus, Search, Trash2, X } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { EmptyState, ErrorState, LoadingState, PageHeader } from "@/components/common";
import { SourceCard } from "@/components/SourceCard";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, Input, Label, Select } from "@/components/ui/primitives";
import { api, qs } from "@/lib/api";
import { useWorkspace, useWsPath } from "@/lib/auth";
import type { Collection, Project, SourcePage } from "@/lib/types";
import { ACCESS_LABEL, CATEGORY_LABEL, cn } from "@/lib/utils";

const PAGE_SIZE = 20;

export default function SourceLibrary() {
  const ws = useWsPath();
  const { current, canEdit } = useWorkspace();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const [newCollection, setNewCollection] = useState("");
  const filters = {
    q: params.get("q") ?? "",
    project_id: params.get("project") ?? "",
    collection_id: params.get("collection") ?? "",
    domain: params.get("domain") ?? "",
    category: params.get("category") ?? "",
    accessibility: params.get("access") ?? "",
    rating: params.get("rating") ?? "",
    saved: params.get("saved") ?? "",
    published_from: params.get("from") ?? "",
    published_to: params.get("to") ?? "",
    include_duplicates: params.get("dupes") === "1",
    sort: params.get("sort") ?? "relevance",
    page: Number(params.get("page") ?? "1"),
  };
  const setFilter = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "page") next.delete("page");
    setParams(next, { replace: true });
  };

  const sources = useQuery({
    queryKey: ["sources", "library", current?.id, filters],
    queryFn: () =>
      api<SourcePage>(
        ws(
          `/sources${qs({
            ...filters,
            saved: filters.saved || undefined,
            include_duplicates: filters.include_duplicates || undefined,
            page_size: PAGE_SIZE,
          })}`,
        ),
      ),
    placeholderData: (prev) => prev,
  });
  const projects = useQuery({ queryKey: ["projects", current?.id, "", ""], queryFn: () => api<Project[]>(ws("/projects")) });
  const domains = useQuery({ queryKey: ["domains", current?.id], queryFn: () => api<{ domain: string; count: number }[]>(ws("/sources/domains")) });
  const collections = useQuery({ queryKey: ["collections"], queryFn: () => api<Collection[]>(ws("/collections")) });
  const createCollection = useMutation({
    mutationFn: (name: string) => api<Collection>(ws("/collections"), { method: "POST", body: { name } }),
    onSuccess: () => {
      setNewCollection("");
      queryClient.invalidateQueries({ queryKey: ["collections"] });
    },
  });
  const deleteCollection = useMutation({
    mutationFn: (id: string) => api(ws(`/collections/${id}`), { method: "DELETE" }),
    onSuccess: () => {
      setFilter("collection", "");
      queryClient.invalidateQueries({ queryKey: ["collections"] });
    },
  });
  const removeFromCollection = useMutation({
    mutationFn: ({ cid, sid }: { cid: string; sid: string }) => api(ws(`/collections/${cid}/sources/${sid}`), { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["sources"] });
      queryClient.invalidateQueries({ queryKey: ["collections"] });
    },
  });

  const activeFilters = Object.entries(filters).filter(([k, v]) => !["sort", "page"].includes(k) && Boolean(v)).length;
  const totalPages = sources.data ? Math.max(1, Math.ceil(sources.data.total / PAGE_SIZE)) : 1;

  return (
    <>
      <PageHeader title="Source library" description="Every source collected across this workspace's projects." />
      <div className="grid gap-6 lg:grid-cols-[260px_1fr]">
        <aside className="space-y-4">
          <Card>
            <CardHeader><CardTitle className="text-sm">Collections</CardTitle></CardHeader>
            <CardContent className="space-y-2">
              <button
                onClick={() => setFilter("collection", "")}
                className={cn("flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm cursor-pointer", !filters.collection_id ? "bg-accent text-accent-foreground" : "hover:bg-muted")}
              >
                <Library className="size-4" /> All sources
              </button>
              {collections.data?.map((c) => (
                <div key={c.id} className="flex items-center gap-1">
                  <button
                    onClick={() => setFilter("collection", c.id)}
                    className={cn("flex flex-1 items-center gap-2 truncate rounded-md px-2 py-1.5 text-left text-sm cursor-pointer", filters.collection_id === c.id ? "bg-accent text-accent-foreground" : "hover:bg-muted")}
                  >
                    <FolderOpen className="size-4 shrink-0" /> <span className="truncate">{c.name}</span>
                    <span className="ml-auto text-xs text-muted-foreground">{c.source_count}</span>
                  </button>
                  {canEdit && (
                    <Button size="icon" variant="ghost" aria-label={`Delete collection ${c.name}`} onClick={() => deleteCollection.mutate(c.id)}>
                      <Trash2 />
                    </Button>
                  )}
                </div>
              ))}
              {canEdit && (
                <form
                  className="flex gap-1 pt-1"
                  onSubmit={(e: FormEvent) => {
                    e.preventDefault();
                    if (newCollection.trim()) createCollection.mutate(newCollection.trim());
                  }}
                >
                  <Input aria-label="New collection name" placeholder="New collection" value={newCollection} maxLength={120} onChange={(e) => setNewCollection(e.target.value)} />
                  <Button type="submit" size="icon" aria-label="Create collection" disabled={!newCollection.trim()}><Plus /></Button>
                </form>
              )}
              {createCollection.error && <p role="alert" className="text-xs text-destructive">{(createCollection.error as Error).message}</p>}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex-row items-center justify-between">
              <CardTitle className="text-sm">Filters</CardTitle>
              {activeFilters > 0 && (
                <Button size="sm" variant="ghost" onClick={() => { setQ(""); setParams({}, { replace: true }); }}>
                  <X /> Clear
                </Button>
              )}
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="space-y-1">
                <Label htmlFor="f-project">Project</Label>
                <Select id="f-project" value={filters.project_id} onChange={(e) => setFilter("project", e.target.value)}>
                  <option value="">All projects</option>
                  {projects.data?.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
                </Select>
              </div>
              <div className="space-y-1">
                <Label htmlFor="f-domain">Domain</Label>
                <Select id="f-domain" value={filters.domain} onChange={(e) => setFilter("domain", e.target.value)}>
                  <option value="">All domains</option>
                  {domains.data?.map((d) => <option key={d.domain} value={d.domain}>{d.domain} ({d.count})</option>)}
                </Select>
              </div>
              <div className="space-y-1">
                <Label htmlFor="f-category">Category</Label>
                <Select id="f-category" value={filters.category} onChange={(e) => setFilter("category", e.target.value)}>
                  <option value="">All categories</option>
                  {Object.entries(CATEGORY_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </Select>
              </div>
              <div className="space-y-1">
                <Label htmlFor="f-access">Accessibility</Label>
                <Select id="f-access" value={filters.accessibility} onChange={(e) => setFilter("access", e.target.value)}>
                  <option value="">Any</option>
                  {Object.entries(ACCESS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </Select>
              </div>
              <div className="space-y-1">
                <Label htmlFor="f-rating">Your rating</Label>
                <Select id="f-rating" value={filters.rating} onChange={(e) => setFilter("rating", e.target.value)}>
                  <option value="">Any</option>
                  <option value="useful">Useful</option>
                  <option value="unreliable">Unreliable</option>
                  <option value="unrated">Not rated</option>
                </Select>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div className="space-y-1">
                  <Label htmlFor="f-from">Published from</Label>
                  <Input id="f-from" type="date" value={filters.published_from} onChange={(e) => setFilter("from", e.target.value)} />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="f-to">to</Label>
                  <Input id="f-to" type="date" value={filters.published_to} onChange={(e) => setFilter("to", e.target.value)} />
                </div>
              </div>
              <p className="text-xs text-muted-foreground">Date filters only match sources with a known publication date.</p>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={filters.saved === "true"} onChange={(e) => setFilter("saved", e.target.checked ? "true" : "")} />
                Saved only
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={filters.include_duplicates} onChange={(e) => setFilter("dupes", e.target.checked ? "1" : "")} />
                Include duplicates
              </label>
            </CardContent>
          </Card>
        </aside>

        <section className="min-w-0 space-y-3">
          <div className="flex flex-col gap-2 sm:flex-row">
            <form className="relative flex-1" onSubmit={(e) => { e.preventDefault(); setFilter("q", q.trim()); }}>
              <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted-foreground" aria-hidden />
              <Input aria-label="Search sources" placeholder="Search titles, excerpts, URLs and notes — press Enter" className="pl-8" value={q} onChange={(e) => setQ(e.target.value)} onBlur={() => setFilter("q", q.trim())} />
            </form>
            <Select aria-label="Sort sources" className="sm:w-48" value={filters.sort} onChange={(e) => setFilter("sort", e.target.value)}>
              <option value="relevance">Sort: relevance</option>
              <option value="newest">Sort: newest collected</option>
              <option value="published">Sort: publication date</option>
              <option value="title">Sort: title</option>
              <option value="domain">Sort: domain</option>
            </Select>
          </div>
          {sources.isLoading ? (
            <LoadingState rows={4} />
          ) : sources.error ? (
            <ErrorState error={sources.error} onRetry={() => sources.refetch()} />
          ) : !sources.data?.items.length ? (
            <EmptyState icon={<Library className="size-5" />} title={activeFilters ? "No sources match these filters" : "No sources collected yet"} description={activeFilters ? "Adjust or clear the filters." : "Run research in a project to start building your library."} />
          ) : (
            <>
              <p className="text-sm text-muted-foreground">{sources.data.total} source(s)</p>
              {sources.data.items.map((s) => (
                <div key={s.id} className="space-y-1">
                  <SourceCard source={s} showProject />
                  {filters.collection_id && canEdit && (
                    <Button size="sm" variant="ghost" onClick={() => removeFromCollection.mutate({ cid: filters.collection_id, sid: s.id })}>
                      Remove from this collection
                    </Button>
                  )}
                </div>
              ))}
              {totalPages > 1 && (
                <nav aria-label="Pagination" className="flex items-center justify-between pt-2">
                  <Button variant="outline" size="sm" disabled={filters.page <= 1} onClick={() => setFilter("page", String(filters.page - 1))}>Previous</Button>
                  <span className="text-sm text-muted-foreground">Page {filters.page} of {totalPages}</span>
                  <Button variant="outline" size="sm" disabled={filters.page >= totalPages} onClick={() => setFilter("page", String(filters.page + 1))}>Next</Button>
                </nav>
              )}
            </>
          )}
        </section>
      </div>
    </>
  );
}

import { useMutation } from "@tanstack/react-query";
import { AlertTriangle, Download, FileText, Info } from "lucide-react";
import { Fragment, type ReactNode, useState } from "react";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/overlays";
import { Alert, AlertDescription, Badge } from "@/components/ui/primitives";
import { download } from "@/lib/api";
import { useWsPath } from "@/lib/auth";
import type { BibEntry, CitedText, Report, Statement } from "@/lib/types";
import { ACCESS_LABEL, formatDate, safeHttpUrl } from "@/lib/utils";

function CitationLinks({ refs, bib }: { refs: string[]; bib: Record<string, BibEntry> }) {
  if (!refs.length) {
    return (
      <Badge variant="warning" className="ml-1.5 align-middle" title="No valid citation supports this statement">
        <AlertTriangle className="size-3" /> unsupported
      </Badge>
    );
  }
  return (
    <span className="ml-1 whitespace-nowrap">
      {refs.map((ref) => {
        const entry = bib[ref];
        return (
          <a
            key={ref}
            href={`#ref-${ref}`}
            className="ml-0.5 rounded bg-accent px-1 font-mono text-[11px] font-medium text-accent-foreground hover:underline"
            title={entry ? `${entry.title} — ${entry.domain}` : ref}
          >
            {ref}
          </a>
        );
      })}
    </span>
  );
}

function StatementItem({ s, bib }: { s: Statement; bib: Record<string, BibEntry> }) {
  return (
    <li className="leading-relaxed">
      {s.statement}
      {s.kind === "interpretation" && <Badge variant="secondary" className="ml-1.5 align-middle">interpretation</Badge>}
      <CitationLinks refs={s.source_refs} bib={bib} />
      {s.support_level === "multiple_sources" && <span className="sr-only">Cited by multiple sources.</span>}
      {s.low_overlap && (
        <span className="ml-1.5 text-xs text-amber-800" title="Few of this statement's key words appear in the cited text. Check the source.">
          (check citation)
        </span>
      )}
    </li>
  );
}

function StatementList({ items, bib }: { items: Statement[]; bib: Record<string, BibEntry> }) {
  return <ul className="list-disc space-y-2 pl-5">{items.map((s, i) => <StatementItem key={i} s={s} bib={bib} />)}</ul>;
}

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className="scroll-mt-20 border-t pt-6">
      <h2 className="mb-3 text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Cited({ block, bib }: { block: CitedText; bib: Record<string, BibEntry> }) {
  return (
    <p className="leading-relaxed">
      {block.text}
      <CitationLinks refs={block.source_refs} bib={bib} />
    </p>
  );
}

export function ReportView({ report }: { report: Report }) {
  const ws = useWsPath();
  const c = report.content;
  const bib = Object.fromEntries(c.bibliography.map((b) => [b.ref, b]));
  const [exportError, setExportError] = useState<string | null>(null);
  const exportMutation = useMutation({
    mutationFn: (fmt: string) => download(ws(`/reports/${report.id}/export/${fmt}`), `report.${fmt}`),
    onError: (e) => setExportError((e as Error).message),
    onSuccess: () => setExportError(null),
  });
  const gaps = [...(c.open_questions ?? []), ...(c.missing_information ?? [])];
  const toc = [
    ["summary", "Executive summary", !!c.executive_summary],
    ["methodology", "Methodology", true],
    ["findings", "Key findings", c.key_findings.length > 0],
    ["topics", "Topic analysis", c.topics.length > 0],
    ["contradictions", "Contradictory evidence", c.contradictory_evidence.length > 0],
    ["recommendations", "Recommendations", c.recommendations.length > 0],
    ["limitations", "Limitations", c.limitations.length > 0],
    ["gaps", "Open questions", gaps.length > 0],
    ["conclusion", "Conclusion", !!c.conclusion],
    ["bibliography", "Bibliography", true],
  ].filter(([, , show]) => show) as [string, string, boolean][];

  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_200px]">
      <article className="min-w-0 rounded-xl border bg-card p-5 shadow-xs sm:p-8">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Research report · {c.depth_label}</p>
            <h1 className="mt-1 text-2xl font-semibold tracking-tight">{c.title}</h1>
            <p className="mt-1 text-xs text-muted-foreground">
              Generated {formatDate(c.generated_at, true)}
              {c.generation_mode === "ai" ? ` · AI: ${c.ai_provider} ${c.ai_model}` : " · sources only (no AI)"}
              {c.search_provider && ` · search: ${c.search_provider}`}
            </p>
          </div>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="outline" disabled={exportMutation.isPending}><Download /> Export</Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={() => exportMutation.mutate("pdf")}><FileText /> PDF</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => exportMutation.mutate("docx")}><FileText /> Word (DOCX)</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => exportMutation.mutate("md")}><FileText /> Markdown</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => exportMutation.mutate("csv")}><FileText /> Sources (CSV)</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
        {exportError && <p role="alert" className="mt-2 text-sm text-destructive">{exportError}</p>}
        <Alert variant={c.generation_mode === "ai" ? "info" : "warning"} className="mt-4">
          <Info />
          <AlertDescription>{c.notice}</AlertDescription>
        </Alert>
        <div className="mt-3 flex flex-wrap gap-2 text-xs text-muted-foreground">
          <span>{c.citation_stats.cited_statements} of {c.citation_stats.statements} statements cite a valid source</span>
          {c.citation_stats.unsupported_statements > 0 && <Badge variant="warning">{c.citation_stats.unsupported_statements} unsupported</Badge>}
          {c.citation_stats.invalid_citations_removed > 0 && <Badge variant="secondary">{c.citation_stats.invalid_citations_removed} invalid citations removed</Badge>}
        </div>

        <div className="mt-6 space-y-6">
          <section>
            <h2 className="mb-2 text-lg font-semibold">Research question</h2>
            <p>{c.question}</p>
            {c.objectives.length > 0 && <ul className="mt-2 list-disc pl-5 text-sm text-muted-foreground">{c.objectives.map((o) => <li key={o}>{o}</li>)}</ul>}
            {c.interpretation && c.interpretation !== c.question && <p className="mt-2 text-sm text-muted-foreground"><span className="font-medium">Interpretation: </span>{c.interpretation}</p>}
          </section>
          {c.executive_summary && <Section id="summary" title="Executive summary"><Cited block={c.executive_summary} bib={bib} /></Section>}
          <Section id="methodology" title="Methodology"><p className="text-sm leading-relaxed text-muted-foreground">{c.methodology}</p></Section>
          {c.key_findings.length > 0 && <Section id="findings" title="Key findings"><StatementList items={c.key_findings} bib={bib} /></Section>}
          {c.topics.length > 0 && (
            <Section id="topics" title="Topic-by-topic analysis">
              <div className="space-y-6">
                {c.topics.map((t) => (
                  <div key={t.name}>
                    <h3 className="font-semibold">{t.name}</h3>
                    {t.objective && <p className="text-sm text-muted-foreground">{t.objective}</p>}
                    {t.analysis && <p className="mt-2 leading-relaxed">{t.analysis}</p>}
                    {(["findings", "agreements", "contradictions"] as const).map((k) =>
                      t[k].length ? (
                        <Fragment key={k}>
                          <h4 className="mt-3 text-sm font-medium capitalize">{k === "agreements" ? "Agreement between sources" : k}</h4>
                          <div className="mt-1 text-sm"><StatementList items={t[k]} bib={bib} /></div>
                        </Fragment>
                      ) : null,
                    )}
                    {t.evidence.length > 0 && (
                      <>
                        <h4 className="mt-3 text-sm font-medium">Supporting evidence <span className="font-normal text-muted-foreground">(verbatim excerpts)</span></h4>
                        <div className="mt-2 space-y-2">
                          {t.evidence.map((e, i) => (
                            <blockquote key={i} className="border-l-2 border-primary/40 pl-3 text-sm text-muted-foreground">
                              “{e.excerpt}” <CitationLinks refs={[e.source_ref]} bib={bib} />
                            </blockquote>
                          ))}
                        </div>
                      </>
                    )}
                    {!t.analysis && !t.findings.length && !t.evidence.length && (
                      <p className="mt-2 text-sm text-amber-800">No evidence was found for this subtopic.</p>
                    )}
                  </div>
                ))}
              </div>
            </Section>
          )}
          {c.trends.length > 0 && <Section id="trends" title="Trends"><StatementList items={c.trends} bib={bib} /></Section>}
          {c.contradictory_evidence.length > 0 && <Section id="contradictions" title="Contradictory evidence"><StatementList items={c.contradictory_evidence} bib={bib} /></Section>}
          {c.recommendations.length > 0 && <Section id="recommendations" title="Recommendations"><StatementList items={c.recommendations} bib={bib} /></Section>}
          {c.limitations.length > 0 && <Section id="limitations" title="Limitations"><ul className="list-disc space-y-1 pl-5 text-sm">{c.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul></Section>}
          {gaps.length > 0 && <Section id="gaps" title="Open questions and missing information"><ul className="list-disc space-y-1 pl-5 text-sm">{gaps.map((g, i) => <li key={i}>{g}</li>)}</ul></Section>}
          {c.conclusion && <Section id="conclusion" title="Conclusion"><Cited block={c.conclusion} bib={bib} /></Section>}
          <Section id="bibliography" title="Source bibliography">
            {c.bibliography.length === 0 ? (
              <p className="text-sm text-muted-foreground">No sources remain in this report.</p>
            ) : (
              <ol className="space-y-3 text-sm">
                {c.bibliography.map((b) => {
                  const url = safeHttpUrl(b.url);
                  return (
                    <li key={b.ref} id={`ref-${b.ref}`} className="scroll-mt-20">
                      <span className="mr-2 font-mono text-xs font-semibold text-primary">[{b.ref}]</span>
                      {url ? <a href={url} target="_blank" rel="noopener noreferrer nofollow" className="font-medium hover:underline">{b.title}</a> : <span className="font-medium">{b.title}</span>}
                      <div className="text-xs text-muted-foreground">
                        {b.domain} · {b.published_date ? `published ${b.published_date} (${b.published_date_basis === "page_metadata" ? "page metadata" : "provider-reported, unconfirmed"})` : "publication date unknown"} · retrieved {formatDate(b.retrieved_at)} · {ACCESS_LABEL[b.accessibility_status ?? "not_checked"]}
                      </div>
                      {url && <div className="break-all text-xs text-muted-foreground">{url}</div>}
                    </li>
                  );
                })}
              </ol>
            )}
          </Section>
        </div>
      </article>
      <nav aria-label="Report sections" className="hidden xl:block">
        <div className="sticky top-8 space-y-1 text-sm">
          <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Contents</p>
          {toc.map(([id, label]) => (
            <a key={id} href={`#${id}`} className="block rounded px-2 py-1 text-muted-foreground hover:bg-muted hover:text-foreground">{label}</a>
          ))}
        </div>
      </nav>
    </div>
  );
}

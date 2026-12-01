import { ArrowRight, BookOpenCheck, FileText, GitCompare, Link2, MessagesSquare, Search, ShieldCheck } from "lucide-react";
import { Link } from "react-router-dom";
import { useSystemStatus } from "@/components/common";
import { Logo } from "@/components/Logo";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/primitives";
import { useAuth } from "@/lib/auth";

const FEATURES = [
  { icon: Search, title: "Multi-step research runs", text: "Plans subtopics, generates queries, searches a configured web search API, collects and de-duplicates sources." },
  { icon: Link2, title: "Citations you can check", text: "Every claim links to the sources it relies on. Citations to unknown or removed sources are stripped and the claim is labelled unsupported." },
  { icon: GitCompare, title: "Agreement and contradiction", text: "Evidence is grouped by topic; agreements, contradictions and open questions are reported, not smoothed over." },
  { icon: BookOpenCheck, title: "Honest source status", text: "Retrieved, accessible, publication date confirmed and claim cited are tracked separately — a URL alone is never called 'verified'." },
  { icon: MessagesSquare, title: "Follow-up research chat", text: "Ask questions about a finished project. Answers separate source evidence from interpretation and say when evidence is missing." },
  { icon: FileText, title: "Exports", text: "PDF, DOCX and Markdown reports with clickable citations, plus CSV source lists." },
];

export default function Landing() {
  const { status } = useAuth();
  const { data } = useSystemStatus();
  const authed = status === "authenticated";
  return (
    <div className="min-h-screen">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-4 py-5 sm:px-6">
        <Logo />
        <nav className="flex items-center gap-2" aria-label="Account">
          {authed ? (
            <Button asChild>
              <Link to="/app">Open workspace</Link>
            </Button>
          ) : (
            <>
              <Button asChild variant="ghost">
                <Link to="/login">Sign in</Link>
              </Button>
              <Button asChild>
                <Link to="/register">Create account</Link>
              </Button>
            </>
          )}
        </nav>
      </header>

      <main>
        <section className="mx-auto max-w-6xl px-4 pb-16 pt-10 sm:px-6 sm:pt-16">
          <Badge variant="default" className="mb-4">Research workspace · open source</Badge>
          <h1 className="max-w-3xl text-4xl font-semibold tracking-tight sm:text-5xl">
            Research that shows its sources.
          </h1>
          <p className="mt-5 max-w-2xl text-lg text-muted-foreground">
            ResearchPilot AI investigates a question across the web, compares what sources say and writes a structured
            report where every claim points back to its evidence — and says plainly when the evidence is weak.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Button asChild size="lg">
              <Link to={authed ? "/app/projects/new" : "/register"}>
                Start researching <ArrowRight />
              </Link>
            </Button>
            <Button asChild size="lg" variant="outline">
              <a href="https://github.com/OlehDatsyk/researchpilot-ai" target="_blank" rel="noopener noreferrer">View source</a>
            </Button>
          </div>
          {data && (
            <p className="mt-6 text-sm text-muted-foreground">
              This server: search {data.search.configured ? <strong className="text-foreground">{data.search.active_label}</strong> : <strong className="text-amber-700">not configured</strong>}
              {" · "}AI {data.ai.configured ? <strong className="text-foreground">{data.ai.active_label} ({data.ai.model})</strong> : <strong className="text-amber-700">not configured</strong>}
            </p>
          )}
        </section>

        <section className="border-y bg-card">
          <div className="mx-auto grid max-w-6xl gap-6 px-4 py-14 sm:grid-cols-2 sm:px-6 lg:grid-cols-3">
            {FEATURES.map(({ icon: Icon, title, text }) => (
              <div key={title}>
                <div className="mb-3 inline-flex rounded-lg bg-accent p-2 text-accent-foreground">
                  <Icon className="size-5" aria-hidden />
                </div>
                <h2 className="font-semibold">{title}</h2>
                <p className="mt-1 text-sm text-muted-foreground">{text}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-4 py-14 sm:px-6">
          <div className="grid gap-8 lg:grid-cols-2">
            <div>
              <h2 className="text-2xl font-semibold tracking-tight">Built for people who need to defend their findings</h2>
              <p className="mt-3 text-muted-foreground">
                Students, analysts, founders, consultants and writers get a workspace with projects, a shared source library,
                saved collections, roles for teammates and usage tracking.
              </p>
            </div>
            <div className="rounded-xl border bg-card p-5 text-sm">
              <div className="mb-2 flex items-center gap-2 font-medium">
                <ShieldCheck className="size-4 text-primary" aria-hidden /> What it will not do
              </div>
              <ul className="list-disc space-y-1.5 pl-5 text-muted-foreground">
                <li>Pretend a search happened when no search provider is configured.</li>
                <li>Invent publication dates, statistics, quotations or references.</li>
                <li>Bypass paywalls, logins or robots.txt rules.</li>
                <li>Guarantee that AI-generated analysis is correct — always check the cited sources.</li>
              </ul>
            </div>
          </div>
        </section>
      </main>
      <footer className="border-t py-6 text-center text-xs text-muted-foreground">
        ResearchPilot AI · MIT licensed · AI output can be wrong; verify important claims.
      </footer>
    </div>
  );
}

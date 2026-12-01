import { lazy, Suspense } from "react";
import { Link, Navigate, Route, Routes, useParams } from "react-router-dom";
import { AppShell } from "@/components/AppShell";
import { LoadingState } from "@/components/common";
import { Button } from "@/components/ui/button";
import { WorkspaceProvider } from "@/lib/auth";
import { ForgotPasswordPage, LoginPage, RegisterPage, ResetPasswordPage } from "@/pages/AuthPages";
import Landing from "@/pages/Landing";

const Dashboard = lazy(() => import("@/pages/Dashboard"));
const Projects = lazy(() => import("@/pages/Projects"));
const NewResearch = lazy(() => import("@/pages/NewResearch"));
const ProjectWorkspace = lazy(() => import("@/pages/ProjectWorkspace"));
const SourceLibrary = lazy(() => import("@/pages/SourceLibrary"));
const Usage = lazy(() => import("@/pages/Usage"));
const WorkspaceSettings = lazy(() => import("@/pages/Settings").then((m) => ({ default: m.WorkspaceSettings })));
const AccountSettings = lazy(() => import("@/pages/Settings").then((m) => ({ default: m.AccountSettings })));

function ProjectTabRedirect({ tab }: { tab: string }) {
  const { projectId } = useParams();
  return <Navigate to={`/app/projects/${projectId}?tab=${tab}`} replace />;
}

function NotFound() {
  return (
    <div className="flex min-h-[60vh] flex-col items-center justify-center gap-3 text-center">
      <p className="text-sm font-medium text-primary">404</p>
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <Button asChild variant="outline">
        <Link to="/">Go home</Link>
      </Button>
    </div>
  );
}

export default function App() {
  return (
    <Suspense fallback={<div className="mx-auto max-w-3xl p-8"><LoadingState rows={3} /></div>}>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route
          path="/app"
          element={
            <WorkspaceProvider>
              <AppShell />
            </WorkspaceProvider>
          }
        >
          <Route index element={<Dashboard />} />
          <Route path="projects" element={<Projects />} />
          <Route path="projects/new" element={<NewResearch />} />
          <Route path="projects/:projectId" element={<ProjectWorkspace />} />
          <Route path="projects/:projectId/report" element={<ProjectTabRedirect tab="report" />} />
          <Route path="projects/:projectId/chat" element={<ProjectTabRedirect tab="chat" />} />
          <Route path="sources" element={<SourceLibrary />} />
          <Route path="usage" element={<Usage />} />
          <Route path="settings/workspace" element={<WorkspaceSettings />} />
          <Route path="settings/account" element={<AccountSettings />} />
          <Route path="*" element={<NotFound />} />
        </Route>
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Suspense>
  );
}

import {
  BarChart3,
  Building2,
  ChevronsUpDown,
  FolderSearch,
  LayoutDashboard,
  Library,
  LogOut,
  Menu,
  Plus,
  Settings,
  UserRound,
  X,
} from "lucide-react";
import { useState } from "react";
import { Link, NavLink, Navigate, Outlet, useLocation, useNavigate } from "react-router-dom";
import { Logo } from "@/components/Logo";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/overlays";
import { useAuth, useWorkspace } from "@/lib/auth";
import { cn } from "@/lib/utils";
import { ErrorState, LoadingState } from "./common";

const NAV = [
  { to: "/app", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/app/projects", label: "Research projects", icon: FolderSearch, end: false },
  { to: "/app/sources", label: "Source library", icon: Library, end: false },
  { to: "/app/usage", label: "Usage", icon: BarChart3, end: false },
  { to: "/app/settings/workspace", label: "Workspace settings", icon: Building2, end: false },
  { to: "/app/settings/account", label: "Account", icon: UserRound, end: false },
];

function SidebarNav({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav aria-label="Main" className="flex flex-col gap-0.5">
      {NAV.map(({ to, label, icon: Icon, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          onClick={onNavigate}
          className={({ isActive }) =>
            cn(
              "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium transition-colors",
              isActive ? "bg-accent text-accent-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground",
            )
          }
        >
          <Icon className="size-4" aria-hidden />
          {label}
        </NavLink>
      ))}
    </nav>
  );
}

function WorkspaceSwitcher() {
  const { workspaces, current, select } = useWorkspace();
  const navigate = useNavigate();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" className="w-full justify-between" aria-label="Switch workspace">
          <span className="truncate">{current?.name ?? "Workspace"}</span>
          <ChevronsUpDown className="opacity-60" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-60">
        <DropdownMenuLabel>Workspaces</DropdownMenuLabel>
        {workspaces.map((w) => (
          <DropdownMenuItem
            key={w.id}
            onSelect={() => {
              select(w.id);
              navigate("/app");
            }}
          >
            <span className="flex-1 truncate">{w.name}</span>
            <span className="text-xs capitalize text-muted-foreground">{w.role}</span>
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => navigate("/app/settings/workspace?new=1")}>
          <Plus /> New workspace
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function AppShell() {
  const { status, user, logout } = useAuth();
  const { current, isLoading, error } = useWorkspace();
  const [mobileOpen, setMobileOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();

  if (status === "loading") {
    return (
      <div className="mx-auto max-w-md p-10">
        <LoadingState label="Restoring your session" rows={2} />
      </div>
    );
  }
  if (status === "anonymous") return <Navigate to="/login" replace state={{ from: location.pathname }} />;

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[260px_1fr]">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-card focus:px-3 focus:py-2">
        Skip to content
      </a>
      <aside className="hidden border-r bg-card lg:flex lg:flex-col lg:gap-4 lg:p-4 lg:sticky lg:top-0 lg:h-screen">
        <Link to="/app" className="px-2 py-1">
          <Logo />
        </Link>
        <WorkspaceSwitcher />
        <Button asChild className="w-full">
          <Link to="/app/projects/new">
            <Plus /> New research
          </Link>
        </Button>
        <SidebarNav />
        <div className="mt-auto border-t pt-3">
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button className="flex w-full items-center gap-2 rounded-md p-2 text-left text-sm hover:bg-muted cursor-pointer">
                <span className="flex size-8 items-center justify-center rounded-full bg-accent text-xs font-semibold text-accent-foreground">
                  {(user?.full_name || user?.email || "?").slice(0, 1).toUpperCase()}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{user?.full_name || "Account"}</span>
                  <span className="block truncate text-xs text-muted-foreground">{user?.email}</span>
                </span>
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" side="top" className="w-56">
              <DropdownMenuItem onSelect={() => navigate("/app/settings/account")}>
                <Settings /> Account settings
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => logout().then(() => navigate("/login"))}>
                <LogOut /> Sign out
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </aside>

      <header className="sticky top-0 z-30 flex items-center justify-between border-b bg-card/95 px-4 py-3 backdrop-blur lg:hidden">
        <Link to="/app">
          <Logo />
        </Link>
        <Button variant="ghost" size="icon" aria-label={mobileOpen ? "Close menu" : "Open menu"} aria-expanded={mobileOpen} onClick={() => setMobileOpen((v) => !v)}>
          {mobileOpen ? <X /> : <Menu />}
        </Button>
      </header>
      {mobileOpen && (
        <div className="border-b bg-card p-4 lg:hidden space-y-3">
          <WorkspaceSwitcher />
          <Button asChild className="w-full">
            <Link to="/app/projects/new" onClick={() => setMobileOpen(false)}>
              <Plus /> New research
            </Link>
          </Button>
          <SidebarNav onNavigate={() => setMobileOpen(false)} />
          <Button variant="outline" className="w-full" onClick={() => logout().then(() => navigate("/login"))}>
            <LogOut /> Sign out
          </Button>
        </div>
      )}

      <main id="main" className="min-w-0 px-4 py-6 sm:px-6 lg:px-10 lg:py-8">
        <div className="mx-auto max-w-6xl">
          {isLoading ? (
            <LoadingState />
          ) : error ? (
            <ErrorState error={error} />
          ) : !current ? (
            <ErrorState error={new Error("You are not a member of any workspace. Create one in Workspace settings.")} />
          ) : (
            <Outlet key={current.id} />
          )}
        </div>
      </main>
    </div>
  );
}

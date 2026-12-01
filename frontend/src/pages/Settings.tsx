import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, ShieldAlert, Trash2, UserPlus, XCircle } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { ErrorState, LoadingState, PageHeader, Spinner, useSystemStatus } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/overlays";
import { Alert, AlertDescription, Badge, Card, CardContent, CardDescription, CardHeader, CardTitle, Input, Label, Select, Textarea } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useAuth, useWorkspace, useWsPath } from "@/lib/auth";
import type { AuditEvent, Member, Role, Workspace } from "@/lib/types";
import { formatDate } from "@/lib/utils";

const ROLE_HELP: Record<Role, string> = {
  owner: "Full control including deleting the workspace",
  admin: "Manage members and settings",
  researcher: "Create projects, run research, edit sources",
  viewer: "Read-only access",
};

function Feedback({ error, success }: { error?: unknown; success?: string | null }) {
  if (error) return <p role="alert" className="text-sm text-destructive">{(error as Error).message}</p>;
  if (success) return <p role="status" className="text-sm text-emerald-700">{success}</p>;
  return null;
}

function ProviderRow({ label, ok, detail }: { label: string; ok: boolean; detail: ReactNode }) {
  return (
    <div className="flex items-start gap-3 py-2">
      {ok ? <CheckCircle2 className="mt-0.5 size-4 text-emerald-600" aria-hidden /> : <XCircle className="mt-0.5 size-4 text-amber-600" aria-hidden />}
      <div>
        <p className="text-sm font-medium">{label}: {ok ? "configured" : "not configured"}</p>
        <p className="text-xs text-muted-foreground">{detail}</p>
      </div>
    </div>
  );
}

export function WorkspaceSettings() {
  const ws = useWsPath();
  const { current, isAdmin, isOwner, select } = useWorkspace();
  const { user } = useAuth();
  const { data: status } = useSystemStatus();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [name, setName] = useState(current?.name ?? "");
  const [description, setDescription] = useState(current?.description ?? "");
  const [invite, setInvite] = useState({ email: "", role: "researcher" as Role });
  const [newWs, setNewWs] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);

  const members = useQuery({ queryKey: ["members", current?.id], queryFn: () => api<Member[]>(ws("/members")) });
  const audit = useQuery({ queryKey: ["audit", current?.id], queryFn: () => api<AuditEvent[]>(ws("/audit-events?limit=50")), enabled: isAdmin });
  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["members"] });
    queryClient.invalidateQueries({ queryKey: ["workspaces"] });
    queryClient.invalidateQueries({ queryKey: ["audit"] });
  };
  const update = useMutation({
    mutationFn: () => api<Workspace>(ws(""), { method: "PATCH", body: { name, description } }),
    onSuccess: () => { invalidate(); setSaved("Workspace updated."); },
  });
  const add = useMutation({
    mutationFn: () => api<Member>(ws("/members"), { method: "POST", body: invite }),
    onSuccess: () => { setInvite({ email: "", role: "researcher" }); invalidate(); },
  });
  const changeRole = useMutation({
    mutationFn: ({ id, role }: { id: string; role: Role }) => api<Member>(ws(`/members/${id}`), { method: "PATCH", body: { role } }),
    onSuccess: invalidate,
  });
  const removeMember = useMutation({
    mutationFn: (m: Member) => api(ws(`/members/${m.id}`), { method: "DELETE" }),
    onSuccess: (_d, m) => {
      invalidate();
      if (m.user_id === user?.id) navigate("/app");
    },
  });
  const create = useMutation({
    mutationFn: () => api<Workspace>("/api/workspaces", { method: "POST", body: { name: newWs } }),
    onSuccess: (w) => { setNewWs(""); invalidate(); select(w.id); navigate("/app"); },
  });
  const remove = useMutation({
    mutationFn: () => api(ws(""), { method: "DELETE" }),
    onSuccess: () => { queryClient.clear(); navigate("/app"); window.location.reload(); },
  });

  return (
    <>
      <PageHeader title="Workspace settings" description={`Your role: ${current?.role ?? "—"}`} />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>General</CardTitle></CardHeader>
          <CardContent>
            <form className="space-y-3" onSubmit={(e: FormEvent) => { e.preventDefault(); setSaved(null); update.mutate(); }}>
              <div className="space-y-1.5">
                <Label htmlFor="ws-name">Name</Label>
                <Input id="ws-name" value={name} maxLength={120} disabled={!isAdmin} onChange={(e) => setName(e.target.value)} />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="ws-desc">Description</Label>
                <Textarea id="ws-desc" value={description} maxLength={1000} disabled={!isAdmin} onChange={(e) => setDescription(e.target.value)} />
              </div>
              <Feedback error={update.error} success={saved} />
              {isAdmin && <Button type="submit" disabled={update.isPending || !name.trim()}>{update.isPending && <Spinner />} Save</Button>}
            </form>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Providers on this server</CardTitle>
            <CardDescription>Configured by the server administrator through environment variables. Keys are never shown.</CardDescription>
          </CardHeader>
          <CardContent className="divide-y">
            {status ? (
              <>
                <ProviderRow label="Web search" ok={status.search.configured} detail={status.search.configured ? status.search.active_label : status.search.message} />
                <ProviderRow label="AI analysis" ok={status.ai.configured} detail={status.ai.configured ? `${status.ai.active_label} · model ${status.ai.model}` : status.ai.message} />
                <ProviderRow label="Page retrieval" ok={status.features.page_fetching} detail="Opens public pages (robots.txt respected, private networks blocked)." />
                <ProviderRow label="Password reset e-mail" ok={status.features.password_reset_email} detail="Requires SMTP settings." />
                <ProviderRow label="Cost estimates" ok={status.features.cost_estimates} detail="Requires MODEL_PRICING_JSON. Estimates are not invoices." />
              </>
            ) : <LoadingState rows={2} />}
          </CardContent>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Members</CardTitle>
            <CardDescription>People must register an account before they can be added.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {isAdmin && (
              <form className="flex flex-col gap-2 sm:flex-row" onSubmit={(e: FormEvent) => { e.preventDefault(); add.mutate(); }}>
                <Input aria-label="Member e-mail" type="email" placeholder="colleague@example.com" value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} />
                <Select aria-label="Role for new member" className="sm:w-40" value={invite.role} onChange={(e) => setInvite({ ...invite, role: e.target.value as Role })}>
                  {(isOwner ? ["viewer", "researcher", "admin", "owner"] : ["viewer", "researcher", "admin"]).map((r) => <option key={r} value={r}>{r}</option>)}
                </Select>
                <Button type="submit" disabled={!invite.email || add.isPending}><UserPlus /> Add member</Button>
              </form>
            )}
            <Feedback error={add.error ?? changeRole.error ?? removeMember.error} />
            {members.isLoading ? <LoadingState rows={2} /> : members.error ? <ErrorState error={members.error} /> : (
              <ul className="divide-y">
                {members.data?.map((m) => (
                  <li key={m.id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
                    <div>
                      <p className="text-sm font-medium">{m.full_name || m.email} {m.user_id === user?.id && <Badge variant="secondary">you</Badge>}</p>
                      <p className="text-xs text-muted-foreground">{m.email} · joined {formatDate(m.created_at)}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      {isAdmin && (isOwner || m.role !== "owner") ? (
                        <Select aria-label={`Role for ${m.email}`} className="w-36" value={m.role} onChange={(e) => changeRole.mutate({ id: m.id, role: e.target.value as Role })}>
                          {(isOwner ? ["viewer", "researcher", "admin", "owner"] : ["viewer", "researcher", "admin"]).map((r) => <option key={r} value={r}>{r}</option>)}
                        </Select>
                      ) : (
                        <Badge variant="outline" className="capitalize" title={ROLE_HELP[m.role]}>{m.role}</Badge>
                      )}
                      {(m.user_id === user?.id || (isAdmin && (isOwner || m.role !== "owner"))) && (
                        <Button size="sm" variant="ghost" onClick={() => removeMember.mutate(m)}>
                          {m.user_id === user?.id ? "Leave" : "Remove"}
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
            <div className="grid gap-1 text-xs text-muted-foreground sm:grid-cols-2">
              {Object.entries(ROLE_HELP).map(([r, h]) => <p key={r}><span className="font-medium capitalize text-foreground">{r}:</span> {h}</p>)}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle>Create another workspace</CardTitle><CardDescription>Workspaces keep projects and sources fully separate.</CardDescription></CardHeader>
          <CardContent>
            <form className="flex gap-2" onSubmit={(e: FormEvent) => { e.preventDefault(); create.mutate(); }}>
              <Input aria-label="New workspace name" autoFocus={params.get("new") === "1"} placeholder="Workspace name" value={newWs} maxLength={120} onChange={(e) => setNewWs(e.target.value)} />
              <Button type="submit" disabled={!newWs.trim() || create.isPending}>Create</Button>
            </form>
            <div className="mt-2"><Feedback error={create.error} /></div>
          </CardContent>
        </Card>

        {isOwner && (
          <Card className="border-red-200">
            <CardHeader><CardTitle className="text-red-700">Delete workspace</CardTitle><CardDescription>Permanently deletes all projects, sources, reports, conversations and usage records in this workspace.</CardDescription></CardHeader>
            <CardContent>
              <Button variant="destructive" onClick={() => setDeleteOpen(true)}><Trash2 /> Delete workspace</Button>
            </CardContent>
          </Card>
        )}

        {isAdmin && (
          <Card className="lg:col-span-2">
            <CardHeader><CardTitle>Audit log</CardTitle><CardDescription>Most recent 50 security-relevant actions in this workspace.</CardDescription></CardHeader>
            <CardContent className="overflow-x-auto">
              {audit.isLoading ? <LoadingState rows={2} /> : audit.error ? <ErrorState error={audit.error} /> : (
                <table className="w-full text-sm">
                  <thead className="text-left text-xs text-muted-foreground"><tr><th className="py-2 pr-3 font-medium">When</th><th className="py-2 pr-3 font-medium">Action</th><th className="py-2 font-medium">User</th></tr></thead>
                  <tbody>
                    {audit.data?.map((e) => (
                      <tr key={e.id} className="border-t">
                        <td className="py-2 pr-3 whitespace-nowrap text-muted-foreground">{formatDate(e.created_at, true)}</td>
                        <td className="py-2 pr-3 font-mono text-xs">{e.action}</td>
                        <td className="py-2 text-muted-foreground">{e.user_email ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </CardContent>
          </Card>
        )}
      </div>

      <Dialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete “{current?.name}”?</DialogTitle>
            <DialogDescription>All data in this workspace is permanently deleted for every member. This cannot be undone.</DialogDescription>
          </DialogHeader>
          <Feedback error={remove.error} />
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteOpen(false)}>Cancel</Button>
            <Button variant="destructive" onClick={() => remove.mutate()} disabled={remove.isPending}>{remove.isPending && <Spinner />} Delete permanently</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

export function AccountSettings() {
  const { user, reloadUser, logout } = useAuth();
  const navigate = useNavigate();
  const [fullName, setFullName] = useState(user?.full_name ?? "");
  const [pw, setPw] = useState({ current_password: "", new_password: "" });
  const [deletePw, setDeletePw] = useState("");
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [profileMsg, setProfileMsg] = useState<string | null>(null);
  const profile = useMutation({
    mutationFn: () => api("/api/users/me", { method: "PATCH", body: { full_name: fullName } }),
    onSuccess: async () => { await reloadUser(); setProfileMsg("Profile saved."); },
  });
  const password = useMutation({
    mutationFn: () => api("/api/users/me/password", { method: "POST", body: pw }),
    onSuccess: async () => { await logout(); navigate("/login"); },
  });
  const deleteAccount = useMutation({
    mutationFn: () => api("/api/users/me", { method: "DELETE", body: { password: deletePw } }),
    onSuccess: async () => { await logout().catch(() => undefined); navigate("/"); },
  });
  return (
    <>
      <PageHeader title="Account settings" description={user?.email} />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Profile</CardTitle></CardHeader>
          <CardContent>
            <form className="space-y-3" onSubmit={(e: FormEvent) => { e.preventDefault(); setProfileMsg(null); profile.mutate(); }}>
              <div className="space-y-1.5">
                <Label htmlFor="acc-name">Full name</Label>
                <Input id="acc-name" value={fullName} maxLength={120} onChange={(e) => setFullName(e.target.value)} />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="acc-email">E-mail</Label>
                <Input id="acc-email" value={user?.email ?? ""} disabled />
              </div>
              <Feedback error={profile.error} success={profileMsg} />
              <Button type="submit" disabled={profile.isPending}>Save profile</Button>
            </form>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>Change password</CardTitle><CardDescription>You will be signed out on all devices.</CardDescription></CardHeader>
          <CardContent>
            <form className="space-y-3" onSubmit={(e: FormEvent) => { e.preventDefault(); password.mutate(); }}>
              <div className="space-y-1.5">
                <Label htmlFor="pw-current">Current password</Label>
                <Input id="pw-current" type="password" autoComplete="current-password" value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="pw-new">New password</Label>
                <Input id="pw-new" type="password" autoComplete="new-password" minLength={10} value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} />
              </div>
              <Feedback error={password.error} />
              <Button type="submit" disabled={!pw.current_password || pw.new_password.length < 10 || password.isPending}>Change password</Button>
            </form>
          </CardContent>
        </Card>
        <Card className="border-red-200 lg:col-span-2">
          <CardHeader>
            <CardTitle className="text-red-700">Delete account</CardTitle>
            <CardDescription>Deletes your account. Workspaces where you are the only owner are deleted with all their data; you are removed from others.</CardDescription>
          </CardHeader>
          <CardContent>
            <Button variant="destructive" onClick={() => setDeleteOpen(true)}><ShieldAlert /> Delete my account</Button>
          </CardContent>
        </Card>
      </div>
      <Dialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete your account permanently?</DialogTitle>
            <DialogDescription>This cannot be undone. Enter your password to confirm.</DialogDescription>
          </DialogHeader>
          <Input aria-label="Password" type="password" autoComplete="current-password" value={deletePw} onChange={(e) => setDeletePw(e.target.value)} />
          <Alert variant="warning"><AlertDescription>Shared workspaces you own alone will be deleted for all their members.</AlertDescription></Alert>
          <Feedback error={deleteAccount.error} />
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteOpen(false)}>Cancel</Button>
            <Button variant="destructive" disabled={!deletePw || deleteAccount.isPending} onClick={() => deleteAccount.mutate()}>Delete account</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

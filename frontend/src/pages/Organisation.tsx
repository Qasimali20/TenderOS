import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { UserPlus } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";

import { api } from "@/api/client";
import { useSession } from "@/app/session";
import { Badge, Button, Card, ErrorNote, PageHeader, Spinner, StatusBadge, Tabs } from "@/components/ui";
import { dateTime, ROLE_LABEL } from "@/lib/format";
import { EvidenceLibrary } from "@/pages/BidStudio";
import { VERIFICATION_LABEL, VERIFICATION_TONE, type Verification } from "@/pages/Organisations";
import type { Evidence, Profile, TeamMember } from "@/types";

type Tab = "profile" | "evidence" | "verification" | "team" | "security";
const list = (value: string) => value.split(/[,\n]/).map((v) => v.trim()).filter(Boolean);
const REGISTRATIONS = [["ntn", "National Tax Number (NTN)"], ["strn", "Sales Tax Registration (STRN)"], ["secp", "SECP / firm registration number"], ["pec", "PEC or other licence number"]] as const;

function ProfileForm() {
  const { can } = useSession();
  const queryClient = useQueryClient();
  const profile = useQuery({ queryKey: ["profile"], queryFn: () => api.get<Profile | null>("/supplier/profile") });
  const [form, setForm] = useState({ legal_name: "", summary: "", categories: "", capabilities: "", locations: "", registrations: {} as Record<string, string> });
  useEffect(() => {
    const p = profile.data;
    if (p) setForm({ legal_name: p.legal_name, summary: p.summary, categories: p.categories.join(", "), capabilities: p.capabilities.join(", "), locations: p.locations.join(", "), registrations: p.registrations ?? {} });
  }, [profile.data]);
  const save = useMutation({
    mutationFn: () => api.put<Profile>("/supplier/profile", {
      legal_name: form.legal_name, summary: form.summary, categories: list(form.categories), capabilities: list(form.capabilities),
      locations: list(form.locations), registrations: Object.fromEntries(Object.entries(form.registrations).filter(([, v]) => v.trim())),
    }),
    onSuccess: (data) => { queryClient.setQueryData(["profile"], data); queryClient.invalidateQueries({ queryKey: ["opportunities"] }); },
  });
  if (profile.isLoading) return <Spinner />;
  const editable = can("supplier:profile");
  const set = (key: "legal_name" | "summary" | "categories" | "capabilities" | "locations") => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const complete = form.categories.trim() && form.capabilities.trim() && form.locations.trim();
  return (
    <Card title="Company profile" action={!complete && <Badge tone="amber">Incomplete: matching needs categories, capabilities and locations</Badge>}>
      <form className="grid gap-4 md:grid-cols-2" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        <label className="block md:col-span-2"><span className="label">Legal name</span>
          <input className="input mt-1" required minLength={2} value={form.legal_name} onChange={set("legal_name")} disabled={!editable} />
          <span className="mt-1 block text-xs text-ink-faint">Exactly as on your registration documents. Certificates issued to a different legal entity are flagged.</span></label>
        <label className="block md:col-span-2"><span className="label">What the company does</span>
          <textarea className="input mt-1 h-24 py-2" maxLength={3000} value={form.summary} onChange={set("summary")} disabled={!editable} /></label>
        <label className="block"><span className="label">Business categories</span>
          <textarea className="input mt-1 h-20 py-2" placeholder="IT equipment, Networking, Office equipment" value={form.categories} onChange={set("categories")} disabled={!editable} />
          <span className="mt-1 block text-xs text-ink-faint">Separate with commas.</span></label>
        <label className="block"><span className="label">Capabilities</span>
          <textarea className="input mt-1 h-20 py-2" placeholder="Supply, installation, commissioning, after-sales support" value={form.capabilities} onChange={set("capabilities")} disabled={!editable} /></label>
        <label className="block md:col-span-2"><span className="label">Locations served</span>
          <input className="input mt-1" placeholder="Islamabad, Rawalpindi, Lahore" value={form.locations} onChange={set("locations")} disabled={!editable} /></label>
        {REGISTRATIONS.map(([key, label]) => (
          <label key={key} className="block"><span className="label">{label}</span>
            <input className="input mt-1" value={form.registrations[key] ?? ""} disabled={!editable}
              onChange={(e) => setForm((f) => ({ ...f, registrations: { ...f.registrations, [key]: e.target.value } }))} /></label>
        ))}
        <div className="flex items-center gap-3 md:col-span-2">
          {editable ? <Button type="submit" variant="primary" loading={save.isPending}>Save profile</Button> : <span className="text-ink-faint">Only a supplier administrator can edit the profile.</span>}
          {save.isSuccess && <span className="text-emerald-700">Saved.</span>}
        </div>
        <div className="md:col-span-2"><ErrorNote error={save.error ?? profile.error} /></div>
      </form>
    </Card>
  );
}

function Team() {
  const { me, can } = useSession();
  const queryClient = useQueryClient();
  const [adding, setAdding] = useState(false);
  const team = useQuery({ queryKey: ["team"], queryFn: () => api.get<{ members: TeamMember[]; assignable_roles: string[] }>("/team") });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["team"] });
  const add = useMutation({ mutationFn: (body: Record<string, unknown>) => api.post("/team", body), onSuccess: () => { setAdding(false); refresh(); } });
  const patch = useMutation({ mutationFn: ({ id, body }: { id: string; body: Record<string, unknown> }) => api.patch(`/team/${id}`, body), onSuccess: refresh });
  const manage = can("team:manage");
  const submit = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); add.mutate(Object.fromEntries(new FormData(e.currentTarget))); };
  const reset = (member: TeamMember) => {
    const password = window.prompt(`New password for ${member.name} (at least 10 characters). Tell them in person; they should change it after signing in.`);
    if (password) patch.mutate({ id: member.id, body: { password } });
  };
  if (team.isLoading) return <Spinner />;
  const roles = team.data?.assignable_roles ?? [];
  return (
    <Card flush title="Team" action={manage && <Button size="sm" icon={<UserPlus className="h-3.5 w-3.5" />} onClick={() => setAdding((v) => !v)}>Add colleague</Button>}>
      {adding && (
        <form onSubmit={submit} className="grid gap-2 border-b border-line bg-slate-50 p-4 md:grid-cols-5">
          <input className="input" name="name" required minLength={2} placeholder="Full name" aria-label="Full name" />
          <input className="input" name="email" type="email" required placeholder="Work email" aria-label="Work email" />
          <select className="input" name="role" aria-label="Role" required>{roles.map((r) => <option key={r} value={r}>{ROLE_LABEL[r] ?? r}</option>)}</select>
          <input className="input" name="password" type="password" required minLength={10} placeholder="Initial password" aria-label="Initial password" autoComplete="new-password" />
          <div className="flex gap-2"><Button type="submit" variant="primary" loading={add.isPending}>Add</Button><Button onClick={() => setAdding(false)}>Cancel</Button></div>
          <p className="text-xs text-ink-faint md:col-span-5">Give the initial password to your colleague directly. They can change it under Security after signing in.</p>
          <div className="md:col-span-5"><ErrorNote error={add.error} /></div>
        </form>
      )}
      <table className="w-full">
        <thead className="border-b border-line bg-slate-50"><tr><th className="th">Name</th><th className="th">Role</th><th className="th">Status</th><th className="th">Last sign-in</th><th className="th" /></tr></thead>
        <tbody className="divide-y divide-line">
          {team.data?.members.map((m) => (
            <tr key={m.id}>
              <td className="td"><div className="font-medium">{m.name}{m.id === me.user_id && <span className="ml-1.5 text-xs text-ink-faint">(you)</span>}</div><div className="text-xs text-ink-faint">{m.email}</div></td>
              <td className="td">{manage && m.id !== me.user_id ? (
                <select className="input h-8 w-52" aria-label={`Role of ${m.name}`} value={m.role} onChange={(e) => patch.mutate({ id: m.id, body: { role: e.target.value } })}>
                  {roles.map((r) => <option key={r} value={r}>{ROLE_LABEL[r] ?? r}</option>)}
                </select>) : ROLE_LABEL[m.role] ?? m.role}</td>
              <td className="td"><StatusBadge status={m.status === "active" ? "approved" : "rejected"} label={m.status === "active" ? "Active" : "Disabled"} /></td>
              <td className="td text-xs text-ink-soft">{m.last_login_at ? dateTime(m.last_login_at) : "Never"}</td>
              <td className="td text-right">{manage && m.id !== me.user_id && (
                <span className="inline-flex gap-1.5">
                  <Button size="sm" onClick={() => reset(m)}>Set password</Button>
                  <Button size="sm" onClick={() => patch.mutate({ id: m.id, body: { status: m.status === "active" ? "disabled" : "active" } })}>{m.status === "active" ? "Disable" : "Enable"}</Button>
                </span>)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="px-4 py-2"><ErrorNote error={patch.error ?? team.error} /></div>
      <p className="border-t border-line px-4 py-2 text-xs text-ink-faint">Roles decide what the server allows. In an authority, evaluators approve scores and approvers sign off the report, so those duties stay with different people.</p>
    </Card>
  );
}

function VerificationCard() {
  const { me, can } = useSession();
  const queryClient = useQueryClient();
  const status = useQuery({ queryKey: ["verification"], queryFn: () => api.get<Verification>("/organization/verification") });
  const submit = useMutation({
    mutationFn: (form: FormData) => api.upload<Verification>("/organization/verification", form),
    onSuccess: (data) => { queryClient.setQueryData(["verification"], data); },
  });
  if (status.isLoading) return <Spinner />;
  const v = status.data;
  if (!v) return <ErrorNote error={status.error} />;
  const authority = me.organization_type === "authority";
  return (
    <Card title="Organisation verification" action={<StatusBadge status={VERIFICATION_TONE[v.verification_status]} label={VERIFICATION_LABEL[v.verification_status]} />} className="max-w-3xl">
      <p className="text-ink-soft">
        TENDEROS confirms who each organisation is before it can deal with others. Until then you can use everything privately
        {authority ? ", but you cannot publish a tender." : " (discovery, analysis, assessment, drafting, export), but you cannot lodge a bid with a procuring authority on TENDEROS."}
      </p>
      {v.verification_status === "verified" && <p className="mt-3 font-medium text-emerald-700">Verified{v.verified_at ? ` on ${dateTime(v.verified_at, false)}` : ""}. Registration number {v.registration_number ?? "on file"}.</p>}
      {v.verification_status === "pending" && <p className="mt-3 font-medium text-amber-700">Submitted {dateTime(v.requested_at)}. A platform administrator will review registration number {v.registration_number}.</p>}
      {v.verification_status === "rejected" && <p className="mt-3 rounded-md bg-rose-50 px-3 py-2 text-rose-800">Not accepted: {v.verification_note}. Correct it and submit again.</p>}
      {v.verification_status !== "verified" && (can("team:manage") ? (
        <form className="mt-4 grid gap-3 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); submit.mutate(new FormData(e.currentTarget)); }}>
          <label className="block"><span className="label">{authority ? "Official reference or notification number" : "Company registration number (SECP, NTN or firm registration)"}</span>
            <input className="input mt-1" name="registration_number" required minLength={3} maxLength={120} defaultValue={v.registration_number ?? ""} /></label>
          <label className="block"><span className="label">Supporting document (PDF)</span>
            <input className="mt-2 block w-full text-[13px]" name="file" type="file" required accept=".pdf,.docx" /></label>
          <div className="sm:col-span-2"><ErrorNote error={submit.error} /></div>
          <div className="sm:col-span-2"><Button type="submit" variant="primary" loading={submit.isPending}>{v.verification_status === "pending" ? "Replace submission" : "Submit for verification"}</Button></div>
        </form>
      ) : <p className="mt-3 text-ink-faint">Only an administrator of your organisation can submit the verification request.</p>)}
    </Card>
  );
}

function Security() {
  const [done, setDone] = useState(false);
  const [mismatch, setMismatch] = useState(false);
  const change = useMutation({ mutationFn: (body: { current_password: string; new_password: string }) => api.post("/me/password", body), onSuccess: () => setDone(true) });
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setDone(false);
    setMismatch(form.get("new_password") !== form.get("confirm"));
    if (form.get("new_password") !== form.get("confirm")) return;
    change.mutate({ current_password: String(form.get("current_password")), new_password: String(form.get("new_password")) }, { onSuccess: () => (e.target as HTMLFormElement).reset() });
  };
  return (
    <Card title="Change password" className="max-w-xl">
      <form onSubmit={submit} className="space-y-3">
        <label className="block"><span className="label">Current password</span><input className="input mt-1" name="current_password" type="password" required autoComplete="current-password" /></label>
        <label className="block"><span className="label">New password</span><input className="input mt-1" name="new_password" type="password" required minLength={10} autoComplete="new-password" /></label>
        <label className="block"><span className="label">Repeat new password</span><input className="input mt-1" name="confirm" type="password" required minLength={10} autoComplete="new-password" /></label>
        <ErrorNote error={mismatch ? new Error("The two new passwords do not match.") : change.error} />
        <div className="flex items-center gap-3"><Button type="submit" variant="primary" loading={change.isPending}>Change password</Button>{done && <span className="text-emerald-700">Password changed.</span>}</div>
      </form>
    </Card>
  );
}

export default function Organisation() {
  const { me, isSupplier } = useSession();
  const [params] = useSearchParams();
  const [tab, setTab] = useState<Tab>((params.get("tab") as Tab) ?? (isSupplier ? "profile" : "team"));
  const evidence = useQuery({ queryKey: ["evidence"], queryFn: () => api.get<Evidence[]>("/supplier/evidence"), enabled: isSupplier });
  return (
    <>
      <PageHeader title="Company & Team" subtitle={me.organization_name} />
      <Tabs value={tab} onChange={setTab} tabs={[
        ...(isSupplier ? [{ key: "profile" as const, label: "Company profile" }, { key: "evidence" as const, label: "Evidence library", count: evidence.data?.length }] : []),
        ...(me.organization_type !== "platform" ? [{ key: "verification" as const, label: "Verification" }] : []),
        { key: "team" as const, label: "Team" }, { key: "security" as const, label: "Security" },
      ]} />
      <div className="mt-4">
        {tab === "profile" && <ProfileForm />}
        {tab === "evidence" && (evidence.isLoading ? <Spinner /> : <EvidenceLibrary evidence={evidence.data ?? []} />)}
        {tab === "verification" && <VerificationCard />}
        {tab === "team" && <Team />}
        {tab === "security" && <Security />}
      </div>
    </>
  );
}

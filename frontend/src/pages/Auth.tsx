import { Building2, Factory } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";

import { useAuth, type Registration } from "@/app/session";
import { Brand } from "@/components/Brand";
import { Button, ErrorNote } from "@/components/ui";

function Shell({ title, subtitle, children, footer }: { title: string; subtitle: string; children: ReactNode; footer: ReactNode }) {
  return (
    <div className="grid min-h-screen lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <aside className="hidden flex-col justify-between bg-brand-900 p-10 text-white lg:flex">
        <Link to="/"><Brand tone="light" /></Link>
        <div>
          <p className="max-w-md text-[26px] font-semibold leading-8 tracking-tight">Procurement intelligence for both sides of a tender.</p>
          <p className="mt-3 max-w-md text-[14px] leading-6 text-brand-100/85">
            Every requirement traced to its page. Every compliance status decided by rules, not guesses. Every consequential step approved by a person.
          </p>
        </div>
        <p className="text-xs text-brand-100/60">Your documents stay in your organisation's workspace and are processed by models running on our own infrastructure.</p>
      </aside>
      <main className="flex items-center justify-center p-6">
        <div className="w-full max-w-md">
          <Link to="/" className="mb-8 inline-block lg:hidden"><Brand /></Link>
          <h1 className="text-2xl">{title}</h1>
          <p className="mt-1 text-ink-soft">{subtitle}</p>
          <div className="mt-6">{children}</div>
          <p className="mt-6 text-ink-soft">{footer}</p>
        </div>
      </main>
    </div>
  );
}

const Field = ({ label, hint, ...props }: { label: string; hint?: string } & React.InputHTMLAttributes<HTMLInputElement>) => (
  <label className="block">
    <span className="mb-1 block text-[13px] font-medium">{label}</span>
    <input className="input h-10" {...props} />
    {hint && <span className="mt-1 block text-xs text-ink-faint">{hint}</span>}
  </label>
);

function useRedirect() {
  const { me } = useAuth();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from;
  return me ? <Navigate to={from?.startsWith("/app") ? from : "/app"} replace /> : null;
}

export function SignIn() {
  const { signIn } = useAuth();
  const redirect = useRedirect();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  if (redirect) return redirect;
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true); setError(null);
    try { await signIn(String(form.get("email")), String(form.get("password"))); } catch (err) { setError(err); setBusy(false); }
  };
  return (
    <Shell title="Sign in" subtitle="Open your organisation's workspace."
      footer={<>New to TENDEROS? <Link to="/register" className="font-medium text-brand-600 hover:underline">Register your organisation</Link></>}>
      <form onSubmit={submit} className="space-y-4">
        <Field label="Email or username" name="email" type="text" autoComplete="username" required autoFocus />
        <Field label="Password" name="password" type="password" autoComplete="current-password" required />
        <ErrorNote error={error} />
        <Button type="submit" variant="primary" loading={busy} className="h-10 w-full">Sign in</Button>
      </form>
      <Link to="/?demo=1" className="mt-4 flex items-center justify-between rounded-lg border border-line bg-canvas px-3.5 py-2.5 text-[13px] hover:border-brand-500">
        <span><span className="font-semibold">Just looking?</span> <span className="text-ink-soft">Try the demo in a private workspace, no sign-up.</span></span>
        <span className="font-semibold text-brand-600">Try the demo →</span>
      </Link>
      <p className="mt-4 text-xs text-ink-faint">Forgotten your password? Ask your organisation's administrator to set a new one from Company &amp; Team.</p>
    </Shell>
  );
}

const TYPES = [
  { value: "supplier" as const, icon: Factory, title: "Supplier or contractor", text: "Find tenders, check eligibility, prepare bids" },
  { value: "authority" as const, icon: Building2, title: "Procuring authority", text: "Publish tenders, receive and evaluate bids" },
];

export function Register() {
  const { register } = useAuth();
  const redirect = useRedirect();
  const [type, setType] = useState<Registration["organization_type"]>("supplier");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  if (redirect) return redirect;
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    if (form.get("password") !== form.get("confirm")) { setError(new Error("The two passwords do not match.")); return; }
    setBusy(true); setError(null);
    try {
      await register({
        organization_type: type, organization_name: String(form.get("organization_name")), name: String(form.get("name")),
        email: String(form.get("email")), password: String(form.get("password")),
      });
    } catch (err) { setError(err); setBusy(false); }
  };
  return (
    <Shell title="Register your organisation" subtitle="You become its administrator and can add colleagues afterwards."
      footer={<>Already registered? <Link to="/login" className="font-medium text-brand-600 hover:underline">Sign in</Link></>}>
      <form onSubmit={submit} className="space-y-4">
        <fieldset>
          <legend className="mb-1 text-[13px] font-medium">We are a</legend>
          <div className="grid grid-cols-2 gap-2">
            {TYPES.map(({ value, icon: Icon, title, text }) => (
              <label key={value} className={`cursor-pointer rounded-md border p-3 transition ${type === value ? "border-brand-500 bg-brand-50 ring-1 ring-brand-500" : "border-line bg-white hover:border-slate-300"}`}>
                <input type="radio" name="organization_type" value={value} checked={type === value} onChange={() => setType(value)} className="sr-only" />
                <Icon className={`h-5 w-5 ${type === value ? "text-brand-600" : "text-ink-faint"}`} />
                <span className="mt-1.5 block text-[13px] font-semibold">{title}</span>
                <span className="block text-xs text-ink-soft">{text}</span>
              </label>
            ))}
          </div>
        </fieldset>
        <Field label={type === "supplier" ? "Registered company name" : "Name of the authority or department"} name="organization_name" required minLength={2} maxLength={200} autoComplete="organization" />
        <Field label="Your full name" name="name" required minLength={2} maxLength={200} autoComplete="name" />
        <Field label="Work email" name="email" type="email" required autoComplete="username" />
        <div className="grid grid-cols-2 gap-3">
          <Field label="Password" name="password" type="password" required minLength={10} autoComplete="new-password" hint="At least 10 characters" />
          <Field label="Repeat password" name="confirm" type="password" required minLength={10} autoComplete="new-password" />
        </div>
        <ErrorNote error={error} />
        <Button type="submit" variant="primary" loading={busy} className="h-10 w-full">Create workspace</Button>
      </form>
    </Shell>
  );
}
